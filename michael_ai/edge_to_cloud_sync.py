import hashlib
import json
import os
import sqlite3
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
    try:
        conn = sqlite3.connect(_database_path(db_path))
        cursor = conn.cursor()
        cursor.execute("SELECT timestamp, node_id, domain, event_type, confidence_score, status FROM telemetry_logs")
        rows = cursor.fetchall()
        conn.close()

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
            }
            try:
                response = requests.post(CLOUD_API_URL, json=payload, timeout=3)
                if response.status_code == 200:
                    print(f"[SYNCED TO CLOUD] Node: {node_id} | Event: {event_type} -> Success")
                else:
                    print(f"[SYNC ERROR] Cloud responded with status {response.status_code}")
            except requests.exceptions.ConnectionError:
                print("[OFFLINE MODE] Cloud command center unreachable. Edge node operating autonomously.")
                break
    except Exception as e:
        print(f"[ERROR] Sync bridge failure: {e}")


if __name__ == "__main__":
    sync_edge_telemetry()
