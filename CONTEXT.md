# LifeLine AI --- Current Product Context & Working Architecture

**Document purpose:** Canonical working context for future product,
architecture, repository-audit and implementation conversations.\
**Project identity:** LifeLine AI --- Family-Centred Healthcare
Intelligence & Emergency Coordination Platform\
**Core principle:** **"Move Information Before the Patient, Not
After."**\
**Last updated:** 7 December 2026

------------------------------------------------------------------------

## 1. Executive understanding

LifeLine AI is evolving from an emergency-only patient coordination
prototype into a family-centred healthcare intelligence and emergency
coordination platform.

The platform should support healthcare information and care coordination
during three connected periods:

1.  **Before an emergency:** Individual people maintain their own health
    information. Authorized family caregivers can help manage
    appointments, reminders, care tasks and notes. Hospitals maintain
    their institutional profiles, departments, staff, capabilities and
    operational resource status.
2.  **During an emergency:** A person or an authorized caregiver can
    initiate an SOS for the specific patient. The system brings together
    relevant patient information, family observations, clinical
    coordination, verified hospital readiness and explicit
    receiving-hospital acceptance. It supports pre-arrival coordination;
    it does not diagnose or prescribe.
3.  **After an emergency:** Authorized staff record the actual outcome.
    Clinicians approve discharge summaries and medication
    reconciliation. Follow-up plans and approved information become part
    of the patient's longitudinal health history.

The product is not merely a hospital-bed finder, a family reminder app
or an SOS button. Its differentiating purpose is to coordinate **patient
context + family/caregiver context + verified hospital readiness +
explicit acceptance + clinical handover + post-emergency continuity**.

The platform must never imply that an advertised vacant bed is
necessarily staffed, operational, suitable or reserved. Nor should it
imply that a hospital has accepted a patient until an authorized
hospital user explicitly accepts the referral.

------------------------------------------------------------------------

## 2. Current product identity

### Recommended identity

**LifeLine AI --- Family-Centred Healthcare Intelligence & Emergency
Coordination Platform**

**Tagline:** Move Information Before the Patient, Not After.

### Product pillars

1.  **Family Healthcare Management** --- individual identities and
    health profiles, household relationships, caregiver permissions,
    appointments, reminders, care tasks and attributed family notes.
2.  **Patient Intelligence** --- personal Health Vault, medical
    documents, OCR-extracted content, structured clinical facts,
    provenance and longitudinal health timeline.
3.  **Hospital Operations & Readiness** --- hospital registry,
    departments, capabilities, operational resources, attestation,
    freshness, staffing, reservations and physical arrival workflows.
4.  **Emergency Intelligence & Orchestration** --- SOS, incident
    reports, emergency coordination, referral broadcasting, explicit
    acceptance, resource reservation and handover.
5.  **Clinical Coordination** --- doctor and staff assignments, clinical
    observations, escalation, physician review and hospital
    acknowledgement.
6.  **Post-Emergency Continuity** --- actual outcomes, discharge
    documentation, physician-approved summaries, medication
    reconciliation and follow-up.

### The central product shift

Earlier concept:

> Patient triggers emergency → platform coordinates a hospital.

Current concept:

> A family and its individual members maintain their healthcare
> information and care responsibilities → an emergency is triggered for
> a particular person → the platform brings that person's authorized
> information, family, clinical team and receiving hospital into a
> coordinated workflow → approved information and follow-up continue
> afterward.

The family workspace is therefore an everyday entry point and
care-coordination layer. It does not replace the patient's identity or
turn a caregiver into the patient.

------------------------------------------------------------------------

## 3. Four connected dashboards

The product has four primary dashboard experiences:

-   Patient
-   Family / Caregiver
-   Hospital
-   Doctor

These are role- and context-specific views over a shared backend and
shared domain records. They are not four independent applications or
four separate copies of patient data.

### 3.1 Patient dashboard

Each person has an individual patient identity and personal health
record, whether or not they use the application directly.

Expected capabilities:

-   Personal profile and consent settings.
-   Health Vault and medical document history.
-   Structured clinical facts with source and verification status.
-   Medication information and reminders, where authorized and
    appropriately sourced.
-   Appointments and follow-up plans.
-   Emergency status and progress when the person is involved in an
    active case.
-   Receiving-hospital information after explicit acceptance.
-   Relevant resource/readiness information where the product exposes it
    safely.
-   Longitudinal emergency and discharge history.

**Important:** A family member may operate the app on behalf of a
patient, but the patient remains the subject of the record. A caregiver
action must retain the caregiver's identity and authority.

### 3.2 Family / caregiver dashboard

The family experience must not be one shared household dashboard in
which everyone becomes the same user. Every family member has their own
login and personalized view. A household can contain multiple distinct
patient profiles and caregiver relationships.

Illustrative household:

-   Grandmother --- individual patient profile.
-   Her son --- individual user/patient profile and authorized caregiver
    for grandmother.
-   Son's spouse --- individual user/patient profile and, if authorized,
    caregiver for grandmother.
-   Their child --- individual patient profile with age-appropriate
    guardian arrangements.

The example is illustrative; relationships and permissions must be
explicitly configured rather than inferred from family labels.

Expected capabilities:

-   Switch between the user's own profile and the profiles they are
    authorized to support.
