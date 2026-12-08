import datetime
import hmac
import logging
import math
import os
import sqlite3
import uuid
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from src.core.logic.communications import build_contact_links
from src.core.logic.sms_failover import (
    AlertMetadata,
    SMSDispatchError,
    dispatch_relay_sms,
)

from . import arrival

app = FastAPI(title="Michael AI 1.1 Cloud Command Center", version="1.1.0")
logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


def require_edge_token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    expected = os.getenv("MICHAEL_EDGE_API_KEY", "")
    if not expected or credentials is None or not hmac.compare_digest(
        credentials.credentials.encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(
            status_code=401, detail="Invalid or missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    return value


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, error: RequestValidationError):
    return JSONResponse(
        status_code=422, content={"detail": _json_safe(jsonable_encoder(error.errors()))}
    )


class TelemetryPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    node_id: str = Field(min_length=2, max_length=128)
    node_type: Literal["home", "vehicle", "property", "unknown"] = "unknown"
    domain: str = Field(min_length=2, max_length=64)
    event_type: str = Field(min_length=2, max_length=64)
    confidence_score: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    status: str = Field(min_length=1, max_length=64)
    event_id: str | None = Field(default=None, min_length=4, max_length=128)
    event_timestamp: str | None = Field(default=None, min_length=8, max_length=64)
    message_id: str | None = Field(default=None, min_length=4, max_length=128)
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


class SMSRelayPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    number: str = Field(pattern=r"^\+[1-9][0-9]{1,14}$")
    message: str = Field(min_length=1, max_length=1600)
    device_id: str | None = Field(default=None, max_length=128)
    zone_or_vehicle_id: str | None = Field(default=None, max_length=128)
    confidence_score: float | None = Field(
        default=None, ge=0, le=1, allow_inf_nan=False
    )
    allow_paid: bool = Field(default=False, strict=True)


@app.post("/api/v1/sms/relay", dependencies=[Depends(require_edge_token)])
def relay_sms(payload: SMSRelayPayload):
    metadata = AlertMetadata(
        device_id=payload.device_id,
        zone_or_vehicle_id=payload.zone_or_vehicle_id,
        confidence_score=payload.confidence_score,
    )
    try:
        result = dispatch_relay_sms(
            payload.number, payload.message, metadata, allow_paid=payload.allow_paid
        )
    except SMSDispatchError as error:
        raise HTTPException(status_code=503, detail="SMS relay unavailable") from error
    return {
        "provider": result.provider,
        "delivery_confirmed": False,
        "fallback_errors": [asdict(error) for error in result.fallback_errors],
    }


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


@app.post("/api/v1/arrival/messages", dependencies=[Depends(require_edge_token)])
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


@app.post("/api/v1/telemetry/ingest", dependencies=[Depends(require_edge_token)])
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
            if "node_type" in payload.model_fields_set:
                message["data"]["node_type"] = payload.node_type
            if payload.message_id is not None:
                message["data"]["client_message_id"] = payload.message_id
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
    except Exception:
        logger.exception("Telemetry ingestion failed")
        raise HTTPException(status_code=500, detail="Telemetry ingestion failed") from None


@app.get("/api/v1/status")
def system_status():
    return {"system": "Michael AI 1.1 Cloud Command Center", "state": "ACTIVE", "mode": "Cloud Synchronization Hub"}


@app.get("/contact", response_class=HTMLResponse)
def contact_page():
    try:
        links = build_contact_links(os.getenv("MICHAEL_BUSINESS_PHONE_NUMBER", ""))
    except ValueError as error:
        raise HTTPException(status_code=503, detail="Business contact is not configured.") from error
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Contact Michael AI</title>
  <style>
    body {{ font: 1rem system-ui, sans-serif; max-width: 40rem; margin: 3rem auto; padding: 0 1rem; }}
    nav {{ display: flex; flex-wrap: wrap; gap: .75rem; }}
    a {{ background: #164a83; color: white; padding: .75rem 1rem; border-radius: .4rem; text-decoration: none; }}
    a:focus-visible {{ outline: 3px solid #111; outline-offset: 3px; }}
  </style>
</head>
<body>
  <main>
    <h1>Contact us</h1>
    <p>Choose an app to contact the business. Your provider may charge for calls or SMS.</p>
    <nav aria-label="Contact options">
      <a href="{links["whatsapp"]}">WhatsApp</a>
      <a href="{links["phone"]}">Call</a>
      <a href="{links["sms"]}">SMS</a>
    </nav>
  </main>
</body>
</html>"""


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
