import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import requests

from michael_ai import edge_to_cloud_sync
from michael_ai import corpus_callosum as corpus_callosum_module
from michael_ai.corpus_callosum import CorpusCallosumBridge


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return {
            "status": "success",
            "message_id": self.payload["event_id"],
            "room_receipt_id": "receipt-1",
        }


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
            requests.append((url, json, timeout)) or FakeResponse(payload=json)
        ),
    )

    assert edge_to_cloud_sync.sync_edge_telemetry(database_path) is None
    assert edge_to_cloud_sync.sync_edge_telemetry(database_path) is None

    assert len(requests) == 1
    assert requests[0][1]["event_timestamp"] == event_timestamp
    assert requests[0][1]["event_id"] == edge_to_cloud_sync._event_id(
        (
            event_timestamp,
            "edge-01",
            "property",
            "perimeter_scan",
            0.92,
            "ALERT",
        )
    )
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM telemetry_logs").fetchone()[0] == 0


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


def test_bridge_and_sync_resolve_same_paths_from_different_directories(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(CorpusCallosumBridge, "init_db", lambda self: None)
    monkeypatch.delenv("MICHAEL_TELEMETRY_DB", raising=False)
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    bridge = CorpusCallosumBridge()
    monkeypatch.chdir(other_dir)

    assert Path(bridge.db_path) == edge_to_cloud_sync._database_path()
    configured = tmp_path / "configured.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(configured))
    assert Path(CorpusCallosumBridge().db_path) == edge_to_cloud_sync._database_path()
    explicit = tmp_path / "explicit.db"
    assert Path(CorpusCallosumBridge(db_path=explicit).db_path) == (
        edge_to_cloud_sync._database_path(explicit)
    )


def test_live_event_and_replay_use_same_id_and_utc_timestamp(monkeypatch, tmp_path):
    database_path = tmp_path / "edge.db"
    payloads = []

    def fake_post(url, *, json, timeout):
        payloads.append(json)
        return FakeResponse(payload=json)

    monkeypatch.setattr(edge_to_cloud_sync.requests, "post", fake_post)
    bridge = CorpusCallosumBridge(db_path=database_path)
    bridge.route_intent("edge-01", "property", "perimeter_scan", 1)
    assert payloads == []
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT timestamp, node_id, domain, event_type, confidence_score, status "
            "FROM telemetry_logs"
        ).fetchone()
    edge_to_cloud_sync.sync_edge_telemetry(database_path)

    assert len(payloads) == 1
    timestamp = datetime.fromisoformat(payloads[0]["event_timestamp"])
    assert timestamp.utcoffset() == timedelta(0)
    assert row[0] == payloads[0]["event_timestamp"]
    assert edge_to_cloud_sync._event_id(row) == payloads[0]["event_id"]


def test_offline_event_remains_available_for_replay(monkeypatch, tmp_path):
    database_path = tmp_path / "edge.db"
    def offline_post(url, *, json, timeout):
        raise requests.ConnectionError("offline")

    bridge = CorpusCallosumBridge(db_path=database_path)
    bridge.route_intent("edge-01", "property", "perimeter_scan", 0.9)
    monkeypatch.setattr(edge_to_cloud_sync.requests, "post", offline_post)

    assert edge_to_cloud_sync.sync_edge_telemetry(database_path) is None
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM telemetry_logs").fetchone()[0] == 1

    payloads = []
    monkeypatch.setattr(
        edge_to_cloud_sync.requests,
        "post",
        lambda url, *, json, timeout: payloads.append(json) or FakeResponse(payload=json),
    )

    assert edge_to_cloud_sync.sync_edge_telemetry(database_path) is None

    assert len(payloads) == 1
    with sqlite3.connect(database_path) as connection:
        row = connection.execute("SELECT COUNT(*) FROM telemetry_logs").fetchone()
    assert row[0] == 0


def test_non_success_response_retains_buffered_event(monkeypatch, tmp_path):
    database_path = tmp_path / "edge.db"
    bridge = CorpusCallosumBridge(db_path=database_path)
    bridge.route_intent("edge-01", "property", "perimeter_scan", 0.9)
    monkeypatch.setattr(
        edge_to_cloud_sync.requests,
        "post",
        lambda url, *, json, timeout: FakeResponse(status_code=503),
    )

    assert edge_to_cloud_sync.sync_edge_telemetry(database_path) is None

    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM telemetry_logs").fetchone()[0] == 1


def test_mismatched_receipt_retains_buffered_event(monkeypatch, tmp_path):
    database_path = tmp_path / "edge.db"
    CorpusCallosumBridge(db_path=database_path).route_intent(
        "edge-01", "property", "perimeter_scan", 0.9
    )

    class WrongReceipt:
        status_code = 200

        def json(self):
            return {"status": "success", "message_id": "wrong", "room_receipt_id": "receipt"}

    monkeypatch.setattr(edge_to_cloud_sync.requests, "post", lambda *args, **kwargs: WrongReceipt())
    edge_to_cloud_sync.sync_edge_telemetry(database_path)
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM telemetry_logs").fetchone()[0] == 1


def test_local_event_hash_deduplicates_repeated_buffer_insert(monkeypatch, tmp_path):
    database_path = tmp_path / "edge.db"
    fixed_timestamp = "2026-11-24T09:30:00+00:00"
    real_datetime = datetime

    class FixedDateTime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime.fromisoformat(fixed_timestamp)

    monkeypatch.setattr(corpus_callosum_module.datetime, "datetime", FixedDateTime)
    bridge = CorpusCallosumBridge(db_path=database_path)
    bridge.route_intent("edge-01", "property", "perimeter_scan", 0.9)
    bridge.route_intent("edge-01", "property", "perimeter_scan", 0.9)

    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            "SELECT timestamp, node_id, domain, event_type, confidence_score, status, event_id "
            "FROM telemetry_logs"
        ).fetchall()

    assert len(rows) == 1
    assert rows[0][-1] == edge_to_cloud_sync._event_id(rows[0][:-1])


def test_local_schema_migration_preserves_rows_and_backfills_event_hash(tmp_path):
    database_path = tmp_path / "legacy-edge.db"
    row = (
        "2026-11-24T09:30:00+00:00",
        "edge-01",
        "property",
        "perimeter_scan",
        0.9,
        "ALERT",
    )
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
            row,
        )

    CorpusCallosumBridge(db_path=database_path)

    with sqlite3.connect(database_path) as connection:
        migrated_rows = connection.execute(
            "SELECT timestamp, node_id, domain, event_type, confidence_score, status, event_id "
            "FROM telemetry_logs"
        ).fetchall()
    assert migrated_rows == [(*row, edge_to_cloud_sync._event_id(row))]
