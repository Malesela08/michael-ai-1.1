"""Policy-gated CrewAI planning for offline spatial dispatch preparation."""

import json
import os
from collections.abc import Callable
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from corpus_callosum.intent_router import CorpusCallosum, FrontalLobePolicy
from michael_ai.hub_services import HitlGate
from michael_ai.investigation_room.frontal_lobe import FrontalLobeDecision
from michael_ai.parietal_lobe import ParietalLobeSpatialRoom


class DispatchPlan(BaseModel):
    steps: list[Literal["spatial_context", "validate_dispatch_packet"]]


class PlanningCrew(Protocol):
    def kickoff(self, inputs: dict[str, Any]) -> Any: ...


def create_dispatch_crew(llm: Any) -> PlanningCrew:
    """Create a CrewAI planner using an explicitly supplied model."""
    if llm is None:
        raise ValueError("an explicitly configured LLM is required")
    os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
    os.environ["CREWAI_DISABLE_TRACKING"] = "true"
    os.environ["CREWAI_TRACING_ENABLED"] = "false"
    from crewai import Agent, Crew, Process, Task

    agent = Agent(
        role="Dispatch preparation planner",
        goal="Plan offline spatial context and dispatch packet validation.",
        backstory="You plan preparation only; you cannot send alerts or approve actions.",
        llm=llm,
        allow_delegation=False,
        max_iter=1,
        max_retry_limit=0,
        verbose=False,
    )
    task = Task(
        description=(
            "Plan offline dispatch preparation for the provided counts: {metadata}. "
            "Return the steps spatial_context then validate_dispatch_packet. "
            "Do not send alerts or make approval decisions."
        ),
        expected_output="A JSON object with an ordered steps list.",
        agent=agent,
        output_pydantic=DispatchPlan,
    )
    return Crew(
        agents=[agent], tasks=[task], process=Process.sequential,
        verbose=False, memory=False, share_crew=False, tracing=False,
    )


class CrewAIDispatchWorkflow:
    """Run a bounded crew plan through frontal policy and the spatial chamber."""

    def __init__(
        self,
        crew: PlanningCrew,
        *,
        spatial_room: ParietalLobeSpatialRoom | None = None,
        frontal_lobe: FrontalLobePolicy | None = None,
        approver: Callable[[FrontalLobeDecision], bool] | None = None,
        live_fire: bool = False,
    ) -> None:
        if not isinstance(live_fire, bool):
            raise TypeError("live_fire must be a boolean")
        self.crew = crew
        self.spatial_room = spatial_room if spatial_room is not None else ParietalLobeSpatialRoom(
            live_fire=live_fire
        )
        self.frontal_lobe = frontal_lobe
        self.approver = HitlGate(approver=approver)

    def prepare(
        self,
        incident: dict[str, Any],
        recipients: list[str],
        files: list[dict[str, Any]] | None = None,
        *,
        spatial_entities: list[tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Return policy status and, when allowed, validated offline packets."""
        def execute(_context: dict[str, Any]) -> dict[str, Any]:
            metadata = {
                "recipient_count": len(recipients) if isinstance(recipients, list) else None,
                "file_count": len(files) if isinstance(files, list) else None,
                "spatial_entity_count": (
                    len(spatial_entities) if isinstance(spatial_entities, list) else None
                ),
            }
            result = self.crew.kickoff(inputs={"metadata": json.dumps(metadata)})
            plan = result.pydantic
            if not isinstance(plan, DispatchPlan) or plan.steps != [
                "spatial_context", "validate_dispatch_packet"
            ]:
                raise ValueError("CrewAI returned an invalid dispatch preparation plan")
            packets = self.spatial_room.chamber_incident(
                incident, recipients, files, spatial_entities=spatial_entities
            )
            return {"plan": plan.model_dump(), "packets": packets, "live_fire": False}

        router = CorpusCallosum(
            frontal_lobe=self.frontal_lobe,
            hitl_approver=self.approver,
            handlers={"dispatch.prepare": execute},
        )
        return router.route({"intent": "dispatch.prepare"})