-   See the identity of the selected patient clearly.
-   View only the information permitted by that patient's consent, legal
    authority and configured permissions.
-   Manage permitted appointments, reminders, medication schedules and
    care tasks.
-   Create attributed caregiver notes for a selected person.
-   Share selected care tasks with another authorized caregiver.
-   Receive notifications relevant to the selected person and the
    caregiver's permissions.
-   Trigger SOS on behalf of a selected person when the caregiver has
    emergency-initiation authority.
-   Track an active emergency to the extent permitted.
-   See privacy-safe post-emergency continuity updates.

**Notes are not clinical facts.** A son may write "Mother felt dizzy
after lunch" as a caregiver observation. The platform must preserve
author, timestamp and source. It must not silently convert that note
into a doctor-verified diagnosis or clinical fact.

**Medication safety:** Family members may manage reminders or record
adherence where authorized. They must not independently prescribe, alter
a clinician-approved regimen or promote a proposed medication change to
a verified medication fact. Medication instructions must retain their
source and verification state.

### 3.3 Hospital dashboard

The hospital dashboard is an institutional workspace, not one
undifferentiated "reception account." The hospital may have several
operational roles and users.

Recommended functional areas:

-   **Reception / registration:** patient arrival registration, identity
    matching and administrative intake.
-   **Hospital administrator:** institution profile, departments, staff
    accounts, role assignments and governance.
-   **Resource manager / authorized operational staff:** beds,
    equipment, staffing, operational status, attestation and resource
    history.
-   **Emergency coordinator:** incoming referrals, case coordination,
    response deadlines, clarification and acceptance workflow.
-   **Clinical staff:** clinical review and handover acknowledgement
    within their authorization.
-   **Doctor roster / availability:** doctor profiles, department
    association, shift or availability status, assignment and workload
    visibility.

The exact role model must be audited against the current implementation
before adding new roles. Do not assume reception staff can perform
clinical actions.

Expected hospital workflow:

1.  Hospital maintains its institution profile and departments.
2.  Authorized staff maintain resource inventory and current operational
    attestations.
3.  Reception registers an arriving patient and records administrative
    details.
4.  Emergency coordinator receives a referral or pre-arrival
    notification.
5.  Authorized staff review the request and current resource readiness.
6.  Hospital explicitly accepts, declines or requests clarification.
7.  If accepted, the system commits the relevant reservation.
8.  On physical arrival, authorized staff confirm arrival and consume
    the reservation according to the resource lifecycle.
9.  Clinical staff review the approved handover and acknowledge receipt.
10. Treating clinicians record the actual outcome and approve
    post-emergency documents.

**Important distinctions:** - Hospital capability is not current
availability. - Current availability is not patient-specific
acceptance. - A reservation is not necessarily the physical assignment
of a numbered bed. - A doctor being listed in the hospital registry does
not prove that doctor is currently on duty or available. - Reception
manages administrative and operational workflows; clinical decisions
remain with authorized clinical professionals.

### 3.4 Doctor dashboard

The doctor dashboard is a clinical workspace for authorized doctors.

Expected capabilities:

-   Assigned emergency cases and relevant priority/status.
-   Patient history and source-linked clinical facts, subject to
    authorization.
-   Separate presentation of patient/family reports, OCR-extracted
    material and clinician-verified observations.
-   Chronological incident feed.
-   Clinical observation entry with author and timestamp.
-   Evidence-grounded handover draft review.
-   Physician-only approval or rejection of clinical handovers.
-   Referral coordination and clarification where authorized.
-   Case assignment/escalation visibility.
-   Post-emergency outcome review.
-   Discharge-summary approval/rejection.
-   Medication reconciliation verification.
-   Follow-up plan creation/review.

The platform can help a junior doctor or coordinator route a case for
senior review, but the exact assignment and escalation authority must be
explicit. The system must not assume that reception can make clinical
decisions or that an AI agent can select the treating doctor.

------------------------------------------------------------------------

## 4. Household, identity and caregiver permission model

This is a major required evolution from the earlier patient/family
model.

### Core entities to consider

These are conceptual targets, not a claim that all currently exist in
the repository:

-   `User`: login identity and authentication.
-   `Patient`: individual person whose health information is maintained.
-   `Household` or `CareCircle`: a grouping of related people, if
    justified by the domain.
-   `HouseholdMembership`: membership and relationship metadata.
-   `CaregiverRelationship` / `PatientAccessGrant`: which user may act
    for which patient.
-   `CaregiverPermission`: patient-scoped permission set and status.
-   `CareNote`: attributed note attached to a patient or care task.
-   `CareTask`: shared task with owner, assignee, status and due date.
-   `ReminderSchedule`: reminder rule and recipient preferences.
-   `Appointment`: appointment and scheduling lifecycle.

Do not create duplicate entities if equivalent structures already exist.
Inspect the current SQLAlchemy models and migrations first.

### Permission principles

Permissions are scoped to a particular patient, not automatically
granted to every household member.

Potential permission scopes include:

-   View basic profile.
-   View selected medical records.
-   View medication information.
-   Manage appointments.
-   Manage reminder delivery.
-   Manage care tasks.
-   Create caregiver notes.
-   Initiate emergency on behalf of patient.
-   Receive emergency notifications.
-   View emergency progress.
-   Share selected records.

