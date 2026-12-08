import json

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
