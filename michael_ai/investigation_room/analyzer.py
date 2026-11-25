import json
import logging
import math
import time
from collections import deque
from threading import Lock
from typing import Any

logging.basicConfig(level=logging.INFO, format='%(asctime)s - [INVESTIGATION ROOM] - %(levelname)s - %(message)s')

class InvestigationRoom:
    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        risk_ttl_seconds: float = 300.0,
        max_events: int = 500,
    ):
        if not math.isfinite(risk_ttl_seconds) or risk_ttl_seconds < 0:
            raise ValueError("risk_ttl_seconds must be finite and non-negative")
        if not isinstance(max_events, int) or isinstance(max_events, bool) or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        self.config = dict(config or {})
        self.risk_ttl_seconds = risk_ttl_seconds
        self.events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._risk_events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._lock = Lock()
        logging.info("Initializing Michael AI Investigation Room module...")

    def _prune_expired(self, now: float) -> None:
        for events in (self.events, self._risk_events):
            while events and now - events[0]["_ts"] > self.risk_ttl_seconds:
                events.popleft()

    def ingest_event(self, entry: dict[str, Any]) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune_expired(now)
            record = {**entry, "_ts": now}
            self.events.append(record)
            event_name = str(record.get("event", ""))
            if (
                str(record.get("risk_level", "")).lower() in {"high", "critical"}
                and record.get("source") != "policy_denial"
                and not event_name.startswith(("policy.", "hitl.", "handler."))
            ):
                self._risk_events.append(record)

    def get_risk_summary(self, target: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._prune_expired(time.monotonic())
            matching = [
                event for event in self._risk_events
                if target is None or event.get("target") == target
            ]
            event_count = len(self.events)
        return {
            "target": target,
            "elevated_risk": bool(matching),
            "event_count": event_count,
            "active_high_risk_count": len(matching),
            "reason": matching[-1].get("reason", "elevated_risk") if matching else "normal",
        }

    def analyze_telemetry(self, telemetry_data: dict[str, Any]) -> dict[str, Any]:
        """
        Cross-references incoming telemetry triggers and anomalies.
        """
        logging.info(f"Analyzing incoming event payload: {json.dumps(telemetry_data, indent=2)}")
        
        severity = str(telemetry_data.get("severity", "low")).lower()
        target = telemetry_data.get("target")
        anomaly_detected = severity in {"high", "critical"}
        
        assessment = {
            "status": "reviewed",
            "anomaly_flag": anomaly_detected,
            "action_recommended": "dispatch_alert" if anomaly_detected else "log_event",
            "target": target,
            "severity": severity,
            "anomaly_detected": anomaly_detected,
            "reason": telemetry_data.get(
                "reason", "anomalous_telemetry" if anomaly_detected else "normal"
            ),
        }
        if anomaly_detected and target:
            self.ingest_event(
                {
                    "target": target,
                    "risk_level": severity,
                    "source": "telemetry_anomaly",
                    "reason": assessment["reason"],
                }
            )
        
        logging.info(f"Investigation assessment complete: {assessment}")
        return assessment


def build_analyzer(
    config: dict[str, Any] | None = None,
) -> InvestigationRoom:
    return InvestigationRoom(config=config)

if __name__ == "__main__":
    room = InvestigationRoom()
    sample_data = {"source": "node_alpha", "event": "motion_detected", "severity": "high"}
    room.analyze_telemetry(sample_data)