Permission design must include grantor, grantee, patient, scope, status,
created/updated timestamps, expiry/revocation where appropriate, and
audit history. Support guardian/representative arrangements where
legally applicable.

### Emergency access

If a patient cannot actively operate the application, an emergency
access path may be required. It must be explicitly designed, auditable
and limited to the information needed for the emergency under applicable
law and institutional policy.

Record: - Who accessed the data. - Which patient was involved. - Why
access was invoked. - Which data categories were accessed. - When access
began and ended. - Whether the access was authorized, delegated or
emergency-override access.

Do not use emergency access as a blanket mechanism for unrestricted
family visibility.

------------------------------------------------------------------------

## 5. End-to-end working prototype flow

### 5.1 Before an emergency: household and personal care

1.  Each person has an individual account/patient identity or a properly
    authorized representative-managed profile.
2.  Household members establish relationships through explicit
    invitations or authorized enrollment.
3.  A patient or lawful representative grants scoped caregiver
    permissions.
4.  The caregiver selects a person they are authorized to support.
5.  They can view that person's permitted health information and manage
    permitted tasks.
6.  A caregiver can create a note, schedule an appointment or configure
    a reminder.
7.  Each entry stores its source, author, timestamp and verification
    state.
8.  Patient, family and doctor views update according to their access
    rights.

### 5.2 SOS initiated by a family member

Illustrative scenario: the son triggers SOS for his grandmother.

1.  Son signs in using his own identity.
2.  He selects grandmother's profile from the authorized people list.
3.  The application confirms that he has `INITIATE_EMERGENCY` permission
    for her.
4.  He initiates SOS and provides available location and incident
    information.
5.  Backend validates authorization and idempotency, then creates an
    `EmergencyCase` linked to grandmother's `Patient` identity.
6.  The case records the initiating user as the son and origin as a
    family/delegate trigger.
7.  The platform retrieves only the relevant, authorized patient
    context.
8.  Family dashboard shows an active emergency for grandmother; it does
    not convert the son's identity or account into grandmother's.
9.  Patient dashboard for grandmother displays the patient-facing
    emergency view if she can access it.
10. Doctor/coordinator workspace receives the case through authorized
    assignment/queue rules.
11. Hospital notification occurs through the referral/pre-arrival
    workflow, not merely because an SOS was pressed.

### 5.3 Hospital discovery and pre-arrival readiness

1.  The platform identifies candidate hospitals using configured
    location, verified capabilities, department match and current
    resource attestations.
2.  Resource data is checked for operational state and freshness.
3.  Stale or unknown information is shown as stale/unknown, not as live
    availability.
4.  If patient-facing discovery is provided, it must not encourage
    critically ill people to self-route. Emergency dispatchers or
    clinicians should coordinate destination.
5.  A doctor/coordinator or other explicitly authorized role initiates a
    referral.
6.  The referral contains the minimum necessary information for the
    receiving hospital to assess the request.
7.  The receiving hospital reviews the request and may request
    clarification, decline or explicitly accept.
8.  Acceptance is coupled to a valid reservation and protected against
    concurrent acceptance.
9.  Only after acceptance should the patient/family be shown the
    receiving facility as confirmed.
10. ETA/tracking must be based on actual location and transport data. Do
    not invent live ambulance tracking if only a simulated ETA exists.

### 5.4 Hospital operations and arrival

1.  Hospital receives the accepted case in its authorized queue.
2.  Reception/registration sees the appropriate administrative
    information.
3.  Resource staff can see the reservation and resource state.
4.  On physical arrival, authorized staff record arrival.
5.  Reservation transitions to consumed/occupied without double-counting
    capacity.
6.  Hospital clinical staff inspect the approved handover.
7.  Authorized doctor/hospital staff acknowledge receipt.
8.  Clinical examination and treatment remain outside AI decision
    authority.

### 5.5 Doctor assignment and escalation

1.  Hospital staff maintain doctor roster, department, shift and
    availability information.
2.  An authorized clinical coordinator assigns the case according to
    hospital policy.
3.  Junior doctor records observations after assessment.
4.  If senior review is required, the junior doctor submits an
    escalation/request.
5.  The authorized coordinator or clinical workflow assigns the senior
    doctor.
6.  The senior doctor receives a notification and source-linked case
    context.
7.  The senior doctor examines the patient and makes clinical decisions.
8.  The system records assignment and review events with actor and
    timestamps.

Do not build a workflow where reception independently makes clinical
assignments unless the hospital's approved role policy explicitly
permits the administrative action.

### 5.6 After emergency

1.  Authorized hospital staff record disposition: discharged, admitted,
    transferred or other.
2.  Disposition is separate from handover completion.
3.  Official discharge documents may be uploaded and OCR-extracted.
4.  AI may create a source-grounded draft summary, clearly marking
    missing or uncertain information.
5.  An authorized doctor reviews and approves/rejects the discharge
    summary.
6.  Medication reconciliation entries are proposed from source documents
    and clinician instructions.
7.  Only a doctor can verify medication changes and promote them to
    verified patient facts.
8.  Follow-up plans are created and updated.
9.  Patient and authorized caregivers see appropriate continuity
    information.
10. Longitudinal history is updated with provenance and audit records.

------------------------------------------------------------------------

## 6. Six-agent AI workflow --- intended responsibilities

