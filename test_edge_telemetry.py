import sqlite3
from pathlib import Path

from michael_ai import edge_to_cloud_sync


class FakeResponse:
    def __init__(self, status_code=200):
        self.status_code = status_code


def test_sync_reuses_stable_id_and_original_timestamp(monkeypatch, tmp_path):
    database_path = tmp_path / "edge.db"
    event_timestamp = "2026-11-24T09:30:00+00:00"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE telemetry_logs (
                timestamp TEXT PRIMARY KEY,
                node_id TEXT,
                domain TEXT,
                event_type TEXT,
                confidence_score REAL,
                status TEXT
            )
            """
        )
        connection.execute(
            "INSERT INTO telemetry_logs VALUES (?, ?, ?, ?, ?, ?)",
            (event_timestamp, "edge-01", "property", "perimeter_scan", 0.92, "ALERT"),
        )

    requests = []
    monkeypatch.setattr(
        edge_to_cloud_sync.requests,
        "post",
        lambda url, *, json, timeout: (
            requests.append((url, json, timeout)) or FakeResponse()
        ),
    )

    edge_to_cloud_sync.sync_edge_telemetry(database_path)
    edge_to_cloud_sync.sync_edge_telemetry(database_path)

    first_payload = requests[0][1]
    second_payload = requests[1][1]
    assert first_payload["event_timestamp"] == event_timestamp
    assert first_payload["event_id"] == second_payload["event_id"]
    assert first_payload == second_payload


def test_database_path_uses_explicit_path_then_environment_then_repo_root(
    monkeypatch, tmp_path
):
    configured_path = tmp_path / "configured.db"
    explicit_path = tmp_path / "explicit.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(configured_path))

    assert edge_to_cloud_sync._database_path(explicit_path) == explicit_path.resolve()
    assert edge_to_cloud_sync._database_path() == configured_path.resolve()

    monkeypatch.delenv("MICHAEL_TELEMETRY_DB")
    assert edge_to_cloud_sync._database_path() == (
        Path(edge_to_cloud_sync.__file__).resolve().parents[1]
        / "michael_telemetry.db"
    )
