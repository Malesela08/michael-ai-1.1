import json
import sqlite3
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from cloud_command.api import arrival, command_center, triage_worker
from corpus_callosum.bridge import CorpusCallosumBridge


@pytest.fixture
def cloud_db(monkeypatch, tmp_path):
    path = tmp_path / "cloud.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(path))
    for key in ("MICHAEL_CREW_PROVIDER", "MICHAEL_CREW_MODEL", "MICHAEL_CREW_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    return path


def message(message_id, event_type, execution_mode="immediate", **data):
    return command_center.ArrivalPayload(
        message_id=message_id,
        timestamp="2026-11-27T08:00:00Z",
        sender="edge-1",
        type=event_type,
        data=data,
        execution_mode=execution_mode,
        offline_queued=True,
    )


def test_receipt_idempotency_and_durable_fast_lane(cloud_db):
    payload = message("a", "vehicle_hijack", status="ALERT")
    receipt = command_center.receive_message(payload)
    assert receipt == command_center.receive_message(payload)
    assert receipt["status"] == "received"
    assert receipt["message_id"] == "a"
    assert receipt["room_receipt_id"]

    records = CorpusCallosumBridge().read_fast_lane(db_path=cloud_db)
    assert len(records) == 1
    assert records[0]["payload"]["offline_queued"] is True
    assert CorpusCallosumBridge().read_fast_lane(records[0]["sequence"], cloud_db) == []
    with pytest.raises(HTTPException) as error:
        command_center.receive_message(message("a", "status_check"))
    assert error.value.status_code == 409


def test_pending_and_normal_do_not_enter_fast_lane(cloud_db):
    command_center.receive_message(message("pending", "security_alarm", "pending"))
    command_center.receive_message(message("normal", "status_check"))
    with sqlite3.connect(cloud_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM blackbox_fast_lane").fetchone()[0] == 0
        rows = conn.execute(
            "SELECT message_id, priority, execution_mode FROM arrival_messages ORDER BY message_id"
        ).fetchall()
    assert rows == [("normal", "normal", "immediate"), ("pending", "urgent", "pending")]


def test_review_escalates_without_downgrading_and_fallback_is_recorded(cloud_db, monkeypatch):
    command_center.receive_message(message("urgent", "perimeter_breach"))
    command_center.receive_message(message("escalate", "status_check"))
    command_center.receive_message(message("fallback", "status_check"))
    real_review = triage_worker.review_with_crew
    monkeypatch.setattr(triage_worker, "review_with_crew", lambda _: ("normal", "crewai", "reviewed"))
    assert triage_worker.process_one(cloud_db)
    monkeypatch.setattr(triage_worker, "review_with_crew", lambda _: ("urgent", "crewai", "reviewed"))
    assert triage_worker.process_one(cloud_db)
    monkeypatch.setattr(triage_worker, "review_with_crew", real_review)
    assert triage_worker.process_one(cloud_db)
    with sqlite3.connect(cloud_db) as conn:
        reviews = conn.execute(
            "SELECT message_id, priority, review_source FROM arrival_messages ORDER BY message_id"
        ).fetchall()
        fast_lane = conn.execute("SELECT message_id FROM blackbox_fast_lane ORDER BY message_id").fetchall()
    assert reviews == [("escalate", "urgent", "crewai"), ("fallback", "normal", "rules"),
                       ("urgent", "urgent", "crewai")]
    assert fast_lane == [("escalate",), ("urgent",)]


def test_crewai_is_configured_and_receives_only_metadata(monkeypatch):
    monkeypatch.setenv("MICHAEL_CREW_PROVIDER", "ollama")
    monkeypatch.setenv("MICHAEL_CREW_MODEL", "example")
    monkeypatch.setenv("MICHAEL_CREW_BASE_URL", "http://localhost:11434")
    calls = {}

    class FakeLLM:
        def __init__(self, **kwargs):
            calls["llm"] = kwargs

    class FakeAgent:
        def __init__(self, **kwargs):
            calls["agent"] = kwargs

    class FakeTask:
        def __init__(self, **kwargs):
            calls["task"] = kwargs

    class FakeCrew:
        def __init__(self, **kwargs):
            calls["crew"] = kwargs

        def kickoff(self, inputs):
            calls["inputs"] = inputs
            return SimpleNamespace(pydantic=triage_worker.Review(priority="urgent"))

    monkeypatch.setitem(sys.modules, "crewai", SimpleNamespace(
        LLM=FakeLLM, Agent=FakeAgent, Task=FakeTask, Crew=FakeCrew,
        Process=SimpleNamespace(sequential="sequential"),
    ))
    result = triage_worker.review_with_crew({
        "type": "status_check", "sender": "private", "data": {"status": "NORMAL", "secret": "private"},
    })
    assert result[:2] == ("urgent", "crewai")
    assert calls["llm"]["model"] == "ollama/example"
    assert calls["llm"]["base_url"] == "http://localhost:11434"
    assert json.loads(calls["inputs"]["event"]) == {"type": "status_check", "status": "NORMAL"}
    assert calls["crew"]["tracing"] is False


def test_abandoned_claim_is_recovered_and_old_worker_cannot_finish(cloud_db):
    command_center.receive_message(message("a", "status_check"))
    with sqlite3.connect(cloud_db) as conn:
        first_token, row = arrival.claim(conn, lease_seconds=-1)
        next_token, next_row = arrival.claim(conn)
        assert not arrival.finish(conn, first_token, row, "urgent", "crewai", "stale")
        assert arrival.finish(conn, next_token, next_row, "normal", "rules", "fallback")
        assert conn.execute("SELECT COUNT(*) FROM blackbox_fast_lane").fetchone()[0] == 0


@pytest.mark.parametrize(
    ("event_type", "department", "priority"),
    [
        ("jamming_detected", "security_emergency", "urgent"),
        ("distress_alert", "security_emergency", "urgent"),
        ("property_telemetry", "property_smart_homes", "normal"),
        ("anti_hijack_event", "mobility_vehicles", "urgent"),
        ("water_meter_telemetry", "infrastructure_utilities", "normal"),
        ("health_check", "command_routine_sync", "normal"),
    ],
)
def test_department_routing_is_rule_first(cloud_db, event_type, department, priority):
    command_center.receive_message(message("event", event_type))
    with sqlite3.connect(cloud_db) as conn:
        assert conn.execute(
            "SELECT department, priority, direction, state FROM department_queue"
        ).fetchone() == (department, priority, "incoming", "queued")


def test_outgoing_uses_same_rules_without_changing_local_bridge(cloud_db):
    receipt = CorpusCallosumBridge().queue_outgoing({
        "message_id": "out-1",
        "timestamp": "2026-11-27T08:00:00Z",
        "sender": "command",
        "type": "panic_trigger",
        "data": {"file_reference": "incident.json"},
    })
    assert receipt["message_id"] == "out-1"
    with sqlite3.connect(cloud_db) as conn:
        assert conn.execute(
            "SELECT department, direction, priority FROM department_queue"
        ).fetchone() == ("security_emergency", "outgoing", "urgent")
        assert conn.execute("SELECT message_id FROM blackbox_fast_lane").fetchone() == ("out-1",)
