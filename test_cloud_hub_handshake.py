import json
import sqlite3

from corpus_callosum.mcp_router import MCPRouter
from corpus_callosum.router import CorpusCallosumBridge as QueryRouter
from triangle_bridge import CorpusCallosumBridge as TriangleBridge


class FakeResponse:
    status_code = 200

    def __init__(self, message_id=""):
        self.message_id = message_id

    def json(self):
        return {"message_id": self.message_id, "room_receipt_id": "receipt-1"}


def test_triangle_handshake_posts_ten_byte_pulse_and_requires_cloud_receipt(
    monkeypatch, tmp_path
):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse(kwargs["json"]["message_id"])

    monkeypatch.setenv("MICHAEL_CLOUD_URL", "https://cloud.example")
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "test-token")
    monkeypatch.setattr("triangle_bridge.requests.post", fake_post)
    bridge = TriangleBridge(db=tmp_path / "edge.db")

    result = bridge.dispatch_handshake(
        "edge-1", "cloud-hub", "MCP_QUERY", {"query": {"status": "check"}}
    )

    assert result["status"] == "success"
    assert len(result["whisper_pulse"].encode("ascii")) == 10
    assert calls[0][0] == "https://cloud.example/api/v1/arrival/messages"
    assert calls[0][1]["headers"]["Authorization"] == "Bearer test-token"
    assert calls[0][1]["json"]["data"]["whisper_pulse"] == result["whisper_pulse"]
    with sqlite3.connect(bridge.db) as connection:
        stored = json.loads(connection.execute(
            "SELECT payload FROM telemetry"
        ).fetchone()[0])
    assert stored["whisper_pulse"] == result["whisper_pulse"]


def test_triangle_handshake_round_trips_through_authenticated_cloud_api(
    monkeypatch, tmp_path
):
    from fastapi.testclient import TestClient
    from cloud_command.api.command_center import app

    cloud_db = tmp_path / "cloud.db"
    monkeypatch.setenv("MICHAEL_TELEMETRY_DB", str(cloud_db))
    monkeypatch.setenv("MICHAEL_CLOUD_URL", "https://cloud.example")
    monkeypatch.setenv("MICHAEL_EDGE_API_KEY", "test-token")
    client = TestClient(app)
    monkeypatch.setattr(
        "triangle_bridge.requests.post",
        lambda url, **kwargs: client.post(
            "/api/v1/arrival/messages",
            json=kwargs["json"],
            headers=kwargs["headers"],
        ),
    )

    result = TriangleBridge(db=tmp_path / "edge.db").dispatch_handshake(
        "edge-1", "cloud-hub", "MCP_QUERY", {"query": {"status": "check"}}
    )

    assert result["status"] == "success"
    with sqlite3.connect(cloud_db) as connection:
        message = json.loads(connection.execute(
            "SELECT payload FROM arrival_messages"
        ).fetchone()[0])
    assert message["message_id"] == result["whisper_pulse"]
    assert len(result["whisper_pulse"].encode("ascii")) == 10


def test_triangle_handshake_queues_without_a_configured_token(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("MICHAEL_CLOUD_URL", "https://cloud.example")
    monkeypatch.delenv("MICHAEL_EDGE_API_KEY", raising=False)
    monkeypatch.setattr(
        "triangle_bridge.requests.post",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    result = TriangleBridge(db=tmp_path / "edge.db").dispatch_handshake(
        "edge-1", "cloud-hub", "MCP_QUERY", {"query": {}}
    )

    assert result["status"] == "queued"
    assert result["cloud_receipt"] is None
    assert "MICHAEL_EDGE_API_KEY" in result["error"]
    assert not calls


def test_mcp_router_uses_triangle_handshake_hook():
    class Bridge:
        def dispatch_handshake(self, source, dest, event, payload):
            return {
                "status": "success", "source": source, "dest": dest,
                "event": event, "payload": payload,
            }

    result = MCPRouter(edge_cloud_bridge=Bridge()).execute_query(
        "analytical_cognition_bridge", {"signal": "edge"}
    )

    assert result["status"] == "success"
    assert result["event"] == "MCP_QUERY"
    assert result["payload"] == {"query": {"signal": "edge"}}


def test_corpus_router_uses_triangle_handshake_hook_for_mcp_and_stackql():
    class Bridge:
        def __init__(self):
            self.calls = []

        def dispatch_handshake(self, *args):
            self.calls.append(args)
            return {"status": "success"}

    transport = Bridge()
    router = QueryRouter(edge_cloud_bridge=transport)
    router.register_mcp_server("property", {})
    assert router.route_query("property", {"action": "inspect"}) == {
        "status": "success"
    }

    router.initialize_stackql({})
    assert router.route_query("infrastructure", {"action": "read"}) == {
        "status": "success"
    }
    assert [call[2] for call in transport.calls] == ["MCP_QUERY", "STACKQL_QUERY"]