The existing project has been described as containing six agent classes:
Emergency, Medical, Summary, Doctor, Hospital and Notification. Their
exact current code, graph edges, prompts, tools and invocation points
must be inspected before claiming the following is fully implemented.

The agents should be bounded assistants inside a deterministic workflow.
They must not become independent authorities that directly make
clinical, reservation or authorization decisions.

### 6.1 Emergency Agent

**Purpose:** Organize emergency intake and incident information.

Potential responsibilities: - Structure caller/witness text into a
consistent incident report. - Identify missing intake fields. -
Summarize reported symptoms and incident circumstances with
attribution. - Prepare a structured intake package for authorized
review.

Must not: - Diagnose. - Determine treatment. - Autonomously triage
beyond explicitly validated, approved protocol. - Select or accept a
hospital. - Bypass SOS authorization or emergency workflow controls.

### 6.2 Medical Agent

**Purpose:** Retrieve and organize relevant historical medical
information.

Potential responsibilities: - Retrieve relevant records and clinical
facts. - Summarize allergies, medication history, conditions and prior
events. - Preserve provenance and verification state. - Highlight
missing, conflicting or stale information.

Must not: - Diagnose from records. - Prescribe or recommend medication
changes. - Treat OCR-extracted content as verified clinical truth.

### 6.3 Summary Agent

**Purpose:** Produce evidence-grounded handover and continuity drafts.

Potential responsibilities: - Combine authorized patient history with
separately attributed current incident reports. - Generate a structured
handover draft with citations/source references. - Identify unknowns and
missing data. - Produce discharge-summary drafts from official documents
and approved clinical notes.

Must not: - Invent facts to fill gaps. - Remove uncertainty or
provenance. - Approve its own output.

### 6.4 Doctor Agent

**Purpose:** Support clinical workflow coordination, not replace the
doctor.

Potential responsibilities: - Prepare a review packet for an assigned
doctor. - Surface pending approvals and escalation requests. - Organize
clinician observations and handover status. - Draft non-authoritative
summaries of the case workflow.

Must not: - Make clinical decisions. - Assign clinical authority to
itself. - Approve handovers, discharge summaries or medication
reconciliation.

### 6.5 Hospital Agent

**Purpose:** Support hospital capability/readiness and referral
workflow.

Potential responsibilities: - Retrieve verified hospital capabilities
and fresh resource projections. - Prepare a resource/readiness summary
for authorized coordinators. - Identify stale or missing attestations. -
Organize referral request details and responses.

Must not: - Claim stale/unknown resources are available. - Accept a
referral on behalf of hospital staff. - Reserve resources without the
deterministic authorization and transaction service. - Confuse
institutional capability with real-time readiness.

### 6.6 Notification Agent

**Purpose:** Prepare and route event notifications.

Potential responsibilities: - Determine notification templates and
recipients from backend-authorized event subscriptions. - Send status
updates to permitted patient, caregiver, doctor and hospital users. -
Avoid exposing sensitive content in push notifications.

Must not: - Determine access rights itself. - Broadcast the full patient
record. - Notify all household members by default.

### 6.7 Recommended orchestration pattern

Use a controlled graph or workflow:

1.  Backend authenticates the actor and validates patient-scoped
    permissions.
2.  Deterministic service creates/updates the relevant case or task.
3.  Authorized data is assembled with provenance.
4.  Relevant agents perform bounded extraction, retrieval or drafting
    tasks.
5.  Agent outputs are schema-validated and checked for source references
    and prohibited clinical claims.
6.  Human review is required at clinical approval gates.
7.  Deterministic backend services commit state transitions,
    reservations and audit events.
8.  Notification delivery is based on committed events and backend
    permission checks.

The AI agents should not independently write arbitrary database state.
Use service interfaces, explicit tools, validated schemas and audit
logging.

------------------------------------------------------------------------

## 7. Resource availability and referral safety

A core rule from the existing implementation is:

`usable_capacity = max(0, staffed_capacity - occupied_count - maintenance_count - active_reserved_holds)`

This formula is valid only if the categories are defined consistently
and do not overlap. The implementation must document how each category
is counted.

### Capacity concepts must remain distinct

-   Physical/installed capacity.
-   Staffed capacity.
-   Occupied quantity.
-   Maintenance/unusable quantity.
-   Active reservation holds.
-   Usable capacity.
-   Operational status.
-   Attestation source and timestamp.
-   Freshness window.
-   Physical bed/asset assignment.

If a resource is `MAINTENANCE`, `NON_OPERATIONAL`, `UNSTAFFED`, `CLOSED`
or `SUSPENDED`, the reported usable quantity should be zero according to
the implemented policy.

Freshness states: - `FRESH` - `STALE` - `UNKNOWN` - `SUSPENDED`

Never display stale or unknown information as live confirmed
availability.

### Referral lifecycle

A referral can move through states such as:

`SENT → REVIEWING ↔ CLARIFICATION_REQUIRED`

Then to one terminal outcome:

-   `ACCEPTED`
-   `DECLINED`
-   `EXPIRED`
-   `CANCELLED`

Acceptance must be explicit and performed by an authorized
receiving-hospital user. It must validate current resource readiness and
atomically couple acceptance to a reservation. The database invariant
reported in the earlier implementation allows at most one accepted
referral per emergency case. Preserve and test it.

A family member choosing a hospital is not the same as a hospital
accepting a referral.

