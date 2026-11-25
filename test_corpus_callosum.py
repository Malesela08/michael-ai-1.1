from orchestrator import query_lamla
from corpus_callosum import CorpusCallosum
from michael_ai.frontal_lobe import (
    FrontalLobeDecision,
    PolicyAction,
)


def test_orchestrator_routes_perimeter_request(monkeypatch):
    monkeypatch.delenv("CAMERA_SOURCE", raising=False)
    monkeypatch.delenv("CAMERA_RTSP_URL", raising=False)
    result = query_lamla("Check the North zone perimeter.")
    assert result["status"] == "unavailable"
    assert result["inference_status"] == "unavailable"
    assert result["zone"] == "North"


def test_perimeter_request_without_zone_uses_default_zone(monkeypatch):
    monkeypatch.delenv("CAMERA_SOURCE", raising=False)
    monkeypatch.delenv("CAMERA_RTSP_URL", raising=False)
    result = query_lamla("Check the perimeter.")
    assert result["zone"] == "North"
    assert result["inference_status"] == "unavailable"


def test_can_request_does_not_claim_secure_without_provider():
    result = CorpusCallosum().route_intent("Check vehicle CAN bus status.")
    assert result == {
        "status": "unavailable",
        "module": "CAN Bus & ECU Telemetry Interceptor",
        "message": "No CAN bus telemetry provider is configured.",
    }


def test_can_request_uses_registered_provider():
    bridge = CorpusCallosum()
    bridge.register_tool(
        "can_interceptor",
        lambda command: {"command": command},
    )
    assert bridge.route_intent("Check vehicle CAN bus status.") == {
        "command": "read_telemetry"
    }


def test_can_route_passes_explicit_command_context():
    bridge = CorpusCallosum()
    bridge.register_tool("can_interceptor", lambda command: {"command": command})
    assert bridge.route_intent(
        "Check vehicle CAN bus status.",
        context={"command": "invalid"},
    ) == {"command": "invalid"}


def test_rf_request_does_not_claim_clear_without_provider():
    result = CorpusCallosum().route_intent("Check RF spectrum for jamming.")
    assert result == {
        "status": "unavailable",
        "module": "RF Spectrum & Anti-Jamming Monitor",
        "message": "No RF spectrum monitoring provider is configured.",
    }


def test_agent_can_be_registered():
    bridge = CorpusCallosum()
    agent = lambda: "vision response"
    bridge.register_agent("yolo_vision", agent, {"version": "test"})
    assert bridge.agent_handlers["yolo_vision"] is agent
    assert bridge.active_agents["yolo_vision"] == {
        "status": "registered",
        "description": "YOLO Computer Vision & Gait Profiling Agent",
        "metadata": {"version": "test"},
    }


def test_status_reports_all_thirteen_pillars_as_json_serializable():
    import json

    bridge = CorpusCallosum()
    bridge.register_agent("yolo_vision", lambda: "vision response")
    result = bridge.route_intent("Show all agent status")
    assert len(result["pillars"]) == 13
    assert result["pillars"]["yolo_vision"]["status"] == "registered"
    assert result["pillars"]["can_ecu_interceptor"]["status"] == "unavailable"
    json.dumps(result)


def test_unmatched_prompt_reports_no_available_route():
    assert CorpusCallosum().route_intent("Give me a tactical summary.") == {
        "status": "error",
        "message": "No matching route or active agent handler available.",
    }


def test_unmatched_prompt_uses_configured_text_generation_client():
    class FakeClient:
        def generate(self, prompt):
            return {"status": "active", "response": prompt}

    result = CorpusCallosum(llm_client=FakeClient()).route_intent(
        "Give me a tactical summary."
    )

    assert result == {
        "status": "active",
        "response": "Give me a tactical summary.",
    }


def test_registering_tool_does_not_claim_mcp_server_is_connected():
    bridge = CorpusCallosum()
    bridge.register_tool("perimeter_camera", lambda zone: {"zone": zone})
    assert bridge.active_agents["yolo_vision"]["status"] == "configured"
    assert bridge.active_agents["mcp_bridges"]["status"] == "local_tools_registered"
    assert "MCP server connections are not configured" in bridge.active_agents[
        "mcp_bridges"
    ]["description"]


def test_registering_can_handler_updates_pillar_without_claiming_device_online():
    bridge = CorpusCallosum()
    bridge.register_tool("can_interceptor", lambda prompt: {"prompt": prompt})
    assert bridge.active_agents["can_ecu_interceptor"]["status"] == "configured"
    result = bridge.route_intent("Show all agent status")
    assert result["pillars"]["can_ecu_interceptor"]["status"] == "configured"


