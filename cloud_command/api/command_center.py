import datetime
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import arrival

app = FastAPI(title="Michael AI 1.1 Cloud Command Center", version="1.1.0")


class TelemetryPayload(BaseModel):
    node_id: str
    domain: str
    event_type: str
    confidence_score: float
    status: str
    event_id: str | None = None
    event_timestamp: str | None = None
    execution_mode: Literal["immediate", "pending"] = "immediate"
    offline_queued: bool = False
    direction: Literal["incoming", "outgoing"] = "incoming"


class ArrivalPayload(BaseModel):
    message_id: str = Field(min_length=1)
    timestamp: datetime.datetime
    sender: str = Field(min_length=1)
    type: str = Field(min_length=1)
    data: dict[str, Any]
    execution_mode: Literal["immediate", "pending"] = "immediate"
    offline_queued: bool = False
    direction: Literal["incoming", "outgoing"] = "incoming"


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


@app.post("/api/v1/arrival/messages")
def receive_message(payload: ArrivalPayload):
    message = {
        "message_id": payload.message_id,
        "timestamp": payload.timestamp.isoformat(),
        "sender": payload.sender,
        "type": payload.type,
        "data": payload.data,
        "execution_mode": payload.execution_mode,
        "offline_queued": payload.offline_queued,
        "direction": payload.direction,
    }
    try:
        database_path = _database_path()
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database_path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            receipt_id, _ = arrival.receive(conn.cursor(), message)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"status": "received", "message_id": payload.message_id, "room_receipt_id": receipt_id}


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
            if not inserted:
                existing = cursor.execute(
                    """
                    SELECT node_id, domain, event_type, confidence_score, status, event_timestamp
                    FROM cloud_telemetry_hub WHERE event_id = ?
                    """,
                    (payload.event_id,),
                ).fetchone()
                if existing != (
                    payload.node_id, payload.domain, payload.event_type,
                    payload.confidence_score, payload.status, payload.event_timestamp,
                ):
                    raise ValueError("event_id already belongs to different telemetry")
            message_id = payload.event_id or str(uuid.uuid4())
            message = {
                "message_id": message_id,
                "timestamp": payload.event_timestamp,
                "sender": payload.node_id,
                "type": payload.event_type,
                "data": {
                    "domain": payload.domain,
                    "confidence_score": payload.confidence_score,
                    "status": payload.status,
                },
                "execution_mode": payload.execution_mode,
                "offline_queued": payload.offline_queued,
                "direction": payload.direction,
            }
            receipt_id, _ = arrival.receive(cursor, message)
        return {
            "status": "success" if inserted else "duplicate",
            "synced_at": ingested_at,
            "event_timestamp": payload.event_timestamp,
            "node": payload.node_id,
            "message_id": message_id,
            "room_receipt_id": receipt_id,
        }
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/status")
def system_status():
    return {"system": "Michael AI 1.1 Cloud Command Center", "state": "ACTIVE", "mode": "Cloud Synchronization Hub"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
