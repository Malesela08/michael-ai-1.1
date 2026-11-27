import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import requests

CLOUD_API_URL = "http://localhost:8000/api/v1/telemetry/ingest"


def _database_path(db_path=None):
    if db_path is not None:
        return Path(db_path).expanduser().resolve()
    configured_path = os.getenv("MICHAEL_TELEMETRY_DB")
    if configured_path:
        return Path(configured_path).expanduser().resolve()
    return Path(__file__).resolve().parents[1] / "michael_telemetry.db"


def _event_id(row):
    serialized = json.dumps(row, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def sync_edge_telemetry(db_path=None):
    print("[SYNC BRIDGE] Connecting local Michael AI edge nodes to Michael AI 1.1 Cloud Command...")
    database_path = _database_path(db_path)
    with closing(sqlite3.connect(database_path)) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT timestamp, node_id, domain, event_type, confidence_score, status FROM telemetry_logs")
        rows = cursor.fetchall()

    if not rows:
        print("[SYNC BRIDGE] No local telemetry records found to sync.")
        return

    for row in rows:
        timestamp, node_id, domain, event_type, confidence_score, status = row
        payload = {
            "event_id": _event_id(row),
            "event_timestamp": timestamp,
            "node_id": node_id,
            "domain": domain,
            "event_type": event_type,
            "confidence_score": confidence_score,
            "status": status,
            "offline_queued": True,
        }
        try:
            response = requests.post(CLOUD_API_URL, json=payload, timeout=3)
        except requests.exceptions.RequestException as error:
            print(f"[OFFLINE MODE] Sync failed; buffered records retained: {error}")
            break

        if response.status_code != 200:
            print(f"[SYNC ERROR] Cloud responded with status {response.status_code}; record retained.")
            continue

        try:
            receipt = response.json()
        except ValueError:
            print("[SYNC ERROR] Invalid cloud receipt; record retained.")
            continue
        if (
            not isinstance(receipt, dict)
            or receipt.get("message_id") != payload["event_id"]
            or not isinstance(receipt.get("room_receipt_id"), str)
            or not receipt["room_receipt_id"]
            or receipt.get("status") not in {"success", "duplicate"}
        ):
            print("[SYNC ERROR] Cloud receipt does not match the event; record retained.")
            continue

        with closing(sqlite3.connect(database_path)) as conn, conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                DELETE FROM telemetry_logs
                WHERE timestamp = ? AND node_id IS ? AND domain IS ?
                    AND event_type IS ? AND confidence_score IS ? AND status IS ?
                """,
                row,
            )
            deleted = cursor.rowcount == 1
        if deleted:
            print(f"[SYNCED TO CLOUD] Node: {node_id} | Event: {event_type} -> Confirmed")
        else:
            print(f"[SYNCED TO CLOUD] Local event changed during upload; buffer retained.")



if __name__ == "__main__":
    sync_edge_telemetry()
