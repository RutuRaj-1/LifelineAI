# LifeLine AI — System Architecture (Final v0.6.0 / Prompt 11/11)

> **Core Principle:** *Move Information Before the Patient, Not After.*

LifeLine AI connects **Family Everyday Care**, **Family-First Emergency Initiation**, **Verified Hospital Readiness & Physical Bed Inventory**, **Doctor Roster & Escalation**, **Evidence-Grounded Six-Agent AI Intelligence**, and **Post-Emergency Care Continuity** across four synchronized workspaces (**Family**, **Patient Emergency**, **Hospital**, **Doctor**) plus a strictly PHI-isolated **Admin Verification Console**.

---

## 1. End-to-End Platform Architecture

```mermaid
flowchart TB
    subgraph Clients["Frontend React 18 + TypeScript Workspaces (Vite SPA)"]
        FAM["/family · Household & Vault"]
        PAT["/patient/emergency/:caseId · Emergency Workspace"]
        HOSP["/hospital · Command Center, Beds & Referrals"]
        DOC["/doctor · Clinical Workspace & Handover"]
        ADM["/admin · Onboarding & Credential Verification (No PHI)"]
    end

    subgraph API["FastAPI Backend (backend/app/main.py — 298 /api routes, /health, /ws)"]
        AUTH["Auth + RBAC + Rate Limit (security.py, auth.py)"]
        SEC["Access & Scoped Sharing (access_service.py, emergency_sharing_service.py)"]
        CORE["Domain Services (37 modules: referrals, beds, encounters, doctors, continuity)"]
        SCHED["Background Workers (reminder_worker_loop, runner.py startup recovery)"]
        HUB["Scoped WebSocket Hub (events.py — live per-emit DB checks)"]
    end

    subgraph AI["Six-Agent AI & OCR/RAG Pipeline (ai/)"]
        ING["OCR & Page Chunking (ocr.py, chunking.py)"]
        VEC["Patient-Isolated VectorStore (FAISS / NumPy / Keyword)"]
        AGENTS["LangGraph 6 Agents (Emergency, Medical, Summary, Hospital, Doctor, Notification)"]
        GUARD["Grounding & Non-Diagnostic Guard (summarizer.py, schemas.py)"]
    end

    subgraph Store["Persistence & Storage (Native Firestore Only)"]
        DB[("Cloud Firestore\nLive lifeline-ai-cdabc\nStaged Commit + uniqueness_guards")]
        FILES["Private Local Upload Dir / Firebase Storage\n(Magic-Byte + Path Traversal Guarded)"]
        CACHE["Redis / In-Process Dict Fallback"]
    end

    Clients <-->|"REST JSON + JWT / Multipart"| API
    Clients <-->|"WS Signal-Only Refetch"| HUB
    API --> CORE --> DB
    CORE --> FILES
    CORE --> AI
    ING --> VEC --> AGENTS --> GUARD --> DB
    API <--> CACHE
```

---

## 2. Safety & Authority Boundaries (Enforced Server-Side)

