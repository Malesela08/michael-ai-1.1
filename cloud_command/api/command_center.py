import datetime
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Michael AI 1.1 Cloud Command Center", version="1.1.0")


class TelemetryPayload(BaseModel):
    node_id: str
    domain: str
    event_type: str
    confidence_score: float
    status: str
    event_id: str | None = None
    event_timestamp: str | None = None


def _database_path():
    configured_path = os.getenv("MICHAEL_TELEMETRY_DB")
    if configured_path:
        return Path(configured_path).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "michael_telemetry.db"


def _ensure_schema(cursor):
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS cloud_telemetry_hub (
            timestamp TEXT,
            node_id TEXT,
            domain TEXT,
            event_type TEXT,
            confidence_score REAL,
            status TEXT,
            event_id TEXT,
            event_timestamp TEXT
        )
        """
    )
    columns = {
        row[1] for row in cursor.execute("PRAGMA table_info(cloud_telemetry_hub)")
    }
    if "event_id" not in columns:
        cursor.execute("ALTER TABLE cloud_telemetry_hub ADD COLUMN event_id TEXT")
    if "event_timestamp" not in columns:
        cursor.execute(
            "ALTER TABLE cloud_telemetry_hub ADD COLUMN event_timestamp TEXT"
        )
    cursor.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS cloud_telemetry_event_id "
        "ON cloud_telemetry_hub(event_id)"
    )


@app.post("/api/v1/telemetry/ingest")
def ingest_telemetry(payload: TelemetryPayload):
    ingested_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    try:
        database_path = _database_path()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            cursor = conn.cursor()
            _ensure_schema(cursor)
            cursor.execute(
                """
                INSERT OR IGNORE INTO cloud_telemetry_hub
                    (timestamp, node_id, domain, event_type, confidence_score, status,
                     event_id, event_timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ingested_at,
                    payload.node_id,
                    payload.domain,
                    payload.event_type,
                    payload.confidence_score,
                    payload.status,
                    payload.event_id,
                    payload.event_timestamp,
                ),
            )
            inserted = cursor.rowcount == 1
        return {
            "status": "success" if inserted else "duplicate",
            "synced_at": ingested_at,
            "event_timestamp": payload.event_timestamp,
            "node": payload.node_id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/status")
def system_status():
    return {"system": "Michael AI 1.1 Cloud Command Center", "state": "ACTIVE", "mode": "Cloud Synchronization Hub"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
