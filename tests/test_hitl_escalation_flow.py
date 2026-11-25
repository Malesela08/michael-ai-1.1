from unittest.mock import MagicMock

import pytest

from michael_ai.corpus_callosum import create_hub
from michael_ai.investigation_room.frontal_lobe import PolicyAction


def _assert_trace_correlated(events: list[dict], expected_trace_id: str) -> None:
    assert len(events) >= 1
    for entry in events:
        assert entry["trace_id"] == expected_trace_id


def _build_hub_with_elevated_risk(
    monkeypatch,
    *,
    handlers: dict,
    approved: bool,
    target: str = "can_bus",
):
    hitl_gate = MagicMock(approve=MagicMock(return_value=approved))

    monkeypatch.setattr(
        "michael_ai.hub.build_handlers",
        lambda telemetry=None: handlers,
    )
    monkeypatch.setattr(
        "michael_ai.hub.HitlGate",
        lambda telemetry=None, approver=None: hitl_gate,
    )

    hub = create_hub({"mode": "test"})

    monkeypatch.setattr(
        hub.telemetry.analyzer,
        "get_risk_summary",
        lambda target=None: {
            "target": target,
            "elevated_risk": True,
            "reason": "prior_anomalous_telemetry",
        },
        raising=False,
    )

    return hub, hitl_gate


@pytest.mark.parametrize(
    (
        "test_id",
        "make_handlers",
        "approved",
        "expected_status",
        "handler_should_run",
        "required_events",
        "forbidden_events",
    ),
    [
        (
            "hitl-approved-handler-runs",
            lambda: {
                "vehicle.engine_kill": MagicMock(return_value={"engine_state": "stopped"})
            },
            True,
            "ok",
            True,
            ["policy.evaluated", "hitl.approved", "handler.completed"],
            ["hitl.rejected", "handler.missing"],
        ),
        (
            "hitl-rejected-handler-blocked",
            lambda: {
                "vehicle.engine_kill": MagicMock(return_value={"engine_state": "stopped"})
            },
            False,
            "denied",
            False,
            ["policy.evaluated", "hitl.rejected"],
            ["hitl.approved", "handler.completed"],
        ),
        (
            "hitl-approved-missing-handler-errors",
            lambda: {},
            True,
            "error",
            False,
            ["policy.evaluated", "hitl.approved", "handler.missing"],
            ["handler.completed"],
        ),
    ],
)
def test_elevated_risk_hitl_scenarios(
    monkeypatch,
    test_id: str,
    make_handlers,
    approved: bool,
    expected_status: str,
    handler_should_run: bool,
    required_events: list[str],
    forbidden_events: list[str],
):
    trace_id = f"trace-{test_id}"
    target = "can_bus"
    handlers = make_handlers()
    engine_kill_handler = handlers.get("vehicle.engine_kill")

    hub, hitl_gate = _build_hub_with_elevated_risk(
        monkeypatch,
        handlers=handlers,
        approved=approved,
        target=target,
    )

    response = hub.route(
        {
            "intent": "vehicle.engine_kill",
            "target": target,
            "trace_id": trace_id,
        }
    )

    assert response["status"] == expected_status
    assert response["trace_id"] == trace_id

    hitl_gate.approve.assert_called_once()
    decision_arg = hitl_gate.approve.call_args[0][0]
    assert decision_arg.action == PolicyAction.REQUIRE_HITL
    assert decision_arg.target == target

    if engine_kill_handler is not None:
        if handler_should_run:
            engine_kill_handler.assert_called_once()
        else:
            engine_kill_handler.assert_not_called()

    _assert_trace_correlated(hub.telemetry.events, trace_id)
    event_names = [entry["event"] for entry in hub.telemetry.events]

    for expected_event in required_events:
        assert expected_event in event_names
    for forbidden_event in forbidden_events:
        assert forbidden_event not in event_names


def test_real_anomaly_escalates_to_hitl_and_blocks_handler(monkeypatch):
    handler = MagicMock(return_value={"engine_state": "stopped"})
    monkeypatch.setattr(
        "michael_ai.hub.build_handlers",
        lambda telemetry=None: {"vehicle.engine_kill": handler},
    )
    hub = create_hub({"mode": "test"})
    hub.telemetry.analyzer.analyze_telemetry(
        {"target": "can_bus", "severity": "high"}
    )

    response = hub.route(
        {"intent": "vehicle.engine_kill", "target": "can_bus", "trace_id": "real-risk"}
    )

    assert response["status"] == "denied"
    handler.assert_not_called()
    assert [event["event"] for event in hub.telemetry.events] == [
        "policy.evaluated",
        "hitl.rejected",
    ]


def test_untrusted_approval_flag_does_not_dispatch(monkeypatch):
    handler = MagicMock()
    monkeypatch.setattr(
        "michael_ai.hub.build_handlers",
        lambda telemetry=None: {"vehicle.engine_kill": handler},
    )
    hub = create_hub()
    hub.telemetry.analyzer.analyze_telemetry(
        {"target": "can_bus", "severity": "high"}
    )

    response = hub.route(
        {
            "intent": "vehicle.engine_kill",
            "target": "can_bus",
            "hitl_approved": True,
            "trace_id": "untrusted",
        }
    )

    assert response["status"] == "denied"
    handler.assert_not_called()
    assert [event["event"] for event in hub.telemetry.events] == [
        "policy.evaluated", "hitl.rejected"
    ]


@pytest.mark.parametrize("approval", [True, False, "approved"])
def test_trusted_approver_controls_dispatch(monkeypatch, approval):
    handler = MagicMock(return_value={"simulated": True})
    approver = MagicMock(return_value=approval)
    monkeypatch.setattr(
        "michael_ai.hub.build_handlers",
        lambda telemetry=None: {"vehicle.engine_kill": handler},
    )
    hub = create_hub(approver=approver)
    hub.telemetry.analyzer.analyze_telemetry(
        {"target": "can_bus", "severity": "high"}
    )
    response = hub.route(
        {"intent": "vehicle.engine_kill", "target": "can_bus", "trace_id": "trusted"}
    )

    decision = approver.call_args.args[0]
    assert decision.action == PolicyAction.REQUIRE_HITL
    assert decision.trace_id == "trusted"
    assert response["status"] == ("ok" if approval is True else "denied")
    assert handler.call_count == (1 if approval is True else 0)
    events = [event["event"] for event in hub.telemetry.events]
    assert events.count("hitl.approved" if approval is True else "hitl.rejected") == 1


def test_approver_exception_fails_closed_and_is_logged(monkeypatch, caplog):
    handler = MagicMock()
    approver = MagicMock(side_effect=RuntimeError("approval service unavailable"))
    monkeypatch.setattr(
        "michael_ai.hub.build_handlers",
        lambda telemetry=None: {"vehicle.engine_kill": handler},
    )
    hub = create_hub(approver=approver)
    hub.telemetry.analyzer.analyze_telemetry(
        {"target": "can_bus", "severity": "high"}
    )
    response = hub.route({"intent": "vehicle.engine_kill", "target": "can_bus"})

    assert response["status"] == "denied"
    handler.assert_not_called()
    assert "approval service unavailable" in caplog.text
