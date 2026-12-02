import hashlib
import json
import math
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable
from urllib import error as url_error, request as url_request
from urllib.parse import urlsplit

import requests

DEFAULT_CLOUD_URL = "http://localhost:8000"


def _validate_cloud_url(url: str, allow_insecure_http: bool = False) -> str:
    url = url.strip()
    parsed = urlsplit(url)
    try:
        hostname, port = parsed.hostname, parsed.port
    except ValueError as error:
        raise ValueError("Invalid cloud base URL.") from error
    if (
        not hostname or parsed.username is not None or parsed.password is not None
        or parsed.query or parsed.fragment or port == 0
    ):
        raise ValueError("Invalid cloud base URL.")
    if parsed.scheme == "https" or (
        parsed.scheme == "http"
        and (allow_insecure_http or hostname.lower() in {"localhost", "127.0.0.1", "::1"})
    ):
        return url.rstrip("/")
    raise ValueError("Cloud base URL must use https:// for remote deployments.")


def post_telemetry_with_receipt(
    payload: dict,
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout_seconds: float = 5.0,
    max_retries: int = 3,
    backoff_seconds: float = 0.5,
    allow_insecure_http: bool = False,
    opener: Callable[..., Any] | None = None,
) -> dict:
    """Post telemetry, returning success only for a matching cloud receipt."""
    if (not math.isfinite(timeout_seconds) or timeout_seconds <= 0
            or not isinstance(max_retries, int) or isinstance(max_retries, bool)
            or max_retries < 0 or not math.isfinite(backoff_seconds) or backoff_seconds < 0):
        raise ValueError("Invalid timeout, retry count, or backoff.")
    target_base = _validate_cloud_url(
        base_url if base_url is not None else os.getenv("MICHAEL_CLOUD_URL", DEFAULT_CLOUD_URL),
        allow_insecure_http=allow_insecure_http
        or os.getenv("MICHAEL_ALLOW_INSECURE_HTTP", "false").lower() == "true",
    )
    expected_id = payload.get("event_id") or payload.get("message_id")
    if not isinstance(expected_id, str) or not expected_id.strip():
        raise ValueError("Telemetry payload requires event_id or message_id.")
    if not payload.get("event_id"):
        payload = {**payload, "event_id": expected_id}
    token = api_key if api_key is not None else os.getenv("MICHAEL_EDGE_API_KEY", "")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Edge-Node-Id": str(payload.get("node_id", "unknown-edge")),
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    last_error = "Sync failed"
    for attempt in range(max_retries + 1):
        try:
            endpoint = f"{target_base}/api/v1/telemetry/ingest"
            if opener is None:
                response = requests.post(
                    endpoint, json=payload, headers=headers, timeout=timeout_seconds,
                    allow_redirects=False,
                )
                status_code = response.status_code
                data = response.json() if 200 <= status_code < 300 else None
            else:
                req = url_request.Request(
                    endpoint, data=json.dumps(payload).encode("utf-8"),
                    headers=headers, method="POST",
                )
                with closing(opener(req, timeout=timeout_seconds)) as response:
                    status_code = response.status
                    data = json.loads(response.read()) if 200 <= status_code < 300 else None
            if not 200 <= status_code < 300:
                last_error = f"Cloud responded with HTTP {status_code}"
            else:
                if isinstance(data, dict):
                    receipt_id = data.get("room_receipt_id")
                    returned_id = data.get("message_id") or data.get("event_id")
                    state = data.get("status")
                    if (isinstance(state, str) and state in {"success", "duplicate"}
                            and isinstance(receipt_id, str) and receipt_id.strip()
                            and returned_id == expected_id):
                        return {
                            "synced": True, "status": state,
                            "message_id": returned_id, "room_receipt_id": receipt_id,
                        }
                last_error = "Invalid or mismatched cloud receipt"
        except requests.exceptions.RequestException as error:
            last_error = f"Cloud request failed: {type(error).__name__}"
        except (url_error.URLError, TimeoutError) as error:
            last_error = f"Cloud request failed: {type(error).__name__}"
        except ValueError:
            last_error = "Invalid JSON cloud receipt"
        if attempt < max_retries:
            time.sleep(backoff_seconds * (2 ** attempt))
    return {
        "synced": False, "status": "queued", "message_id": expected_id,
        "room_receipt_id": None, "error": last_error,
    }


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
        receipt = post_telemetry_with_receipt(payload)
        if not receipt["synced"]:
            print(f"[SYNC ERROR] {receipt['error']}; record retained.")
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
