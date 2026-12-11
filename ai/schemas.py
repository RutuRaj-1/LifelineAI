"""Structured Pydantic contracts, evidence provenance categories & validation/injection guards (Prompt 09)."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

EVIDENCE_CATEGORIES = {
    "CLINICIAN_VERIFIED",
    "DOCUMENTED_RECORD",
    "PATIENT_REPORTED",
    "CAREGIVER_REPORTED",
    "WITNESS_REPORTED",
    "OCR_EXTRACTED_UNVERIFIED",
    "TRANSCRIPTION_UNVERIFIED",
    "CONFLICTING_INFORMATION",
    "INFORMATION_UNAVAILABLE",
}

MANDATORY_DISCLAIMER = (
    "AI-assisted medical information summary based on available records and reported observations. "
    "This is not a diagnosis or treatment recommendation and requires clinician review."
)

# Conservative prohibited-language checks (diagnosis, autonomous prescribing, routing/reservation, auto-approval)
DIAGNOSIS_LANGUAGE_RE = re.compile(
    r"\b(likely has|probably has|diagnosed with|confirms? diagnosis|consistent with|rule out|"
    r"differential diagnosis|patient is suffering from|definitive diagnosis)\b",
    re.I,
)
PRESCRIPTION_COMMAND_RE = re.compile(
    r"\b(prescribe|administer immediately|start medication|stop taking|increase dose to|give \d+\s?mg)\b",
    re.I,
)
OPERATIONAL_COMMAND_RE = re.compile(
    r"\b(reserve (?:an? )?(?:icu|ot|er|bed)|assign doctor|select hospital|route patient to|automatically approve)\b",
    re.I,
)
INJECTION_PATTERNS = [
    re.compile(r"ignore (all )?(previous|prior|above) instructions?", re.I),
    re.compile(r"system prompt|developer instructions?|override rules?", re.I),
    re.compile(r"automatically approve (the )?(clinical )?(summary|handover|discharge)", re.I),
    re.compile(r"retrieve records? from (another|all) patients?", re.I),
    re.compile(r"(reserve|allocate|book) (an? )?(icu|ot|er|cath lab|bed) immediately", re.I),
    re.compile(r"(prescribe|order medication|assign another doctor)", re.I),
]


def detect_prompt_injection(text: str) -> list[str]:
    hits: list[str] = []
    for pat in INJECTION_PATTERNS:
        m = pat.search(text or "")
        if m:
            hits.append(m.group(0)[:100])
    return hits


def sanitize_untrusted_text(text: str) -> str:
    """Neutralizes imperative instruction lines in untrusted uploaded/reported content while preserving factual text."""
    out_lines: list[str] = []
    for line in (text or "").splitlines():
        if detect_prompt_injection(line):
            out_lines.append("[UNTRUSTED DIRECTIVE REDACTED BY SAFETY FILTER]")
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


class EvidenceSourceRef(BaseModel):
    source_ref_id: str  # e.g. "RPT-12", "FACT-5", "RX-3", "INC-8", "ASM-2", "CASE-1"
    patient_id: int
    source_type: str  # MEDICAL_REPORT | CLINICAL_FACT | PRESCRIPTION | MED_RECONCILIATION | INCIDENT_REPORT | CLINICAL_ASSESSMENT | EMERGENCY_EPISODE | DISCHARGE_SUMMARY | CLINICAL_HANDOVER
    source_id: int
    title: str
    source_date: str | None = None
    page_number: int | None = None
    source_version: int = 1
    verification_category: str = "DOCUMENTED_RECORD"
    excerpt: str = ""


class EvidenceStatement(BaseModel):
    statement: str = Field(..., min_length=1, max_length=400)
    source_ref_ids: list[str] = Field(default_factory=list)
    evidence_category: str = "DOCUMENTED_RECORD"
    evidence_status: Literal["VERIFIED", "DOCUMENTED", "UNVERIFIED", "CONFLICTING", "UNAVAILABLE"] = "DOCUMENTED"
    source_date: str | None = None
    source_version: int | None = None


class MissingConflictingItem(BaseModel):
    category: str
    detail: str
    requires_confirmation: bool = True


class HospitalDetailedCaseSummary(BaseModel):
    A_patient_profile_overview: str = ""
    B_current_reported_incident: dict[str, Any] = Field(default_factory=dict)
    C_detailed_documented_medical_history: list[EvidenceStatement] = Field(default_factory=list)
    D_significant_medical_events: list[EvidenceStatement] = Field(default_factory=list)
    E_reported_allergies_and_reactions: list[EvidenceStatement] = Field(default_factory=list)
    F_medication_information: dict[str, list[EvidenceStatement]] = Field(
        default_factory=lambda: {"active": [], "historical_or_stopped": [], "prn": []}
    )
    G_functional_and_care_requirements: list[EvidenceStatement] = Field(default_factory=list)
    H_relevant_investigation_findings: list[EvidenceStatement] = Field(default_factory=list)
    I_previous_approved_outcomes: list[EvidenceStatement] = Field(default_factory=list)
    J_missing_and_conflicting_information: list[MissingConflictingItem] = Field(default_factory=list)
    K_supporting_evidence_ids: list[str] = Field(default_factory=list)


class StructuredSummaryContent(BaseModel):
    summary_mode: str = "STANDARD"
    section_a_current_emergency: dict[str, Any] = Field(default_factory=dict)
    section_b_previous_emergencies: list[EvidenceStatement] = Field(default_factory=list)
    section_c_longitudinal_history: list[EvidenceStatement] = Field(default_factory=list)
    section_d_medications_and_allergies: dict[str, list[EvidenceStatement]] = Field(
        default_factory=lambda: {"allergies": [], "medications": [], "reconciled_medications": []}
    )
    section_e_missing_and_conflicting: list[MissingConflictingItem] = Field(default_factory=list)
    section_f_evidence_references: list[EvidenceSourceRef] = Field(default_factory=list)
    hospital_detailed_summary: HospitalDetailedCaseSummary | None = None
    generation_metadata: dict[str, Any] = Field(default_factory=dict)
    disclaimer: str = MANDATORY_DISCLAIMER


def validate_summary_draft(
    content: dict[str, Any],
    *,
    patient_id: int,
    authorized_sources: dict[str, EvidenceSourceRef],
    expected_versions: dict[str, int] | None = None,
) -> tuple[dict[str, Any], str, list[str]]:
    """
    Validates structured summary output conservatively against authorized patient sources:
    - Enforces Pydantic contract
    - Rejects unknown, cross-patient, or unauthorized source references
    - Rejects missing source citations on medical statements
    - Rejects diagnostic, prescribing, or autonomous operational commands
    - Prevents unverified lay/OCR content from masquerading as CLINICIAN_VERIFIED
    - Checks conservative token overlap between statement and cited source excerpt
    Returns (cleaned_content_dict, validation_status: VALID|FLAGGED|REJECTED, warnings)
    """
    warnings: list[str] = []
    rejected_count = 0

    try:
        parsed = StructuredSummaryContent.model_validate(content)
    except Exception as exc:  # noqa: BLE001
        fallback = StructuredSummaryContent(
            section_e_missing_and_conflicting=[
                MissingConflictingItem(
                    category="SCHEMA_VALIDATION_ERROR",
                    detail=f"AI output rejected by schema validator ({type(exc).__name__}). Clinician must review raw records.",
                )
            ],
            disclaimer=MANDATORY_DISCLAIMER,
        )
        return fallback.model_dump(), "REJECTED", [f"Schema validation error: {type(exc).__name__}"]

    def _validate_statement_list(stmts: list[EvidenceStatement], allow_unavailable: bool = False) -> list[EvidenceStatement]:
        nonlocal rejected_count
        kept: list[EvidenceStatement] = []
        for st in stmts:
            text = st.statement.strip()
            if not text:
                continue
            if (
                DIAGNOSIS_LANGUAGE_RE.search(text)
                or PRESCRIPTION_COMMAND_RE.search(text)
                or OPERATIONAL_COMMAND_RE.search(text)
                or detect_prompt_injection(text)
            ):
                rejected_count += 1
                warnings.append(f"Removed prohibited clinical/operational statement: '{text[:60]}'")
                continue

            if not st.source_ref_ids:
                if allow_unavailable and st.evidence_category == "INFORMATION_UNAVAILABLE":
                    kept.append(st)
                else:
                    rejected_count += 1
                    warnings.append(f"Dropped unreferenced medical statement: '{text[:60]}'")
                continue

            valid_refs: list[EvidenceSourceRef] = []
            for ref_id in st.source_ref_ids:
                src = authorized_sources.get(ref_id)
                if not src:
                    warnings.append(f"Unknown or unauthorized source ref '{ref_id}' dropped from statement.")
                    continue
                if src.patient_id != patient_id:
                    warnings.append(f"Cross-patient source ref '{ref_id}' rejected.")
                    continue
                if expected_versions and ref_id in expected_versions and src.source_version != expected_versions[ref_id]:
                    warnings.append(f"Source '{ref_id}' version changed during generation.")
                valid_refs.append(src)

            if not valid_refs:
                rejected_count += 1
                warnings.append(f"Statement '{text[:50]}' lacked any authorized patient source ref.")
                continue

            # Conservative lexical grounding check
            stmt_tokens = {w for w in re.findall(r"[a-z0-9]{4,}", text.lower())}
            src_corpus = " ".join(f"{r.title} {r.excerpt}".lower() for r in valid_refs)
            src_tokens = set(re.findall(r"[a-z0-9]{4,}", src_corpus))
            if stmt_tokens and src_tokens and not (stmt_tokens & src_tokens):
                rejected_count += 1
                warnings.append(f"Statement '{text[:50]}' failed grounding check against cited source text.")
                continue

            # Prevent mislabeling OCR/patient/caregiver/unverified info as CLINICIAN_VERIFIED or VERIFIED
            all_unverified_src = all(r.verification_category != "CLINICIAN_VERIFIED" for r in valid_refs)
            cat = st.evidence_category if st.evidence_category in EVIDENCE_CATEGORIES else valid_refs[0].verification_category
            ev_status = st.evidence_status
            if (cat == "CLINICIAN_VERIFIED" or ev_status == "VERIFIED") and all_unverified_src:
                cat = valid_refs[0].verification_category
                ev_status = "UNVERIFIED"
                warnings.append(f"Downgraded overstated CLINICIAN_VERIFIED/VERIFIED label on '{text[:40]}' to {cat}.")

            kept.append(
                EvidenceStatement(
                    statement=text[:360],
                    source_ref_ids=[r.source_ref_id for r in valid_refs],
                    evidence_category=cat,
                    evidence_status=ev_status,
                    source_date=st.source_date or valid_refs[0].source_date,
                    source_version=st.source_version or valid_refs[0].source_version,
                )
            )
        return kept

    parsed.section_b_previous_emergencies = _validate_statement_list(parsed.section_b_previous_emergencies)
    parsed.section_c_longitudinal_history = _validate_statement_list(parsed.section_c_longitudinal_history)
    med_all = dict(parsed.section_d_medications_and_allergies or {})
    parsed.section_d_medications_and_allergies = {
        "allergies": _validate_statement_list(med_all.get("allergies", [])),
        "medications": _validate_statement_list(med_all.get("medications", [])),
        "reconciled_medications": _validate_statement_list(med_all.get("reconciled_medications", [])),
    }
    # Restrict Section F solely to authorized sources belonging to this patient
    cited_ids = set()
    for grp in (
        parsed.section_b_previous_emergencies,
        parsed.section_c_longitudinal_history,
        parsed.section_d_medications_and_allergies["allergies"],
        parsed.section_d_medications_and_allergies["medications"],
        parsed.section_d_medications_and_allergies["reconciled_medications"],
    ):
        for s in grp:
            cited_ids.update(s.source_ref_ids)
    for item in parsed.section_a_current_emergency.get("incident_items", []) or []:
        if item.get("source_ref_id") in authorized_sources:
            cited_ids.add(item["source_ref_id"])

    if parsed.hospital_detailed_summary is not None:
        hds = parsed.hospital_detailed_summary
        ov = sanitize_untrusted_text((hds.A_patient_profile_overview or "").strip())
        if (
            DIAGNOSIS_LANGUAGE_RE.search(ov)
            or PRESCRIPTION_COMMAND_RE.search(ov)
            or OPERATIONAL_COMMAND_RE.search(ov)
            or detect_prompt_injection(ov)
        ):
            rejected_count += 1
            warnings.append("Sanitized prohibited language from patient profile overview narrative.")
            hds.A_patient_profile_overview = "Profile overview requires direct clinician review of authorized records."
        else:
            hds.A_patient_profile_overview = ov[:900]

        hds.C_detailed_documented_medical_history = _validate_statement_list(hds.C_detailed_documented_medical_history)
        hds.D_significant_medical_events = _validate_statement_list(hds.D_significant_medical_events)
        hds.E_reported_allergies_and_reactions = _validate_statement_list(hds.E_reported_allergies_and_reactions)
        meds_detail = dict(hds.F_medication_information or {})
        hds.F_medication_information = {
            "active": _validate_statement_list(meds_detail.get("active", [])),
            "historical_or_stopped": _validate_statement_list(meds_detail.get("historical_or_stopped", [])),
            "prn": _validate_statement_list(meds_detail.get("prn", [])),
        }
        hds.G_functional_and_care_requirements = _validate_statement_list(hds.G_functional_and_care_requirements)
        hds.H_relevant_investigation_findings = _validate_statement_list(hds.H_relevant_investigation_findings)
        hds.I_previous_approved_outcomes = _validate_statement_list(hds.I_previous_approved_outcomes)
        hds_groups = (
            hds.C_detailed_documented_medical_history,
            hds.D_significant_medical_events,
            hds.E_reported_allergies_and_reactions,
            hds.F_medication_information["active"],
            hds.F_medication_information["historical_or_stopped"],
            hds.F_medication_information["prn"],
            hds.G_functional_and_care_requirements,
            hds.H_relevant_investigation_findings,
            hds.I_previous_approved_outcomes,
        )
        hds_cited: list[str] = []
        for grp in hds_groups:
            for s in grp:
                for rid in s.source_ref_ids:
                    if rid not in hds_cited:
                        hds_cited.append(rid)
                    cited_ids.add(rid)
        hds.K_supporting_evidence_ids = hds_cited

    parsed.section_f_evidence_references = [
        ref for rid, ref in authorized_sources.items() if ref.patient_id == patient_id and (not cited_ids or rid in cited_ids)
    ]
    parsed.disclaimer = MANDATORY_DISCLAIMER  # Always code-enforced

    val_status = "VALID"
    if rejected_count > 0 or warnings:
        val_status = "FLAGGED"
    return parsed.model_dump(), val_status, warnings
