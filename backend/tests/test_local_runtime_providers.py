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


def test_hospital_generation_rejects_rewritten_negation_and_unseen_evidence(monkeypatch):
    from ai import summarizer
    from ai.schemas import EvidenceSourceRef

    record = "No current fever was reported."
    long_record = "Historical note. " * 30
    sources = {
        "FACT-1": EvidenceSourceRef(source_ref_id="FACT-1", source_type="CLINICAL_FACT", source_id=1,
                                   patient_id=8, title="Observation", excerpt=record, source_date="2025-02-01"),
        "FACT-2": EvidenceSourceRef(source_ref_id="FACT-2", source_type="CLINICAL_FACT", source_id=2,
                                   patient_id=8, title="Long entry", excerpt=long_record),
    }

    def generate(**kwargs):
        assert record in kwargs["human"]
        assert long_record not in kwargs["human"]
        return {
            "longitudinal_history": [
                {"statement": record, "source_ref_ids": ["FACT-1"]},
                {"statement": "Current fever was reported.", "source_ref_ids": ["FACT-1"]},
                {"statement": "Historical note.", "source_ref_ids": ["FACT-2"]},
                {"statement": record, "source_ref_ids": ["FACT-1", "OTHER-PATIENT"]},
            ],
            "patient_profile_overview": "Unsupported overview",
        }

    monkeypatch.setattr(summarizer, "ollama_chat_json", generate)
    result, _, metadata = summarizer._llm_structured_context(
        patient_id=8, incident_context={}, authorized_sources=sources, chunks=[], api_key="",
        model="", provider="ollama", summary_mode="HOSPITAL_DETAILED_CASE_SUMMARY",
    )
    assert [item.statement for item in result["longitudinal_history"]] == [record]
    assert result["longitudinal_history"][0].source_date == "2025-02-01"
    assert metadata["accepted_generated_statements"] == 1
    assert metadata["rejected_generated_statements"] == 3


def test_cross_patient_source_is_rejected_before_prompt_or_index(monkeypatch):
    from ai import summarizer
    from ai.schemas import EvidenceSourceRef

    source = EvidenceSourceRef(
        source_ref_id="FACT-9", source_type="CLINICAL_FACT", source_id=9,
        patient_id=2, title="Different patient", excerpt="Fictional source",
    )
    def unexpected(**kwargs):
        pytest.fail("A cross-patient source must not reach Ollama")
    monkeypatch.setattr(summarizer, "ollama_chat_json", unexpected)
    with pytest.raises(ValueError, match="Cross-patient source blocked"):
        summarizer.synthesize_structured_context(
            patient_id=1, incident_context={}, evidence_bundle={"source_refs": {"FACT-9": source}},
            rag=None, provider="ollama",
        )
