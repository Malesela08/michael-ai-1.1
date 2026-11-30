"""Offline-first event routing and incident timeline for Michael AI edge nodes."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


@dataclass
class CortexEvent:
    source: str
    lobe: str
    event_type: str
    severity: str = "INFO"
    payload: dict[str, Any] = field(default_factory=dict)
    offline_only: bool = True
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class MichaelCortex:
    """Route events to local subscribers and retain bounded local history."""

    def __init__(
        self, max_timeline_events: int = 2000, max_sync_queue: int = 500
    ) -> None:
        if max_timeline_events < 0:
            raise ValueError("max_timeline_events must be non-negative")
        if max_sync_queue < 0:
            raise ValueError("max_sync_queue must be non-negative")

        self.max_timeline_events = max_timeline_events
        self.max_sync_queue = max_sync_queue
        self._subscribers: dict[str, list[Callable[[CortexEvent], None]]] = {}
        self.incident_timeline: list[CortexEvent] = []
        self._cloud_sync_queue: list[CortexEvent] = []

    def subscribe(
        self, topic: str, handler: Callable[[CortexEvent], None]
    ) -> None:
        """Subscribe to an event type, or to all events with ``"*"``."""
        self._subscribers.setdefault(topic, []).append(handler)

    def emit(self, event: CortexEvent) -> None:
        """Record locally before notifying subscribers or queuing sync work."""
        self.incident_timeline.append(event)
        if len(self.incident_timeline) > self.max_timeline_events:
            del self.incident_timeline[
                : len(self.incident_timeline) - self.max_timeline_events
            ]

        if not event.offline_only and event.severity in {"WARN", "CRITICAL"}:
            self._cloud_sync_queue.append(event)
            if len(self._cloud_sync_queue) > self.max_sync_queue:
                del self._cloud_sync_queue[
                    : len(self._cloud_sync_queue) - self.max_sync_queue
                ]

        for handler in self._subscribers.get(event.event_type, []):
            handler(event)
        for handler in self._subscribers.get("*", []):
            handler(event)

    def replay_incident(
        self, limit: int = 50, severity: str | None = None
    ) -> list[dict[str, Any]]:
        """Return the newest matching timeline entries in chronological order."""
        if limit < 0:
            raise ValueError("limit must be non-negative")

        events = self.incident_timeline
        if severity:
            events = [event for event in events if event.severity == severity]
        selected_events = events[-limit:] if limit else []
        return [
            {
                "timestamp": event.timestamp,
                "lobe": event.lobe,
                "source": event.source,
                "event_type": event.event_type,
                "severity": event.severity,
                "payload": event.payload,
            }
            for event in selected_events
        ]

    def drain_cloud_sync_batch(self, batch_size: int = 50) -> list[dict[str, Any]]:
        """Remove and return a bounded batch for a caller-managed cloud sync."""
        if batch_size < 0:
            raise ValueError("batch_size must be non-negative")

        batch = self._cloud_sync_queue[:batch_size]
        del self._cloud_sync_queue[: len(batch)]
        return [asdict(event) for event in batch]