def test_forensic_request_routes_context_payload_to_registered_vault():
    bridge = CorpusCallosum()
    received = {}

    def store_evidence(*, payload):
        received["payload"] = payload
        return {"status": "recorded"}

    bridge.register_tool("forensic_vault", store_evidence)
    assert bridge.route_intent(
        "Store this incident evidence",
        context={"payload": {"event": "alarm"}},
    ) == {"status": "recorded"}
    assert received["payload"] == {"event": "alarm"}


def test_relay_action_requires_human_approval_before_handler_dispatch():
    bridge = CorpusCallosum()
    dispatched = []
    bridge.register_tool("relay_controller", lambda action: dispatched.append(action))

    result = bridge.route_intent(
        "Trigger perimeter siren",
        context={"action": "perimeter_siren"},
    )
    assert result["status"] == "hitl_required"
    assert result["action"] == "require_hitl"
    assert result["target"] == "relay_controller"
    assert result["requires_hitl"] is True
    assert result["trace_id"]
    assert dispatched == []


def test_relay_trigger_prompt_dispatches_after_human_approval():
    class Approver:
        def approve(self, decision, context):
            return context.get("hitl_approved") is True

    bridge = CorpusCallosum(hitl_approver=Approver())
    received = {}

    def handle_relay(*, action):
        received["action"] = action
        return {"status": "simulation_only", "action": action}

    bridge.register_tool("relay_controller", handle_relay)

    result = bridge.route_intent(
        "Trigger perimeter siren",
        context={"hitl_approved": True, "trace_id": "approved-trace"},
    )

    assert received["action"] == "perimeter_siren"
    assert result == {
        "status": "simulation_only",
        "action": "perimeter_siren",
    }


def test_structured_route_dispatches_allowed_request_and_records_telemetry():
    class Policy:
        def evaluate(self, request):
            return FrontalLobeDecision(
                action=PolicyAction.ALLOW,
                intent=request["intent"],
                target="weather",
                trace_id="trace-allowed",
            )

    class Recorder:
        def __init__(self):
            self.events = []

        def record(self, event, payload):
            self.events.append((event, payload))

    recorder = Recorder()
    received = []
    bridge = CorpusCallosum(
        frontal_lobe=Policy(),
        handlers={"Read weather": lambda request: received.append(request) or {
            "status": "ok"
        }},
        telemetry=recorder,
    )
    request = {"intent": "Read weather", "context": {"zone": "north"}}

    result = bridge.route(request)
    assert result == {
        "status": "ok",
        "trace_id": "trace-allowed",
        "data": {"status": "ok"},
    }
    assert received[0]["intent"] == "Read weather"
    assert received[0]["zone"] == "north"
    assert received[0]["trace_id"]
    assert [event for event, _ in recorder.events] == [
        "policy.evaluated",
        "handler.completed",
    ]


def test_structured_route_waits_for_hitl_and_does_not_dispatch_by_default():
    class Policy:
        def evaluate(self, request):
            return FrontalLobeDecision(
                action=PolicyAction.REQUIRE_HITL,
                intent=request["intent"],
                target="relay",
                requires_hitl=True,
                hitl_prompt="Approve relay action?",
                trace_id="trace-hitl",
            )

    dispatched = []
    bridge = CorpusCallosum(
        frontal_lobe=Policy(),
        handlers={"Open gate": lambda request: dispatched.append(request) or {}},
    )

    result = bridge.route({"intent": "Open gate"})

    assert result["status"] == "denied"
    assert dispatched == []


def test_structured_route_dispatches_after_approver_accepts():
    decision = FrontalLobeDecision(
        action=PolicyAction.REQUIRE_HITL,
        intent="Open gate",
        target="relay",
        requires_hitl=True,
        trace_id="trace-approved",
    )

    class Policy:
        def evaluate(self, request):
            return decision

    class Approver:
        def approve(self, received_decision, context):
            assert received_decision is decision
            assert context["operator"] == "local"
            assert context["intent"] == "Open gate"
            assert "trace_id" in context
            return True

    bridge = CorpusCallosum(
        frontal_lobe=Policy(),
        handlers={"Open gate": lambda request: {"status": "simulation_only"}},
        hitl_approver=Approver(),
    )

    result = bridge.route(
        {"intent": "Open gate", "context": {"operator": "local"}}
    )

    assert result == {
        "status": "ok",
        "trace_id": "trace-approved",
        "data": {"status": "simulation_only"},
    }


def test_structured_route_never_dispatches_denied_request():
    class Policy:
        def evaluate(self, request):
            return FrontalLobeDecision(
                action=PolicyAction.DENY,
                intent=request["intent"],
                target="relay",
                reason="Policy denied this action.",
                trace_id="trace-denied",
            )

    dispatched = []
    bridge = CorpusCallosum(
        frontal_lobe=Policy(),
        handlers={
            "Disable safety interlock": lambda request: dispatched.append(request)
            or {}
        },
    )

    result = bridge.route({"intent": "Disable safety interlock"})

    assert result["status"] == "denied"
    assert dispatched == []