------------------------------------------------------------------------

## 8. Data integrity, provenance and clinical governance

The system must preserve the difference between:

-   Patient-entered information.
-   Family/caregiver observations.
-   Witness/paramedic reports.
-   OCR-extracted text.
-   Imported medical documents.
-   Doctor-entered observations.
-   Doctor-verified clinical facts.
-   Hospital-attested resource information.
-   Independently reviewed/verified institutional information.

Each relevant item should retain source, author/actor, timestamp,
verification state and linkage to its source record.

### Non-negotiable clinical safeguards

-   AI never diagnoses.
-   AI never prescribes.
-   AI never independently changes a medication regimen.
-   AI-generated handovers and discharge summaries are drafts until
    approved by an authorized doctor.
-   Medication reconciliation changes require doctor verification.
-   Admin is not clinical authority.
-   Family/caregiver notes are not automatically clinical facts.
-   OCR output is not automatically verified.
-   Clinical handover completion is not the same as discharge.
-   Emergency outcome is recorded explicitly.
-   Missing data must remain visible as missing.
-   AI must not fabricate citations or source facts.

The Prompt 11 report states that clinical approval gates were restricted
to doctor role and that security tests were added. Preserve this rule
unless a deliberate, clinically governed role model is designed and
tested.

------------------------------------------------------------------------

## 9. Existing implementation: reported baseline after 11 prompts

The following is the implementation history reported by the user across
the 11 development phases. These are **reported delivery claims**, not
an independent audit of the live repository in this document. Before
modifying code, inspect the actual repository and verify current branch,
commit, files, migrations, tests and runtime behavior.

### Reported stack and structure

-   Frontend: React 18, TypeScript, Vite, Tailwind CSS, React Router.
-   Backend: FastAPI, Python, SQLAlchemy 2.x, Pydantic, JWT
    authentication and role-based access control.
-   Database: SQLite for development; PostgreSQL intended for
    production.
-   Migrations: Alembic, reported through revision `006_post_emergency`.
-   AI: LangGraph StateGraph with sequential fallback; six agent
    classes.
-   Document processing: PDF/text extraction and OCR (Tesseract where
    configured).
-   Retrieval: chunking, embeddings and FAISS/NumPy fallback as
    described in earlier project reports.
-   Real-time: Starlette WebSocket hub with in-process event delivery.
-   Travel: reported Haversine/simulated ETA support.
-   Synthetic Pune seed/demo data existed in the earlier baseline and
    now must be audited and removed from normal operational use.

### Reported development sequence

  -----------------------------------------------------------------------
  Prompt                  Scope                   Reported delivery
  ----------------------- ----------------------- -----------------------
  01                      Read-only audit and     Existing architecture,
                          product alignment       gaps and roadmap
                                                  documented

  02                      Stabilization, Alembic  Migration
                          and security foundation infrastructure,
                                                  JWT/configuration and
                                                  DB lifecycle hardening

  03                      Domain model evolution  Departments,
                                                  capabilities,
                                                  provenance, referral
                                                  and reservation
                                                  entities

  04                      Patient intelligence    Health Vault, clinical
                                                  facts, medical reports
                                                  and timeline

  05                      Hospital registry       Hospital profiles,
                                                  departments,
                                                  capabilities and
                                                  verification lifecycle

  06                      Live resource readiness Attestation, freshness,
                                                  capacity calculation,
                                                  reservation lifecycle
                                                  and resource history

  07                      Referral engine         Multi-hospital
                                                  broadcast,
                                                  clarification, explicit
                                                  acceptance and
                                                  reservation coupling

  08                      Emergency orchestration SOS, incident intake,
                                                  handover, arrival and
                                                  related workflow
                                                  (reported in Prompt 09
                                                  baseline)

  09                      Frontend integration    Patient, family,
                                                  hospital and doctor
                                                  workspaces, WebSocket
                                                  synchronization and
                                                  workflow UI

  10                      Post-emergency          Outcomes, discharge
                          continuity              summaries, medication
                                                  reconciliation and
                                                  follow-up

  11                      Final validation        Physician-only clinical
                                                  gates, E2E/security
                                                  tests and
                                                  native-runtime runbook
  -----------------------------------------------------------------------

### Reported Git delivery points

  Milestone                                    Reported commit
  -------------------------------------------- -----------------
  Prompt 06                                    `b49eda6`
  Prompt 07                                    `9960059`
  Prompt 08 baseline referenced by Prompt 09   `70880ac`
  Prompt 09                                    `bb34957`
  Prompt 10                                    `6cfccc9`
  Prompt 11                                    `006ae80`

The reports state that development occurred directly on `main`, was
pushed to `origin/main`, and retained no Docker files/configuration.
These values may have changed since the reports. Always verify current
`git status`, `git branch --show-current`, `git log`, and remote
tracking before acting.

### Reported Prompt 11 verification

-   69/69 backend tests passed.
-   Frontend `tsc -b && vite build` completed successfully.
-   Alembic upgrade/downgrade chain through migration 006 was reported
    as tested.
-   Clinical approval permissions were hardened to doctor-only.
-   Security tests covered IDOR, hospital isolation, file upload
    restrictions and prompt-injection resilience.