1. **Information-Only Non-Diagnostic AI:** `ai/summarizer.py` and `ai/agents.py` extract and organize facts from authorized evidence (`EvidenceSourceRef`), strip inferential wording (`DIAGNOSIS_LANGUAGE`), and drop uncited claims. AI **never** diagnoses, prescribes, reserves beds, assigns hospitals, or verifies clinical records (`HospitalAgent.route()`/`reserve()` raise `RuntimeError` if invoked).
2. **Physician-Only Clinical Authority:** Only verified `doctor` accounts with active case/encounter assignment may sign initial assessments, approve/reject `ClinicalHandover`, verify `EmergencyOutcome` clinical sign-offs, approve `DischargeSummary`, or verify `MedicationReconciliation`. `admin` accounts are blocked `HTTP 403` from patient PHI, handovers, audio incidents, and RAG evidence retrieval.
3. **Explicit Receiving-Hospital Acceptance & Bed Turnaround Separation:** Candidate hospitals discovered during emergency SOS never receive protected PHI until granted an explicit `EmergencyInformationSharingGrant` (revocable live). An `ACCEPTED` referral locks capacity atomically via `uq_case_single_active_accepted`. Inpatient `ADMITTED` outcomes keep physical beds `OCCUPIED`; planned `TRANSFERRED` outcomes preserve `OCCUPIED` beds until physical departure is explicitly confirmed; `DISCHARGED` releases beds into `CLEANING` turnaround before re-attestation.
4. **Honest Fallback Degradation:** When `OPENAI_API_KEY`, `GOOGLE_MAPS_API_KEY`, Redis, or Ollama are unconfigured locally, subsystems fall back deterministically (`DETERMINISTIC_FALLBACK`, haversine/unmeasured travel telemetry, in-memory cache, `hashing-384`) and surface exact capability statuses via `/health` and `/api/health`.
5. **Configurable Local LLM & Semantic Embeddings:** `LLM_PROVIDER=ollama` (`gemma3:1b`) and `EMBEDDING_PROVIDER=ollama` (`nomic-embed-text:latest`, 768-d) invoke only loopback Ollama endpoints; `rag.py` rejects/re-embeds mixed embedding dimensions automatically without mutating original source reports. The frontend receives status through FastAPI and never calls Ollama or Firestore directly.
## Document-derived health history

The previous Family Vault uploader sent a fixed `prescription` category. The timeline used upload metadata and OCR status to represent report activity, and successful OCR appeared as reviewed. Ingestion stopped at text and embeddings, which left the clinical timeline and fact workspace without historical information from the report.

The existing upload route validates file content, checks patient-scoped SHA-256 duplicates and commits the report before processing. OCR, deterministic candidate extraction and embedding run outside Firestore transactions. The ingestion commit publishes report status, active chunks and versioned medical events together. Selected reprocessing advances the source version and supersedes current derived rows. A fresh access check precedes publication for patient and family report uploads.

Structured extraction walks the pages and recognizes dated lines and labeled clinical fields. It preserves partial dates and ranges, uses an explicit report date for relative dates, and leaves ambiguous numeric dates unresolved. A source excerpt and page remain available for each candidate, with a chunk ID when the complete excerpt matches a stored chunk. Candidates carry no clinical verification. The profile view reads current source-linked evidence and does not perform model inference. The emergency evidence loader can use a bounded set of historical candidates from reports already permitted by its recipient scope.

Processing is synchronous on the current upload and reprocess routes. Durable processing recovery, model-assisted document extraction, broader summary synthesis and versioned sharing packets remain future work.
## Live database boundary

The backend initializes one named Firebase Admin app with a service account bound to the configured project and reuses its authenticated client for the default Cloud Firestore database. Filtered reads and uniqueness checks propagate query failures instead of retrying as unscoped collection reads. The compatibility layer still applies some ordering, pagination and predicates in process. Deployment of repository index definitions requires separate authorization.
Family workspace reprocessing uses the same persisted document task as upload. The task captures the input report version and optional category correction. The worker checks ownership at execution and publishes its terminal state in the transaction that publishes the report, chunks and derived events. A failed retry leaves previously processed evidence available.

## Map-First Emergency Coordination & Routing Privacy

- **Geographic Discovery & Separation of Consent:** `EmergencyHospitalMap.tsx` and `HospitalCoordinationPanel.tsx` acquire device GPS locally (`EmergencyWorkspaceHeader.tsx`, explicitly distinguishing acting device vs. patient coordinates and `>150 m` low-accuracy or `>10 m` stale telemetry) and query `GET /api/emergency/{case_id}/hospital-discovery` (default `6 km`, expandable to `10 km`, `20 km`, or all verified). Clicking markers or selecting hospitals inspects readiness (`ER_BED`, `ICU_BED`, `GENERAL_BED`, oxygen units, staffing, `FUNCTIONAL`/`ACTIVE`/`LIMITED` status) and fetches road geometry (`GET /api/emergency/{case_id}/travel-estimate`) without sending PHI to routing providers or granting hospital data access until the user submits pre-arrival referral/sharing requests.
- **Evidence-Grounded Brief Preservation:** `AiEmergencyMedicalBrief.tsx` presents `AiContextDraft.structured_content` (`section_a..f`), status badges (`Ready`, `Deterministic Fallback`, `Queued`, `Processing`, `Partial`, `Validation Failed`, `Stale`), and source inspection while preserving the previous valid brief if regeneration fails.

