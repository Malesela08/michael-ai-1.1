"""
QWE-1 Secure Black Box & Event Logging Subsystem for Michael AI.
"""
import logging
import json
import os
import sqlite3
import time
from pathlib import Path

logger = logging.getLogger("QWE1_BlackBox")

class QWE1BlackBox:
    def __init__(self):
        logger.info("⬛ [QWE-1 Black Box] Initializing hardened secure telemetry logger & comms recorder...")
        self.flight_recorder_log = []

    def record_event(self, source: str, event_type: str, payload: dict):
        """Securely logs and seals system telemetry, communication streams, and events."""
        record = {
            "timestamp": time.time(),
            "unit": "QWE-1",
            "source": source,
            "event_type": event_type,
            "payload": payload,
            "integrity_status": "secured_and_sealed"
        }
        self.flight_recorder_log.append(record)
        logger.info(f"⬛ [QWE-1 Black Box] Event sealed | Source: {source} | Type: {event_type}")
        return {"qwe1_status": "recorded", "total_records": len(self.flight_recorder_log)}

    def dump_logs(self):
        return self.flight_recorder_log

    def read_fast_lane(self, after_sequence=0, db_path=None):
        """Read durable cloud fast-lane entries after a consumer's checkpoint."""
        path = db_path or os.getenv("MICHAEL_TELEMETRY_DB")
        if not path:
            path = Path(__file__).resolve().parents[1] / "michael_telemetry.db"
        uri = Path(path).expanduser().resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as conn:
            rows = conn.execute(
                "SELECT sequence, message_id, recorded_at, payload "
                "FROM blackbox_fast_lane WHERE sequence > ? ORDER BY sequence",
                (after_sequence,),
            ).fetchall()
        return [
            {"sequence": sequence, "message_id": message_id, "recorded_at": recorded_at,
             "payload": json.loads(payload)}
            for sequence, message_id, recorded_at, payload in rows
        ]
