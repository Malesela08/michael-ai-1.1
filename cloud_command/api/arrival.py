"""Durable arrival queue and black-box fast lane."""

import datetime
import json
import sqlite3
import uuid


URGENT_MARKERS = (
    "hijack", "security", "safety", "perimeter_breach", "intrusion",
    "emergency", "fire", "medical", "assault", "jamming", "panic", "distress",
)

DEPARTMENT_EVENTS = {
    "security_emergency": {
        "security_alert", "intrusion_detected", "hijack_attempt",
        "jamming_detected", "panic_trigger", "distress_alert",
    },
    "property_smart_homes": {
        "property_telemetry", "smart_home_event", "estate_alert", "pothole_report",
    },
    "mobility_vehicles": {
        "vehicle_telemetry", "anti_hijack_event", "fleet_ping", "anpr_detection", "speed_event",
    },
    "infrastructure_utilities": {
        "infrastructure_alert", "water_meter_telemetry", "substation_event", "cable_theft_alert",
    },
}


def department_for(event_type):
    normalized = event_type.lower().replace(" ", "_").replace("-", "_")
    for department, event_types in DEPARTMENT_EVENTS.items():
        if normalized in event_types:
            return department
    return "command_routine_sync"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def rule_priority(event_type, status=""):
    normalized = event_type.lower().replace(" ", "_").replace("-", "_")
    return "urgent" if str(status).upper() in {"ALERT", "URGENT", "CRITICAL"} or any(
        marker in normalized for marker in URGENT_MARKERS
    ) else "normal"


def ensure_schema(cursor):
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS arrival_messages (
            message_id TEXT PRIMARY KEY,
            receipt_id TEXT NOT NULL UNIQUE,
            payload TEXT NOT NULL,
            received_at TEXT NOT NULL,
            priority TEXT NOT NULL,
            execution_mode TEXT NOT NULL,
            review_state TEXT NOT NULL DEFAULT 'queued',
            review_source TEXT,
            review_detail TEXT,
            lease_token TEXT,
            lease_until TEXT
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS blackbox_fast_lane (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id TEXT NOT NULL UNIQUE,
            recorded_at TEXT NOT NULL,
            payload TEXT NOT NULL,
            FOREIGN KEY (message_id) REFERENCES arrival_messages(message_id)
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS department_queue (
            message_id TEXT PRIMARY KEY,
            department TEXT NOT NULL,
            direction TEXT NOT NULL,
            priority TEXT NOT NULL,
            state TEXT NOT NULL,
            queued_at TEXT NOT NULL,
            FOREIGN KEY (message_id) REFERENCES arrival_messages(message_id)
        )
        """
    )


def record_fast_lane(cursor, message_id, payload):
    cursor.execute(
        "INSERT OR IGNORE INTO blackbox_fast_lane "
        "(message_id, recorded_at, payload) VALUES (?, ?, ?)",
        (message_id, now(), payload),
    )


def receive(cursor, message):
    """Insert a message and its fast-lane record in the caller's transaction."""
    ensure_schema(cursor)
    encoded = json.dumps(message, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    existing = cursor.execute(
        "SELECT receipt_id, payload FROM arrival_messages WHERE message_id = ?",
        (message["message_id"],),
    ).fetchone()
    if existing:
        if existing[1] != encoded:
            raise ValueError("message_id already belongs to a different payload")
        return existing[0], False

    receipt_id = str(uuid.uuid4())
    priority = rule_priority(message["type"], message["data"].get("status", ""))
    cursor.execute(
        """
        INSERT INTO arrival_messages
            (message_id, receipt_id, payload, received_at, priority, execution_mode)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (message["message_id"], receipt_id, encoded, now(), priority, message["execution_mode"]),
    )
    cursor.execute(
        "INSERT INTO department_queue (message_id, department, direction, priority, state, queued_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            message["message_id"], department_for(message["type"]),
            message.get("direction", "incoming"), priority,
            "pending" if message["execution_mode"] == "pending" else "queued", now(),
        ),
    )
    if priority == "urgent" and message["execution_mode"] == "immediate":
        record_fast_lane(cursor, message["message_id"], encoded)
    return receipt_id, True


def claim(conn, lease_seconds=120):
    """Claim one queued or abandoned review for a worker."""
    token = str(uuid.uuid4())
    current = datetime.datetime.now(datetime.timezone.utc)
    expires = (current + datetime.timedelta(seconds=lease_seconds)).isoformat()
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            """
            SELECT message_id, payload, priority, execution_mode FROM arrival_messages
            WHERE review_state = 'queued'
               OR (review_state = 'processing' AND lease_until < ?)
            ORDER BY CASE priority WHEN 'urgent' THEN 0 ELSE 1 END, received_at
            LIMIT 1
            """,
            (current.isoformat(),),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE arrival_messages SET review_state = 'processing', "
                "lease_token = ?, lease_until = ? WHERE message_id = ?",
                (token, expires, row[0]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return (token, row) if row else None


def finish(conn, token, row, reviewed_priority, source, detail):
    message_id, payload, rule_result, execution_mode = row
    priority = "urgent" if "urgent" in (rule_result, reviewed_priority) else "normal"
    with conn:
        updated = conn.execute(
            """
            UPDATE arrival_messages
            SET priority = ?, review_state = 'reviewed', review_source = ?,
                review_detail = ?, lease_token = NULL, lease_until = NULL
            WHERE message_id = ? AND review_state = 'processing' AND lease_token = ?
            """,
            (priority, source, detail, message_id, token),
        ).rowcount
        if updated and priority == "urgent" and execution_mode == "immediate":
            record_fast_lane(conn, message_id, payload)
        if updated:
            conn.execute(
                "UPDATE department_queue SET priority = ? WHERE message_id = ?",
                (priority, message_id),
            )
    return bool(updated)
