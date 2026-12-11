"""Configurable LLM provider adapters for local and optional cloud inference."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx


class ProviderUnavailableError(RuntimeError):
    pass


def clean_json(raw: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?|```$", "", str(raw).strip(), flags=re.M).strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM response JSON root must be an object")
    return data


def ollama_chat_json(
    *,
    base_url: str,
    model: str,
    system: str,
    human: str,
    timeout_seconds: int = 120,
    temperature: float = 0,
    num_ctx: int = 2048,
    max_output_tokens: int = 768,
    retry_attempts: int = 2,
    response_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/api/chat"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": human},
        ],
        "stream": False,
        "format": response_schema if response_schema is not None else "json",
        "options": {
            "temperature": temperature,
            "num_ctx": num_ctx,
            "num_predict": max_output_tokens,
        },
    }
    last_error: Exception | None = None
    for attempt in range(max(1, retry_attempts)):
        try:
            response = httpx.post(url, json=payload, timeout=timeout_seconds)
            response.raise_for_status()
            body = response.json()
            raw = body.get("message", {}).get("content", "")
            return clean_json(raw)
        except (httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
            last_error = exc
    raise ProviderUnavailableError(f"Ollama unavailable or malformed after {max(1, retry_attempts)} attempt(s)") from last_error


def openai_chat_json(
    *,
    api_key: str,
    model: str,
    system: str,
    human: str,
) -> dict[str, Any]:
    from langchain_openai import ChatOpenAI

    llm = ChatOpenAI(model=model, api_key=api_key, temperature=0, timeout=25)
    raw = llm.invoke([("system", system), ("human", human)]).content
    return clean_json(str(raw))