-   `npm audit` reported six development-dependency vulnerabilities
    (four moderate, two high); the report asserted production bundle
    exposure was not equivalent to dev-server exposure. This should be
    independently reviewed rather than treated as resolved.
-   Backend run reported 641 warnings, including framework deprecations.
-   Controlled synthetic-data demo was reported ready; live hospital
    integration was conditional on institutional integrations,
    production infrastructure and applicable approvals.

**Important qualification:** A passing test suite and successful
frontend build do not establish production clinical readiness,
regulatory compliance, hospital integration, real-time resource accuracy
or suitability for real patient care. No live clinical deployment should
be inferred from the reports.

------------------------------------------------------------------------

## 10. Major new requirement: eliminate synthetic operational data

The user's latest explicit direction is to eliminate the complete
synthetic data from the actual product experience first.

This needs careful classification. Do not blindly delete all fixtures,
tests or example data.

### Required data classification

1.  **Operational seed/demo data:** Synthetic patients, hospitals,
    doctors, reports, emergencies, resource counts and scenarios
    automatically inserted into normal runtime. These should be removed
    from the normal application and production startup path.
2.  **Test fixtures/factories:** Synthetic data required to test
    functionality. These should remain isolated in test-only fixtures
    and must never be loaded into real runtime databases.
3.  **Explicit demo mode:** If retained at all, it must be opt-in,
    clearly labelled and isolated from real operational data.
4.  **Documentation examples:** Clearly labelled sample values may
    remain in docs if they cannot be mistaken for real records.
5.  **Migration/bootstrap data:** Only genuinely required system
    metadata or roles should be seeded. Do not seed fake patients,
    hospitals, doctors, resource availability or emergency cases.

### Required behavior after cleanup

-   Fresh normal runtime starts with no fake patient, hospital, doctor,
    emergency or resource records.
-   No automatic synthetic seed runs on application startup.
-   Empty states are honest and usable.
-   Unknown resource availability is `UNKNOWN`, not fabricated.
-   Test suite remains deterministic using test-only factories/fixtures.
-   Demo/test data cannot leak into production database configuration.
-   Existing real user-entered records are not deleted.
-   Existing database contents are inspected and backed up before any
    destructive data operation.
-   No production database rows are deleted merely because they look
    synthetic; identify source, environment and ownership first.
-   Provide a safe, explicit migration/data-cleanup plan and require
    backup/confirmation before destructive deletion.

The first implementation activity should be a read-only inventory and
classification. Only then should a separately approved cleanup be
performed.

------------------------------------------------------------------------

## 11. Proposed next architecture work

The original 11-prompt roadmap is reported complete. The next work is a
**new product evolution roadmap**, not an automatic continuation of the
old prompts.

Recommended sequence:

### Phase A --- Repository audit and synthetic-data isolation/removal

-   Verify actual repository and current `main` state.
-   Audit all seed scripts, startup hooks, fixture factories, demo
    accounts, default resources, mock API responses and frontend
    hardcoded arrays.
-   Classify each synthetic-data source.
-   Separate test fixtures from operational runtime.
-   Remove automatic synthetic runtime seeding safely.
-   Build honest empty states and unknown-data behavior.
-   Do not yet implement the full family/hospital redesign.

### Phase B --- Household identity and caregiver authorization

-   Audit current `User`, `Patient`, family model, auth and RBAC.
-   Design individual identity plus patient-scoped caregiver grants.
-   Add invitation/acceptance/revocation and permission audit if needed.
-   Ensure one user can support multiple patients without impersonation.
-   Ensure each household member can also have their own patient
    profile.
-   Add privacy and IDOR tests.

### Phase C --- Personalized family care workspace

-   Person selector limited to authorized patient profiles.
-   Caregiver notes with author/source attribution.
-   Care tasks and sharing.
-   Appointment management.
-   Reminder schedules and notification preferences.
-   Medication reminder display based on verified/source-grounded
    instructions.
-   Do not allow caregivers or AI to prescribe or change medication
    regimens.

### Phase D --- Hospital command centre and staff operations

-   Audit existing hospital registry/resource implementation.
-   Separate reception, hospital admin, resource manager, emergency
    coordinator and clinical roles.
-   Doctor registry, department association, shift/availability and
    assignment workflow.
-   Patient registration and arrival.
-   Resource readiness and reservation visibility.
-   Keep administrative and clinical permissions separate.

### Phase E --- Doctor assignment and escalation

-   Authorized assignment of junior/senior doctors.
-   Case queue and escalation request.
-   Notifications with minimum necessary data.
-   Audit trail for assignment, reassignment and review.
-   Clinical decisions remain with doctors.

### Phase F --- Family-first emergency workflow

-   Family selects a patient they are authorized to support.
-   SOS is recorded against the patient's identity and the caregiver as
    initiating actor.
-   Patient-specific information is retrieved according to permission
    and emergency policy.
-   Incident observations remain attributed.
-   Coordinator/doctor handles readiness and referral.
-   Hospital acceptance remains explicit.
-   Patient, family, doctor and hospital views synchronize according to
    authorization.

### Phase G --- Six-agent workflow integration

-   Inspect the actual six agent implementations and graph.
-   Define each agent's exact input/output schema and allowed tools.
-   Connect agents to the new household, hospital and emergency
    workflow.
-   Keep database mutations, reservations, permissions and state
    transitions in deterministic backend services.
-   Require human review for clinical decisions and approvals.

