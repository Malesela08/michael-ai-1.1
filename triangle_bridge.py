import json
import logging
import math
import os
import secrets
import sqlite3
from datetime import datetime, timezone

import requests

from michael_ai.edge_to_cloud_sync import _validate_cloud_url

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("TriangleBridge")

class CorpusCallosumBridge:
    def __init__(self, db="michael_telemetry.db"):
        self.db = db
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE IF NOT EXISTS telemetry (id INTEGER PRIMARY KEY, source TEXT, dest TEXT, event TEXT, payload TEXT, time TEXT)")
        conn.commit()
        conn.close()
        logger.info("Triangle Bridge Initialized.")

    def dispatch(self, source, dest, event, payload):
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO telemetry (source, dest, event, payload, time) VALUES (?, ?, ?, ?, ?)",
                     (source, dest, event, json.dumps(payload), datetime.now(timezone.utc).isoformat()))
        conn.commit()
        conn.close()
        logger.info(f"Routed [{event}] from {source} -> {dest}")
        return {"status": "SUCCESS", "routed": True}

    def dispatch_handshake(
        self, source, dest, event, payload, *, cloud_url=None, api_key=None,
        timeout_seconds=5.0,
    ):
        """Record a short local pulse and send it to the authenticated cloud arrival queue."""
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and greater than zero.")
        pulse = secrets.token_hex(5)
        local_payload = {**payload, "whisper_pulse": pulse}
        self.dispatch(source, dest, event, local_payload)

        base_url = cloud_url if cloud_url is not None else os.getenv("MICHAEL_CLOUD_URL", "")
        try:
            target_base = _validate_cloud_url(
                base_url,
                allow_insecure_http=os.getenv(
                    "MICHAEL_ALLOW_INSECURE_HTTP", "false"
                ).lower() == "true",
            )
        except ValueError as error:
            return {
                "status": "queued", "routed": True, "whisper_pulse": pulse,
                "cloud_receipt": None, "error": str(error),
            }

        token = api_key if api_key is not None else os.getenv("MICHAEL_EDGE_API_KEY", "")
        if not token:
            return {
                "status": "queued", "routed": True, "whisper_pulse": pulse,
                "cloud_receipt": None,
                "error": "MICHAEL_EDGE_API_KEY is required for cloud handshakes.",
            }

        message = {
            "message_id": pulse,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sender": source,
            "type": event,
            "data": {"destination": dest, **local_payload},
            "execution_mode": "pending",
            "offline_queued": False,
            "direction": "outgoing",
        }
        try:
            response = requests.post(
                f"{target_base}/api/v1/arrival/messages",
                json=message,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                },
                timeout=timeout_seconds,
                allow_redirects=False,
            )
            if not 200 <= response.status_code < 300:
                error = f"Cloud responded with HTTP {response.status_code}"
            else:
                receipt = response.json()
                receipt_id = receipt.get("room_receipt_id") if isinstance(receipt, dict) else None
                if (
                    isinstance(receipt_id, str) and receipt_id.strip()
                    and receipt.get("message_id") == pulse
                ):
                    return {
                        "status": "success", "routed": True,
                        "whisper_pulse": pulse, "cloud_receipt": receipt_id,
                    }
                error = "Invalid or mismatched cloud receipt"
        except (requests.exceptions.RequestException, ValueError) as error:
            error = f"Cloud handshake failed: {type(error).__name__}"

        return {
            "status": "queued", "routed": True, "whisper_pulse": pulse,
            "cloud_receipt": None, "error": error,
        }

if __name__ == "__main__":
    bridge = CorpusCallosumBridge()
    print("GitHub Link:", bridge.dispatch("GitHub", "MichaelAI", "CODE_PUSH", {"commit": "HEAD"}))
    print("Cloud Link:", bridge.dispatch("MichaelAI_1.1", "Edge", "CLOUD_COMMAND", {"cmd": "GBVF_ALERT"}))
    print("Edge Link:", bridge.dispatch("Edge", "MichaelAI_1.1", "EDGE_REPORT", {"status": "SECURE"}))
