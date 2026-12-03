import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cloud_command.api import command_center


@pytest.fixture(autouse=True)
def cloud_secret(monkeypatch):
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "test-token")


def authenticated_client():
    return TestClient(command_center.app, headers={"Authorization": "Bearer test-token"})


@pytest.mark.parametrize("endpoint", ["/api/v1/telemetry/ingest", "/api/v1/arrival/messages"])
def test_ingestion_rejects_missing_or_invalid_tokens(monkeypatch, tmp_path, endpoint):
    database = tmp_path / "cloud.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(database))
    client = TestClient(command_center.app)
    for authorization in (None, "Bearer wrong", "Basic test-token"):
        headers = {} if authorization is None else {"Authorization": authorization}
        assert client.post(endpoint, json={}, headers=headers).status_code == 401
    monkeypatch.delenv("MICHAEL_EDGE_API_KEY")
    assert client.post(endpoint, json={}, headers={"Authorization": "Bearer test-token"}).status_code == 401
    assert not database.exists()


def test_arrival_endpoint_accepts_valid_token(monkeypatch, tmp_path):
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(tmp_path / "cloud.db"))
    response = authenticated_client().post("/api/v1/arrival/messages", json={
        "message_id": "message-1", "timestamp": "2026-11-24T09:30:00Z",
        "sender": "edge-1", "type": "telemetry", "data": {"status": "online"},
    })
    assert response.status_code == 200
    assert response.json()["message_id"] == "message-1"


def test_ingestion_is_idempotent_and_preserves_event_timestamp(
    monkeypatch, tmp_path
):
    database_path = tmp_path / "cloud.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(database_path))
    payload = command_center.TelemetryPayload(
        node_id="edge-01",
        domain="property",
        event_type="perimeter_scan",
        confidence_score=0.92,
        status="ALERT",
        event_id="sample-event-001",
        event_timestamp="2026-11-24T09:30:00+00:00",
    )

    first = command_center.ingest_telemetry(payload)
    second = command_center.ingest_telemetry(payload)

    assert first["status"] == "success"
    assert first["event_timestamp"] == payload.event_timestamp
    assert second["status"] == "duplicate"
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT event_id, event_timestamp, timestamp "
            "FROM cloud_telemetry_hub"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0:2] == ("sample-event-001", payload.event_timestamp)
    assert rows[0][2] != payload.event_timestamp


def test_existing_database_schema_is_migrated_without_losing_rows(
    monkeypatch, tmp_path
):
    database_path = tmp_path / "legacy-cloud.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(database_path))
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE cloud_telemetry_hub (
                timestamp TEXT,
                node_id TEXT,
                domain TEXT,
                event_type TEXT,
                confidence_score REAL,
                status TEXT
            )
            """
        )
        connection.execute(
            "INSERT INTO cloud_telemetry_hub VALUES (?, ?, ?, ?, ?, ?)",
            ("old-ingestion-time", "old-node", "old-domain", "old-event", 0.1, "NORMAL"),
        )

    payload = command_center.TelemetryPayload(
        node_id="edge-02",
        domain="property",
        event_type="door_open",
        confidence_score=0.5,
        status="NORMAL",
        event_id="sample-event-002",
        event_timestamp="2026-11-24T09:31:00+00:00",
    )
    command_center.ingest_telemetry(payload)

    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT node_id, event_id, event_timestamp "
            "FROM cloud_telemetry_hub ORDER BY node_id"
        ).fetchall()
    assert rows[0] == ("edge-02", "sample-event-002", payload.event_timestamp)
    assert rows[1] == ("old-node", None, None)


def test_cloud_database_path_is_explicit_or_repository_anchored(monkeypatch, tmp_path):
    configured_path = tmp_path / "telemetry.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(configured_path))
    assert command_center._database_path() == configured_path.resolve()

    monkeypatch.delenv("MICHAEL_TELEMETRY_DB")
    assert command_center._database_path() == (
        Path(command_center.__file__).resolve().parents[2] / "michael_telemetry.db"
    )


@pytest.mark.parametrize("changes", [
    {"confidence_score": -0.01}, {"confidence_score": 1.01},
    {"confidence_score": "NaN"}, {"confidence_score": "Infinity"},
    {"node_id": " "}, {"domain": "x"}, {"event_id": "x"},
    {"node_type": "aircraft"}, {"unexpected": True},
])
def test_telemetry_endpoint_rejects_invalid_input(monkeypatch, tmp_path, changes):
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(tmp_path / "cloud.db"))
    payload = {
        "node_id": "edge-01", "domain": "property", "event_type": "scan",
        "confidence_score": 0.9, "status": "ALERT", "event_id": "event-1",
    }
    payload.update(changes)
    response = authenticated_client().post("/api/v1/telemetry/ingest", json=payload)
    assert response.status_code == 422
    assert not (tmp_path / "cloud.db").exists()


def test_optional_node_type_and_message_id_are_retained(monkeypatch, tmp_path):
    database = tmp_path / "cloud.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(database))
    payload = {
        "node_id": "edge-01", "node_type": "home", "domain": "property",
        "event_type": "scan", "confidence_score": 0.9, "status": "ALERT",
        "event_id": "event-1", "message_id": "client-1",
    }
    client = authenticated_client()
    assert client.post("/api/v1/telemetry/ingest", json=payload).status_code == 200
    with sqlite3.connect(database) as conn:
        stored = json.loads(conn.execute("SELECT payload FROM arrival_messages").fetchone()[0])
    assert stored["data"]["node_type"] == "home"
    assert stored["data"]["client_message_id"] == "client-1"
    payload["node_type"] = "vehicle"
    assert client.post("/api/v1/telemetry/ingest", json=payload).status_code == 409


def test_internal_errors_are_logged_without_exposing_details(monkeypatch, caplog):
    def fail():
        raise RuntimeError("sensitive internal details")

    monkeypatch.setattr(command_center, "_database_path", fail)
    response = authenticated_client().post("/api/v1/telemetry/ingest", json={
        "node_id": "edge-01", "domain": "property", "event_type": "scan",
        "confidence_score": 0.9, "status": "ALERT",
    })
    assert response.status_code == 500
    assert response.json() == {"detail": "Telemetry ingestion failed"}
    assert "Telemetry ingestion failed" in caplog.text


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_json_numbers_return_validation_error(number):
    response = authenticated_client().post(
        "/api/v1/telemetry/ingest",
        content='{"node_id":"edge-01","domain":"home","event_type":"scan",'
                f'"confidence_score":{number},"status":"ALERT"' + "}",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "confidence_score"]