### Phase H --- Full regression and controlled pilot assessment

-   Test four dashboards and cross-dashboard event propagation.
-   Test household access boundaries and revocation.
-   Test family-assisted SOS.
-   Test stale/unknown resources and referral acceptance.
-   Test doctor assignment and escalation.
-   Test clinical approval gates.
-   Test post-emergency continuity.
-   Assess observability, backups, privacy, security and institutional
    readiness.
-   Do not call the product clinically deployable without real
    institutional validation and applicable approvals.

------------------------------------------------------------------------

## 12. Event-driven synchronization model

All four dashboards should synchronize through backend-owned domain
events, not direct browser-to-browser data sharing.

Examples:

  -----------------------------------------------------------------------
  Event                               Authorized recipients
  ----------------------------------- -----------------------------------
  Caregiver access granted/revoked    Patient and affected caregiver

  Care note added                     Patient and selected caregivers, as
                                      permitted

  Appointment updated                 Patient and selected caregivers

  Reminder due                        Configured recipients

  SOS initiated                       Authorized caregivers and emergency
                                      coordination roles

  Incident report added               Authorized emergency participants

  Handover approved                   Assigned coordinator and relevant
                                      receiving facility

  Referral dispatched                 Target hospital

  Referral accepted                   Patient, permitted caregivers,
                                      coordinator and receiving hospital

  Arrival recorded                    Authorized emergency participants

  Handover acknowledged               Authorized emergency participants

  Discharge summary approved          Patient and permitted caregivers

  Follow-up created/updated           Patient and selected caregivers
  -----------------------------------------------------------------------

Event payloads should generally carry event type, entity reference, case
reference and minimal non-sensitive metadata. The recipient must fetch
the latest authorized resource from the backend. Never broadcast a full
medical record to every connected dashboard.

The reported current WebSocket implementation uses an in-process
Starlette event hub. This may not synchronize reliably across multiple
backend workers/instances. Before production scaling, assess a shared
broker/event mechanism or another durable cross-instance design. Do not
claim multi-instance real-time reliability based only on single-process
tests.

------------------------------------------------------------------------

## 13. Architecture overview

``` text
                        LIFE LINE AI
       Family-Centred Healthcare & Emergency Coordination
                               |
              +----------------+----------------+
              |                |                |
         PATIENT           FAMILY           HOSPITAL
        DASHBOARD         DASHBOARD        DASHBOARD
              |                |                |
              +----------------+----------------+
                               |
                        DOCTOR DASHBOARD
                               |
                    Authentication & RBAC
                               |
                Patient-scoped authorization layer
                               |
                    FastAPI application/API
                               |
       +-----------------------+-----------------------+
       |                       |                       |
 Household & Care       Patient Intelligence     Hospital Operations
       |                       |                       |
 Membership             Health Vault             Registry
 Caregiver grants        Clinical facts          Departments
 Care notes              Documents/OCR            Capabilities
 Care tasks              Provenance               Resources
 Appointments            Timeline                 Attestations
 Reminders                                         Reservations
       |                       |                       |
       +-----------------------+-----------------------+
                               |
                    Emergency Orchestration
                               |
       SOS → Intake → Incident Reports → Handover Draft
                               |
                     Doctor Review/Approval
                               |
                    Referral Coordination
                               |
              Hospital Review / Clarification
                               |
                Explicit Acceptance + Reservation
                               |
                  Transport / Arrival Recording
                               |
                    Handover Acknowledgement
                               |
                  Outcome & Post-Emergency Care
                               |
       Discharge Summary → Medication Reconciliation
                 → Follow-up → Health Timeline
                               |
                 Authorized Domain Event Bus
                               |
            Patient / Family / Doctor / Hospital Views

     AI agents assist with bounded information tasks.
     Deterministic services enforce permissions, state,
     reservations, audit records and clinical approval gates.
```

------------------------------------------------------------------------

## 14. Technical and operational constraints

Preserve these unless a deliberate, justified architecture decision is
made:

-   Continue using the existing React/TypeScript/Vite frontend and
    FastAPI/SQLAlchemy backend unless repository audit reveals a
    compelling reason to change.
-   Use Alembic migrations for schema changes; do not edit
    already-applied historical migrations.
-   Avoid unnecessary new infrastructure and dependencies.
-   **No Docker:** do not add Dockerfiles, docker-compose files,
    container setup or Docker references.
-   The user's established Git workflow is **`main` only**: no feature
    branches and no branch switching. Before any implementation, verify
    that the active branch is `main` and that the working tree is safe.
    Commit and push directly to `origin/main` only when explicitly
    authorized by the active task. Never force-push, reset, clean or
    rewrite history.
-   Do not assume the reported latest commit remains the actual
    repository head.
-   Do not claim tests/builds ran unless actually executed.
-   Do not claim real hospital availability, live ambulance tracking,
    EHR integration or production compliance unless implemented and
    independently verified.
-   Keep test data isolated from operational databases.
-   Preserve clinical provenance and audit history.
-   Keep admin, reception, resource and clinical permissions separate.
-   Human doctors retain clinical decision authority.

------------------------------------------------------------------------

## 15. Required repository workflow for future coding tasks

Every implementation prompt should instruct the coding agent to:

