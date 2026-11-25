import logging
from collections.abc import Callable
from typing import Any

from corpus_callosum.intent_router import HandlerFn, TelemetryRecorder
from michael_ai.investigation_room.frontal_lobe import FrontalLobeDecision
from michael_ai.investigation_room.telemetry import InvestigationRoomTelemetry


logger = logging.getLogger(__name__)


class HitlGate:
    """Require explicit, structured approval for a policy decision."""

    def __init__(
        self,
        telemetry: TelemetryRecorder | None = None,
        approver: Callable[[FrontalLobeDecision], bool] | None = None,
    ) -> None:
        self.telemetry = telemetry
        self._approver = approver

    def approve(
        self, decision: FrontalLobeDecision, context: dict[str, Any]
    ) -> bool:
        if self._approver is None:
            return False
        try:
            result = self._approver(decision)
        except Exception:
            logger.exception("HITL approver failed for trace %s", decision.trace_id)
            return False
        if not isinstance(result, bool):
            logger.error("HITL approver returned a non-boolean result for trace %s", decision.trace_id)
            return False
        return result


def build_handlers(
    *,
    telemetry: TelemetryRecorder | None = None,
    water_meter_handler: HandlerFn | None = None,
    perimeter_handler: HandlerFn | None = None,
    forensic_handler: HandlerFn | None = None,
    relay_handler: HandlerFn | None = None,
    can_handler: HandlerFn | None = None,
) -> dict[str, HandlerFn]:
    """Build structured adapters around the local Michael AI operations."""
    handlers = {
        "water_meter.read": water_meter_handler or _unavailable("water_meter"),
        "perimeter.scan": perimeter_handler
        or _unavailable("perimeter_camera"),
        "forensic.record": forensic_handler or _unavailable("forensic_vault"),
        "relay.execute": relay_handler or _unavailable("relay_controller"),
        "vehicle.telemetry": can_handler or _unavailable("can_interceptor"),
    }
    return handlers


def _unavailable(name: str) -> HandlerFn:
    def handle(_request: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "unavailable",
            "target": name,
            "message": f"No local handler is configured for '{name}'.",
        }

    return handle