## Live Journey Tracking, Throttling & Cross-Dashboard Synchronization (Phase 02)

- **Bounded Location Persistence & Out-of-Order Protection:** `EmergencyService.update_journey_location()` updates bounded latest coordinates on `EmergencyCase`, enforces coordinate bounds (`lat [-90,90]`, `lng [-180,180]`, `accuracy > 0`), ignores out-of-order delayed browser timestamps (`client_timestamp_ms < journey_last_client_ts_ms`), rejects superseded `journey_id`s (`HTTP 409`), throttles pings `< 5 s` / `< 20 m`, and emits deduplicated `PATIENT_APPROACHING` alerts (`<= 250 m` when accuracy `<= 150 m`).
- **Scoped WebSocket Notification Signals:** `broadcast_emergency_event()` and `broadcast_referral_event()` emit IDs and lifecycle statuses strictly post-commit (setting `hospital_id_override=None` when journey location sharing is off/paused so raw coordinates never traverse WebSockets or cross-hospital feeds). Hospital staff retrieve incoming device coordinates via `GET /api/hospital/cases/{case_id}/journey`, which withholds coordinates (`STOPPED_OR_REVOKED`) whenever tracking is paused, cancelled, arrived, or revoked.

## Hospital Command Centre & Detailed Medical Case Synthesis
- **Authoritative Resource Command Centre & Multi-Journey Map:** `HospitalDashboard.tsx` organizes Sections `A`–`H` around `GET /api/hospital/command-centre/summary` and `HospitalLiveIncomingMap` (`GET /api/hospital/incoming-journeys`), rendering live incoming journeys scoped strictly to the receiving hospital without independent frontend capacity counters.
- **Bounded `HOSPITAL_DETAILED_CASE_SUMMARY` (A–K):** `ai/summarizer.py`, `ai/schemas.py`, and `pipeline_services.py` pair a bounded prompt budget (`ollama_num_ctx=4096`, `ollama_max_output_tokens=1536`, round-robin multi-report chunk selection) with structured Ollama JSON schema output, fallback JSON retry, age/negation safety validation, and Quick Brief / Detailed Case Analysis (`A`–`K`) UI tabs with traceable source citations and generation provenance.
- **Reception Token & Clinical Disposition Governance:** `encounter_service.py` auto-generates `reception_token` identifiers (`TKN-...`) and non-blocking `fee_status` records while separating administrative registration from clinician/coordinator `admission_disposition` (`ADMITTED`/`NOT_ADMITTED`/`TRANSFERRED`), releasing allocated beds automatically when a patient is not admitted.
- **Conditional & Parallel Six-Agent LangGraph Execution (`ai/graph.py`, `ai/agents.py`):** Uses a safe trace-merging reducer across all 6 agents (`EmergencyAgent`, `MedicalAgent`, `SummaryAgent`, `HospitalAgent`, `DoctorAgent`, `NotificationAgent`), fans out `MedicalAgent` and read-only `HospitalAgent` concurrently when a target hospital exists, runs bounded single-retry conditional retrieval (`_route_after_medical`) on raw document chunks when initial `investigations` or `functional_requirements` gaps are detected, and surfaces standardized per-agent statuses (`COMPLETED`, `FALLBACK`, `PARTIAL`, `FAILED`, `BLOCKED`, `QUEUED`, `RUNNING`, `NOT_REQUIRED`) via `<AgentExecutionTracePanel />` across Patient, Hospital, and Doctor dashboards.
- **Hospital-to-Doctor Clinical Handover (`doctor_assignment_service.py`):** Post-commit encounter assignments automatically enqueue idempotent `PATH_E_DOCTOR_REVIEW` synthesis while preserving strict per-case isolation (`EmergencyCaseAccessGrant`, `DoctorAssignment`, and active `SpecialistConsultationRequest` participant checks—disallowing blanket hospital-wide access).