1.  Inspect the repository and current Git state before editing.
2.  Confirm branch is `main`; stop if not.
3.  Confirm the working tree and remote synchronization; preserve
    uncommitted user work.
4.  Read `PROJECT.md`, current models, routers, services, frontend
    pages, migrations, tests and configuration relevant to the task.
5.  Verify prior implementation claims against actual code.
6.  Identify existing abstractions before adding new models or
    endpoints.
7.  Audit errors and regressions across the affected code.
8.  Make the smallest coherent change within the approved scope.
9.  Add Alembic migration(s) if schema changes are necessary.
10. Add backend tests for permissions, state transitions, concurrency
    and negative cases.
11. Add frontend type-check/build and relevant UI validation.
12. Run the full backend test suite and frontend production build.
13. Check for accidental synthetic runtime data and Docker artifacts.
14. Update `PROJECT.md` with verified implementation details.
15. Report exact changed files, migrations, tests, build output,
    warnings, commit hash and push status.
16. Stop at the defined phase boundary; do not automatically start the
    next phase.

Never hide failures, skip failing tests or report unexecuted
verification as successful.

------------------------------------------------------------------------

## 16. Open questions to resolve through repository audit and product decisions

These are not assumed to be settled:

1.  Does the current schema already support multiple patient profiles
    per user, or is a separate household/caregiver relationship
    required?
2.  Can one patient have multiple caregivers with different permissions?
3.  How will a patient grant, revoke or delegate access if they cannot
    use the app?
4.  What guardian/representative rules apply to children or adults
    lacking capacity?
5.  Should household membership be called `Household`, `CareCircle` or
    another domain term?
6.  Which roles currently exist in the hospital dashboard, and what can
    each role actually do?
7.  Is doctor availability stored as a roster, shift schedule,
    assignment state or only a profile?
8.  Does physical bed assignment exist, or does the current system only
    reserve resource quantities?
9.  Which resource types are supported beyond beds, and how is each
    counted?
10. Which of the six agents are actually invoked in the live workflow,
    and which are only classes or fallback code?
11. Are travel/ETA values simulated or connected to a real provider?
12. Which notification channels are implemented, and which are
    placeholders?
13. Which synthetic records are in the runtime database versus seed
    scripts, test fixtures and frontend mock data?
14. Is the production database configured and backed up, or is the
    current verified setup local SQLite?
15. What institutional privacy, consent, retention and regulatory
    requirements apply to the intended pilot?

Do not invent answers. Resolve them through source inspection, tests and
explicit product decisions.

------------------------------------------------------------------------

## 17. Definition of the intended prototype

A coherent controlled prototype should demonstrate this journey without
fabricated operational data:

1.  Four distinct dashboard experiences backed by one shared platform.
2.  Each family member has an individual identity.
3.  A caregiver can access another person's profile only after explicit
    authorization.
4.  Care notes, appointments, reminders and tasks are person-specific
    and attributed.
5.  A family caregiver initiates SOS for a selected authorized patient.
6.  The emergency case belongs to the patient, while recording the
    caregiver as initiator.
7.  The platform compiles relevant source-grounded patient context and
    current incident observations.
8.  An authorized doctor reviews and approves the clinical handover.
9.  A coordinator dispatches a referral to a hospital with verified,
    fresh readiness information.
10. The receiving hospital explicitly accepts and reserves capacity.
11. Hospital staff record arrival and acknowledge the handover.
12. Doctors record the actual clinical outcome and approve
    discharge/medication records.
13. Follow-up and approved continuity information return to the patient
    and permitted caregivers.
14. Every dashboard receives only the events and data its user is
    authorized to see.

If no real hospital/resource data is connected, the prototype must
clearly show that availability is unknown or not connected. It must not
fabricate real-world readiness to make the demo look complete.

------------------------------------------------------------------------

## 18. Current immediate next step

**Start with Phase A: a read-only repository audit focused on synthetic
data and operational data boundaries.**

The audit should: - Verify actual `main` commit and clean state. -
Inventory every synthetic/demo seed, startup hook, fixture, mock API
response and hardcoded frontend dataset. - Identify whether each dataset
is used by tests, local demo mode or normal runtime. - Inspect database
contents and environment selection without deleting data. - Report which
records/files are safe to remove, which must remain test-only and which
require explicit user approval. - Propose the minimal safe changes. - Do
not alter family models, dashboards, hospital workflow or AI
architecture during this first audit. - Do not delete database rows or
perform destructive cleanup during a read-only audit. - Do not add
Docker or create a feature branch.

Only after the audit report is reviewed should the synthetic-data
cleanup implementation begin.

------------------------------------------------------------------------

## 19. Source-of-truth and confidence note

This document combines: - Product requirements and design decisions
explicitly described by the user. - Implementation details reported in
the user's Prompt 01--11 completion reports and earlier project
context. - Architectural recommendations and safety constraints derived
from those requirements.

The 11-phase implementation details, commit hashes, test counts and
build results are historical reported claims. They have not been re-run
or independently verified while creating this document. The live
repository is the source of truth for current implementation status.

When future work finds a discrepancy between this document and the
code: 1. Preserve user-stated product intent unless the user changes it.
2. Treat actual code, migrations and executed tests as the source of
truth for implementation status. 3. Report the discrepancy clearly. 4.
Do not silently claim that a planned feature already exists. 5. Update
this document after verified product or architecture decisions.
