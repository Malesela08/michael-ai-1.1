import sqlite3

import pytest

from cloud_command.api import arrival


def event(message_id, event_type, mode="immediate", direction="incoming"):
    return {
        "message_id": message_id,
        "timestamp": "2026-11-27T08:00:00+00:00",
        "sender": "edge",
        "type": event_type,
        "data": {},
        "execution_mode": mode,
        "offline_queued": True,
        "direction": direction,
    }


@pytest.mark.parametrize(
    ("event_type", "department", "priority"),
    [
        ("jamming_detected", "security_emergency", "urgent"),
        ("panic_trigger", "security_emergency", "urgent"),
        ("property_telemetry", "property_smart_homes", "normal"),
        ("anti_hijack_event", "mobility_vehicles", "urgent"),
        ("water_meter_telemetry", "infrastructure_utilities", "normal"),
        ("health_check", "command_routine_sync", "normal"),
    ],
)
def test_durable_rule_routing(tmp_path, event_type, department, priority):
    with sqlite3.connect(tmp_path / "cloud.db") as conn:
        with conn:
            receipt, created = arrival.receive(conn.cursor(), event("1", event_type))
        with conn:
            duplicate, inserted = arrival.receive(conn.cursor(), event("1", event_type))
        assert created and not inserted and receipt == duplicate
        assert conn.execute(
            "SELECT department, priority FROM department_queue"
        ).fetchone() == (department, priority)
        assert conn.execute("SELECT COUNT(*) FROM blackbox_fast_lane").fetchone()[0] == (
            1 if priority == "urgent" else 0
        )
        with pytest.raises(ValueError), conn:
            arrival.receive(conn.cursor(), event("1", "different"))


def test_pending_and_escalation_and_worker_lease(tmp_path):
    with sqlite3.connect(tmp_path / "cloud.db") as conn:
        with conn:
            arrival.receive(conn.cursor(), event("pending", "panic_trigger", "pending"))
            arrival.receive(conn.cursor(), event("out", "health_check", direction="outgoing"))
        first_token, pending = arrival.claim(conn)
        assert pending[0] == "pending"
        assert arrival.finish(conn, first_token, pending, "normal", "crewai", "reviewed")
        stale_token, outgoing = arrival.claim(conn, lease_seconds=-1)
        token, reclaimed = arrival.claim(conn)
        assert not arrival.finish(conn, stale_token, outgoing, "urgent", "crewai", "stale")
        assert arrival.finish(conn, token, reclaimed, "urgent", "crewai", "reviewed")
        assert conn.execute(
            "SELECT message_id, priority, state, direction FROM department_queue ORDER BY message_id"
        ).fetchall() == [
            ("out", "urgent", "queued", "outgoing"),
            ("pending", "urgent", "pending", "incoming"),
        ]
        assert conn.execute("SELECT message_id FROM blackbox_fast_lane").fetchall() == [("out",)]


def test_rollback_does_not_leave_partial_queue_or_fast_lane(tmp_path):
    with sqlite3.connect(tmp_path / "cloud.db") as conn:
        arrival.ensure_schema(conn.cursor())
        conn.commit()
        with pytest.raises(RuntimeError), conn:
            arrival.receive(conn.cursor(), event("1", "panic_trigger"))
            raise RuntimeError("simulate failed intake")
        for table in ("arrival_messages", "department_queue", "blackbox_fast_lane"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
