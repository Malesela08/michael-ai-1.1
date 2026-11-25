import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from uuid import uuid4

from .telemetry import AnalyzerTelemetryBridge


class PolicyAction(str, Enum):
    ALLOW = "allow"
    REQUIRE_HITL = "require_hitl"
    DENY = "deny"


@dataclass(frozen=True)
class FrontalLobeDecision:
    action: PolicyAction
    intent: str
    target: str | None = None
    reason: str = ""
    risk_level: str = "low"
    trace_id: str = ""
    requires_hitl: bool = False
    hitl_prompt: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_allowed(self) -> bool:
        return self.action == PolicyAction.ALLOW


class FrontalLobe:
    """Apply local policy before an intent reaches an execution handler."""

    _relay_intent = re.compile(
        r"\b(relay|immobilizer|siren|gate|ignition)\b",
        re.IGNORECASE,
    )
    _relay_action = re.compile(
        r"\b(trigger|activate|engage|open|close|lock|unlock|arm|disarm)\b",
        re.IGNORECASE,
    )

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        analyzer_bridge: AnalyzerTelemetryBridge | None = None,
    ) -> None:
        self.config = dict(config or {})
        self.analyzer_bridge = analyzer_bridge

    def evaluate(
        self,
        request: dict[str, Any] | str,
        context: dict[str, Any] | None = None,
    ) -> FrontalLobeDecision:
        if isinstance(request, str):
            intent = request
            context = dict(context or {})
        else:
            intent = str(request.get("intent") or "")
            context = dict(request)
        trace_id = str(context.get("trace_id") or uuid4())
        target = context.get("target")
        risk_summary = (
            self.analyzer_bridge.risk_context(target)
            if self.analyzer_bridge is not None
            else {}
        )
        elevated_risk = bool(risk_summary.get("elevated_risk"))

        if intent == "vehicle.engine_kill" and elevated_risk:
            return FrontalLobeDecision(
                action=PolicyAction.REQUIRE_HITL,
                intent=intent,
                target=target,
                reason="analyzer_elevated_risk",
                risk_level="high",
                trace_id=trace_id,
                requires_hitl=True,
                hitl_prompt=(
                    "Elevated risk detected by InvestigationRoom analyzer. "
                    "Confirm engine kill?"
                ),
            )

        relay_action = context.get("action")
        relay_action_requested = relay_action not in (None, "status")
        if self._relay_intent.search(intent) and (
            self._relay_action.search(intent) or relay_action_requested
        ):
            target_action = relay_action or "requested relay action"
            return FrontalLobeDecision(
                action=PolicyAction.REQUIRE_HITL,
                intent=intent,
                target="relay_controller",
                reason=(
                    "Relay actions require explicit human approval before dispatch."
                ),
                risk_level="high",
                trace_id=trace_id,
                requires_hitl=True,
                hitl_prompt=(
                    f"Approve relay action '{target_action}'? "
                    "No handler will be called without trusted human approval."
                ),
            )

        return FrontalLobeDecision(
            action=PolicyAction.ALLOW,
            intent=intent,
            target=target,
            reason="No high-risk action was detected.",
            trace_id=trace_id,
        )
