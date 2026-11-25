from collections.abc import Callable
from typing import Any

from corpus_callosum import CorpusCallosum
from michael_ai.hub_services import (
    HitlGate,
    build_handlers,
)
from michael_ai.investigation_room.analyzer import build_analyzer
from michael_ai.investigation_room.frontal_lobe import FrontalLobe, FrontalLobeDecision
from michael_ai.investigation_room.telemetry import AnalyzerTelemetryBridge


def create_hub(
    config: dict[str, Any] | None = None,
    *,
    approver: Callable[[FrontalLobeDecision], bool] | None = None,
) -> CorpusCallosum:
    analyzer = build_analyzer(config=config or {})
    telemetry = AnalyzerTelemetryBridge(analyzer=analyzer)
    frontal_lobe = FrontalLobe(config=config or {}, analyzer_bridge=telemetry)
    hitl_approver = HitlGate(telemetry=telemetry, approver=approver)
    handlers = build_handlers(telemetry=telemetry)
    return CorpusCallosum(
        frontal_lobe=frontal_lobe,
        handlers=handlers,
        telemetry=telemetry,
        hitl_approver=hitl_approver,
    )
