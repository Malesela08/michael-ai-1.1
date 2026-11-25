from datetime import datetime, timezone
from threading import Lock
from typing import Any


class InvestigationRoomTelemetry:
    """Record policy, HITL, and handler events in the Investigation Room."""

    def __init__(self, investigation_room: Any | None = None) -> None:
        self.investigation_room = investigation_room
        self.events: list[dict[str, Any]] = []
        self._lock = Lock()

    def record(self, event: str, payload: dict[str, Any]) -> None:
        entry = {
            "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **payload,
        }
        with self._lock:
            self.events.append(entry)

        if self.investigation_room is None:
            return

        if hasattr(self.investigation_room, "log_event"):
            self.investigation_room.log_event(entry)
        elif hasattr(self.investigation_room, "record_telemetry"):
            self.investigation_room.record_telemetry(event, entry)


class AnalyzerTelemetryBridge:
    """Forward telemetry into an analyzer and expose its summarized risk."""

    def __init__(self, analyzer: Any) -> None:
        self.analyzer = analyzer
        self.events: list[dict[str, Any]] = []

    def record(self, event: str, payload: dict[str, Any]) -> None:
        entry = {"event": event, **payload}
        self.events.append(entry)

        if hasattr(self.analyzer, "ingest_event"):
            self.analyzer.ingest_event(entry)
        elif hasattr(self.analyzer, "record_event"):
            self.analyzer.record_event(entry)

    def risk_context(self, target: str | None) -> dict[str, Any]:
        if hasattr(self.analyzer, "get_risk_summary"):
            return self.analyzer.get_risk_summary(target=target) or {}
        return {}
