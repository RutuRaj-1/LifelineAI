"""Configurable LLM provider adapters for local and optional cloud inference."""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx


class ProviderUnavailableError(RuntimeError):
    pass


def clean_json(raw: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?|```$", "", str(raw).strip(), flags=re.M).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            data = json.loads(text[start : end + 1])
        else:
            raise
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
    num_ctx: int = 4096,
    max_output_tokens: int = 1536,
    retry_attempts: int = 2,
    response_schema: dict[str, Any] | None = None,
    meta_out: dict[str, Any] | None = None,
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
        t0 = time.perf_counter()
        attempt_payload = dict(payload)
        if attempt > 0 and response_schema is not None:
            attempt_payload["format"] = "json"
        try:
            response = httpx.post(url, json=attempt_payload, timeout=timeout_seconds)
            response.raise_for_status()
            body = response.json()
            raw = body.get("message", {}).get("content", "")
            parsed = clean_json(raw)
            if meta_out is not None:
                done_reason = body.get("done_reason")
                meta_out.update({
                    "model": body.get("model") or model,
                    "done_reason": done_reason,
                    "truncated": done_reason == "length",
                    "prompt_eval_count": body.get("prompt_eval_count"),
                    "eval_count": body.get("eval_count"),
                    "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                    "attempt": attempt + 1,
                })
            return parsed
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
