import requests

import orchestrator
from corpus_callosum import CorpusCallosum
from llamafile_client import LlamafileClient


class FakeClient:
    def __init__(self):
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(prompt)
        return {"status": "active", "response": "Local answer"}


def test_deterministic_tool_runs_before_local_client(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(
        orchestrator, "query_water_meter", lambda: {"status": "local"}
    )

    assert orchestrator.query_lamla("Check water meter", llm_client=client) == {
        "status": "local"
    }
    assert client.prompts == []


def test_recognized_unavailable_rule_does_not_call_local_client():
    client = FakeClient()

    result = orchestrator.query_lamla("Check RF spectrum", llm_client=client)

    assert result["status"] == "unavailable"
    assert client.prompts == []


def test_unmatched_query_uses_explicit_local_client():
    client = FakeClient()

    result = orchestrator.query_lamla("Explain the situation", llm_client=client)

    assert result == {"status": "active", "response": "Local answer"}
    assert client.prompts == ["Explain the situation"]


def test_missing_client_returns_local_fallback():
    assert orchestrator.query_lamla("Explain the situation") == {
        "status": "error",
        "message": "No matching route or active agent handler available.",
    }


def test_unreachable_llamafile_reports_unavailable(monkeypatch):
    def fail_post(*args, **kwargs):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr("llamafile_client.requests.post", fail_post)

    result = orchestrator.query_lamla(
        "Explain the situation", llm_client=LlamafileClient()
    )

    assert result["status"] == "unavailable"
    assert "connection refused" in result["message"]


def test_client_connection_exception_returns_unavailable():
    class OfflineClient:
        def generate(self, prompt):
            raise requests.Timeout("local model timed out")

    result = CorpusCallosum(llm_client=OfflineClient()).route_intent(
        "Explain the situation"
    )

    assert result == {
        "status": "unavailable",
        "message": "Local text generation is unavailable: local model timed out",
    }
