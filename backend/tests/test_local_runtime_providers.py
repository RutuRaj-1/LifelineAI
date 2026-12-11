import json
from types import SimpleNamespace

import httpx
import pytest

from ai.provider import ProviderUnavailableError, clean_json, ollama_chat_json


def test_clean_json_accepts_structured_object():
    assert clean_json('{"status":"ok"}') == {"status": "ok"}


def test_clean_json_rejects_malformed_payload():
    with pytest.raises(json.JSONDecodeError):
        clean_json("{not-json")


def test_ollama_provider_uses_local_chat_endpoint(monkeypatch):
    captured = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"message": {"content": '{"status":"ok"}'}}

    def fake_post(url, json, timeout):
        captured.update(url=url, json=json, timeout=timeout)
        return Response()

    monkeypatch.setattr(httpx, "post", fake_post)
    result = ollama_chat_json(
        base_url="http://127.0.0.1:11434",
        model="gemma3:1b",
        system="system",
        human="human",
        timeout_seconds=42,
    )
    assert result == {"status": "ok"}
    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["timeout"] == 42
    assert captured["json"]["format"] == "json"


def test_ollama_provider_reports_unavailable(monkeypatch):
    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("offline", request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"))

    monkeypatch.setattr(httpx, "post", unavailable)
    with pytest.raises(ProviderUnavailableError):
        ollama_chat_json(
            base_url="http://127.0.0.1:11434",
            model="gemma3:1b",
            system="system",
            human="human",
            retry_attempts=2,
        )


@pytest.mark.parametrize(
    ("answer", "mode", "ids"),
    [
        ({"evidence_ids": [2]}, "CONFIGURED_LLM", [2]),
        ({"evidence_ids": [9]}, "DETERMINISTIC_FALLBACK", [1, 2]),
        ({"evidence_ids": [1], "diagnosis": "unsupported"}, "DETERMINISTIC_FALLBACK", [1, 2]),
    ],
)
def test_longitudinal_model_can_only_select_authorized_evidence(monkeypatch, answer, mode, ids):
    from ai import longitudinal

    def select(**kwargs):
        assert kwargs["response_schema"]["properties"]["evidence_ids"]["items"]["enum"] == [1, 2]
        return answer

    monkeypatch.setattr(longitudinal, "ollama_chat_json", select)
    agent = SimpleNamespace(
        provider="ollama", ollama_base_url="http://127.0.0.1:11434", ollama_model="gemma3:1b",
        ollama_timeout_seconds=10, ollama_num_ctx=2048,
    )
    evidence = [{"id": 1, "excerpt": "Record A"}, {"id": 2, "excerpt": "Record B"}]
    result = longitudinal.summarize_profile(agent, evidence, allow_model=True)
    assert result["generation_mode"] == mode
    assert result["highlights"] == [evidence[item_id - 1] for item_id in ids]
