import json
import os
import sys
from types import SimpleNamespace

import pytest

from michael_ai.frontal_lobe_crew import (
    CrewAIDispatchWorkflow,
    DispatchPlan,
    create_dispatch_crew,
)
from michael_ai.frontal_lobe import FrontalLobeDecision, PolicyAction
from michael_ai.parietal_lobe import ParietalLobeSpatialRoom


class Crew:
    def __init__(self, plan=None):
        self.plan = plan or DispatchPlan(steps=["spatial_context", "validate_dispatch_packet"])
        self.inputs = []

    def kickoff(self, inputs):
        self.inputs.append(inputs)
        return SimpleNamespace(pydantic=self.plan)


def test_crew_factory_configures_bounded_structured_planning(monkeypatch):
    class Component:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    monkeypatch.setitem(sys.modules, "crewai", SimpleNamespace(
        Agent=Component, Crew=Component, Task=Component,
        Process=SimpleNamespace(sequential="sequential"),
    ))
    crew = create_dispatch_crew("configured-model")
    agent = crew.kwargs["agents"][0]
    task = crew.kwargs["tasks"][0]
    assert agent.kwargs["llm"] == "configured-model"
    assert agent.kwargs["allow_delegation"] is False
    assert task.kwargs["output_pydantic"] is DispatchPlan
    assert crew.kwargs["tracing"] is False
    assert crew.kwargs["share_crew"] is False
    assert os.environ["CREWAI_DISABLE_TELEMETRY"] == "true"
    with pytest.raises(ValueError):
        create_dispatch_crew(None)


@pytest.mark.parametrize("live_fire", [False, True])
def test_workflow_routes_selected_context_and_validated_packets_offline(live_fire):
    room = ParietalLobeSpatialRoom(live_fire=live_fire)
    for kind, entity_id in (("zone", "north"), ("property", "home"), ("vehicle", "car")):
        room.update_position(kind, entity_id, -25, 28, context={"private": entity_id})
    crew = Crew()
    workflow = CrewAIDispatchWorkflow(crew, spatial_room=room, live_fire=live_fire)
    incident = {"event": "alarm", "private": "do not send to model"}
    result = workflow.prepare(
        incident, ["owner", "police"], [{"file_reference": "clip.mp4"}],
        spatial_entities=[("zone", "north"), ("property", "home"), ("vehicle", "car")],
    )
    assert result["status"] == "ok"
    assert result["data"]["live_fire"] is False
    packets = result["data"]["packets"]
    assert [packet["recipient"] for packet in packets] == ["owner", "police"]
    assert all(packet["incident"] == incident for packet in packets)
    assert [packets[0]["spatial_context"][kind][0]["entity_id"]
            for kind in ("zone", "property", "vehicle")] == ["north", "home", "car"]
    packets[0]["spatial_context"]["zone"][0]["context"]["private"] = "changed"
    assert packets[1]["spatial_context"]["zone"][0]["context"]["private"] == "north"
    assert json.loads(crew.inputs[0]["metadata"]) == {
        "recipient_count": 2, "file_count": 1, "spatial_entity_count": 3,
    }
    assert room._dispatch.live_fire is False
    assert room.fire(packets[0]) == {"status": "blocked", "reason": "live_fire is disabled"}


def test_workflow_forces_live_fire_off_when_creating_room():
    workflow = CrewAIDispatchWorkflow(Crew(), live_fire=True)
    packet = workflow.prepare({"event": "alarm"}, ["owner"])["data"]["packets"][0]
    assert workflow.spatial_room._dispatch.live_fire is False
    assert workflow.spatial_room.fire(packet)["reason"] == "live_fire is disabled"


@pytest.mark.parametrize("action,approved,expected", [
    (PolicyAction.DENY, True, "denied"),
    (PolicyAction.REQUIRE_HITL, False, "denied"),
    (PolicyAction.REQUIRE_HITL, True, "ok"),
])
def test_policy_and_trusted_approval_gate_crew_and_chamber(action, approved, expected):
    class Policy:
        def evaluate(self, request):
            return FrontalLobeDecision(action=action, intent=request["intent"], trace_id="trace")

    crew = Crew()
    workflow = CrewAIDispatchWorkflow(crew, frontal_lobe=Policy(), approver=lambda _: approved)
    result = workflow.prepare({"event": "alarm", "hitl_approved": True}, ["owner"])
    assert result["status"] == expected
    assert len(crew.inputs) == (1 if expected == "ok" else 0)


def test_hitl_requires_trusted_approver():
    class Policy:
        def evaluate(self, request):
            return FrontalLobeDecision(
                action=PolicyAction.REQUIRE_HITL, intent=request["intent"]
            )

    crew = Crew()
    result = CrewAIDispatchWorkflow(crew, frontal_lobe=Policy()).prepare(
        {"event": "alarm", "hitl_approved": True}, ["owner"]
    )
    assert result["status"] == "denied"
    assert not crew.inputs


@pytest.mark.parametrize("kwargs", [
    {"recipients": ["unknown"]},
    {"recipients": ["owner", "owner"]},
    {"recipients": ["owner"], "files": [{"file_reference": " "}]},
    {"recipients": ["owner"], "spatial_entities": [("vehicle", "missing")]},
])
def test_workflow_reuses_chamber_validation(kwargs):
    with pytest.raises((ValueError, KeyError)):
        CrewAIDispatchWorkflow(Crew()).prepare({"event": "alarm"}, **kwargs)


def test_invalid_crew_plan_does_not_chamber():
    class Room(ParietalLobeSpatialRoom):
        def chamber_incident(self, *args, **kwargs):
            pytest.fail("invalid plan must not reach the chamber")

    crew = Crew(DispatchPlan(steps=["validate_dispatch_packet"]))
    with pytest.raises(ValueError, match="invalid dispatch preparation plan"):
        CrewAIDispatchWorkflow(crew, spatial_room=Room()).prepare({"event": "alarm"}, ["owner"])
