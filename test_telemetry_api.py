import sqlite3
from pathlib import Path

from cloud_command.api import command_center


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
