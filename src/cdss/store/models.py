"""Pydantic models and controlled vocabularies (spec §3, §7). Vocabularies are kept
separate and are never merged. `in_medkit` appears in none of them."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


class StrEnum(str, Enum):
    def __str__(self) -> str:  # pragma: no cover
        return str(self.value)


class ObservationStatus(StrEnum):
    unknown = "unknown"
    not_yet_assessed = "not_yet_assessed"
    reported_present = "reported_present"
    reported_absent = "reported_absent"
    unable_to_obtain = "unable_to_obtain"
    not_documented_in_source = "not_documented_in_source"


class ResultDocumentationStatus(StrEnum):
    no_result = "no_result"
    result_recorded = "result_recorded"
    inconclusive = "inconclusive"
    pending = "pending"


class ResourceAvailability(StrEnum):
    unknown = "unknown"
    documented_available = "documented_available"
    documented_unavailable = "documented_unavailable"
    configured_available = "configured_available"
    configured_unavailable = "configured_unavailable"


class ActionLifecycle(StrEnum):
    proposed = "proposed"
    selected = "selected"
    attempted = "attempted"
    completed = "completed"
    failed = "failed"
    inconclusive = "inconclusive"
    declined = "declined"
    unavailable = "unavailable"
    superseded = "superseded"


class UncertaintyState(StrEnum):
    additional_information_required = "additional_information_required"   # genuine unknown facts or open gaps
    unresolved_observations = "unresolved_observations"                   # recorded text that did not ground to a KG node (data quality)
    insufficient_evidence_to_narrow = "insufficient_evidence_to_narrow"
    conflicting_evidence = "conflicting_evidence"
    diagnostic_test_unavailable = "diagnostic_test_unavailable"
    alternative_assessment_recommended = "alternative_assessment_recommended"
    no_documented_supported_treatment = "no_documented_supported_treatment"
    no_further_case_information_available = "no_further_case_information_available"
    expert_review_required = "expert_review_required"
    urgent_escalation_required = "urgent_escalation_required"
    sufficient_to_act = "sufficient_to_act"


class WorkflowStage(StrEnum):
    intake = "intake"
    assessment = "assessment"
    differential = "differential"
    investigation = "investigation"      # diagnostic investigation: tests ordered to discriminate among differential candidates
    treatment = "treatment"
    monitoring = "monitoring"
    follow_up = "follow_up"
    closure = "closure"
    escalation = "escalation"


LEGAL_TRANSITIONS: dict[WorkflowStage, set[WorkflowStage]] = {
    WorkflowStage.intake: {WorkflowStage.assessment, WorkflowStage.escalation},
    WorkflowStage.assessment: {WorkflowStage.differential, WorkflowStage.escalation},
    WorkflowStage.differential: {WorkflowStage.assessment, WorkflowStage.investigation, WorkflowStage.treatment, WorkflowStage.escalation},
    WorkflowStage.investigation: {WorkflowStage.differential, WorkflowStage.treatment, WorkflowStage.escalation},
    WorkflowStage.treatment: {WorkflowStage.monitoring, WorkflowStage.escalation},
    WorkflowStage.monitoring: {WorkflowStage.assessment, WorkflowStage.follow_up, WorkflowStage.escalation},
    WorkflowStage.follow_up: {WorkflowStage.closure, WorkflowStage.monitoring, WorkflowStage.escalation},
    WorkflowStage.escalation: {WorkflowStage.assessment, WorkflowStage.differential, WorkflowStage.investigation, WorkflowStage.treatment,
                               WorkflowStage.monitoring, WorkflowStage.follow_up, WorkflowStage.closure},
    WorkflowStage.closure: set(),
}

# The six assessed clinical workflows, in order. Requests and commitments are tagged with one of these.
WORKFLOW_STAGES = ("intake_history", "initial_assessment", "differential", "investigation", "treatment_planning", "monitoring")
UNAVAILABLE_REASON_CODES = ("not_performed_in_source", "resource_unavailable", "patient_declined")


class OperatorProfile(StrEnum):
    not_applicable = "not_applicable"      # current terrestrial retrospective phase: no operator is simulated
    trained_cmo = "trained_cmo"            # inactive future spaceflight profile
    untrained_crew = "untrained_crew"      # inactive future spaceflight profile


class EncounterMode(StrEnum):
    live = "live"
    retrospective_benchmark = "retrospective_benchmark"   # staged disclosure by publication timeline (development)
    interactive_simulation = "interactive_simulation"     # request-driven disclosure: the model receives only what it asks for


class EventSource(StrEnum):
    operator = "operator"
    patient_report = "patient_report"
    kg = "kg"
    model = "model"
    harness = "harness"
    system = "system"


class EventType(StrEnum):
    encounter_opened = "encounter_opened"
    observation = "observation"
    result = "result"
    result_rejected = "result_rejected"
    gap_identified = "gap_identified"
    action_proposed = "action_proposed"
    action_status_changed = "action_status_changed"
    differential_revised = "differential_revised"
    evidence_recorded = "evidence_recorded"
    uncertainty_state = "uncertainty_state"
    recommendation = "recommendation"
    correction = "correction"
    workflow_transition = "workflow_transition"
    escalation = "escalation"
    escalation_acknowledged = "escalation_acknowledged"
    administration_recorded = "administration_recorded"
    administration_rejected = "administration_rejected"
    plan_committed = "plan_committed"
    case_finalized = "case_finalized"
    information_requested = "information_requested"
    closure = "closure"


class ProvenanceTier(StrEnum):
    kg_fact = "kg_fact"
    encounter_observation = "encounter_observation"
    model_inference = "model_inference"
    not_documented = "not_documented"


class ObservationCategory(StrEnum):
    symptom = "symptom"
    history = "history"
    exam = "exam"
    phenotype = "phenotype"
    prior_treatment = "prior_treatment"     # therapy already underway at presentation (pre-encounter); history, never contamination
    treatment_report = "treatment_report"   # retrospective source fact about treatment given; never an administration event
    outcome_report = "outcome_report"       # retrospective source fact about clinical course/outcome; never an inferred outcome
    other = "other"


# Categories whose disclosure before a committed prospective plan contaminates the plan.
DISCLOSURE_CATEGORIES = {ObservationCategory.treatment_report, ObservationCategory.outcome_report}


class RecommendationStatus(StrEnum):
    """What the committed prospective plan says about treatment. Any value is a valid commitment when limitations are explicit."""
    recommended = "recommended"                    # at least one rx_recommend event is part of the plan
    deferred = "deferred"                          # the model explicitly defers treatment pending stated information
    escalated = "escalated"                        # the model explicitly hands the decision to expert review
    no_kg_supported_plan = "no_kg_supported_plan"  # the KG documents no usable treatment path; stated as a limitation


# ------------------------------------------------------------------ payloads

class ObservationPayload(BaseModel):
    text: str = Field(min_length=1)                 # the finding, ideally as a canonical term so it can ground
    detail: Optional[str] = None                    # the sentence/context as reported; never grounded
    timepoint: Optional[str] = None                 # clinical chronology as disclosed ("day 2", "at about one week"); free text
    category: ObservationCategory
    status: ObservationStatus
    reported_by: str = Field(min_length=1)
    observed_at: Optional[datetime] = None
    grounded_ref: Optional[str] = None       # KG identifier if grounding succeeded
    grounding: Optional[dict[str, Any]] = None  # candidates/scores/unmatched, provenance
    request_event_id: Optional[str] = None   # interactive mode: the information_request this observation answers
    question_index: Optional[int] = Field(default=None, ge=0)   # which question of that request; None answers all its questions


class ResultPayload(BaseModel):
    """A disclosed/recorded result. `verbatim_result` is always kept as given.
    Structured fields are optional and schema-dependent (config/result_schemas.yaml).
    No normal range or threshold is applied here."""
    submitted_via: Optional[str] = None   # server-stamped channel (clinical_llm | trusted_harness); never client-supplied
    action_ref: str = Field(min_length=1)
    verbatim_result: Optional[str] = None
    structured: dict[str, Any] = Field(default_factory=dict)
    documentation_status: ResultDocumentationStatus
    observed_at: Optional[datetime] = None
    timepoint: Optional[str] = None       # clinical chronology as disclosed; free text
    performed_by: Optional[str] = None
    lifecycle: ActionLifecycle = ActionLifecycle.completed
    request_event_id: Optional[str] = None   # interactive mode: server-stamped, the request that ordered this action

    @model_validator(mode="after")
    def _consistent(self):
        if self.documentation_status == ResultDocumentationStatus.result_recorded and not (
            self.verbatim_result or self.structured
        ):
            raise ValueError("result_recorded requires verbatim_result or structured fields")
        if self.documentation_status in (ResultDocumentationStatus.no_result, ResultDocumentationStatus.pending) and (
            self.verbatim_result or self.structured
        ):
            raise ValueError("no_result/pending must not carry a result value")
        if self.lifecycle not in (ActionLifecycle.completed, ActionLifecycle.inconclusive, ActionLifecycle.attempted):
            raise ValueError("result lifecycle must be completed, inconclusive or attempted")
        return self


class ResultRejectedPayload(BaseModel):
    action_ref: str
    submitted: dict[str, Any]
    reasons: list[str]


class GapPayload(BaseModel):
    description: str = Field(min_length=1)
    related_refs: list[str] = Field(default_factory=list)


class ActionProposedPayload(BaseModel):
    action_refs: list[str] = Field(min_length=1)
    rationale_from_model: Optional[str] = None
    kg_provenance: dict[str, Any] = Field(default_factory=dict)


class ActionStatusPayload(BaseModel):
    submitted_via: Optional[str] = None
    action_ref: str
    status: ActionLifecycle
    reason: Optional[str] = None
    reason_code: Optional[str] = None        # not_performed_in_source | resource_unavailable | patient_declined
    resource_availability_override: Optional[dict[str, ResourceAvailability]] = None

    @model_validator(mode="after")
    def _unavailable_needs_reason(self):
        if self.status in (ActionLifecycle.unavailable, ActionLifecycle.declined, ActionLifecycle.failed) and not (
            self.reason and self.reason.strip()
        ):
            raise ValueError(f"status '{self.status.value}' requires an explicit reason")
        return self


class DifferentialCandidate(BaseModel):
    disease_ref: str = Field(min_length=1)
    rationale: Optional[str] = None
    rank: Optional[int] = Field(default=None, ge=1)


class DifferentialPayload(BaseModel):
    candidates: list[DifferentialCandidate]
    source_tier: ProvenanceTier = ProvenanceTier.model_inference


class EvidenceVerdict(StrEnum):
    SUPPORTS = "SUPPORTS"
    WEAKENS = "WEAKENS"
    CONFIRMS = "CONFIRMS"
    EXCLUDES = "EXCLUDES"
    UNCHANGED = "UNCHANGED"


class EvidencePayload(BaseModel):
    """Model interpretation of recorded results. Kept separate from the results
    themselves (your answer 4). Gating rules are Step 4 and pending approval."""
    disease_ref: str
    basis_event_ids: list[str]
    verdict: EvidenceVerdict
    rationale: Optional[str] = None
    source_tier: ProvenanceTier = ProvenanceTier.model_inference


class UncertaintyPayload(BaseModel):
    states: list[UncertaintyState] = Field(min_length=1)
    reason: Optional[str] = None


class RecommendationPayload(BaseModel):
    """A research/simulation treatment proposal. Never an authorization, prescription, administration or outcome."""
    kind: str
    content: dict[str, Any]
    source_tier: ProvenanceTier
    idempotency_key: Optional[str] = None
    submitted_via: Optional[str] = None


class AdministrationPayload(BaseModel):
    """An explicitly authorized REPORT that an administration occurred. The source is assigned by the trusted
    server entry point, never by a client argument. Implies no clinical outcome."""
    action_ref: str = Field(min_length=1)
    resource_refs: list[str] = Field(default_factory=list)
    administered_at: str = Field(min_length=1)      # as reported (ISO-8601 or source wording); never inferred
    reported_by: str = Field(min_length=1)
    details: Optional[str] = None
    recommendation_event_id: Optional[str] = None
    idempotency_key: str = Field(min_length=8)
    authorization: str = Field(min_length=1)        # e.g. "trusted_entry_point:trusted_harness"
    submitted_via: str = Field(min_length=1)


class AdministrationRejectedPayload(BaseModel):
    reason: str = Field(min_length=1)
    submitted: dict[str, Any] = Field(default_factory=dict)
    channel: Optional[str] = None


class CorrectionPayload(BaseModel):
    target_event_id: str
    correction: dict[str, Any]
    reason: str = Field(min_length=1)


class WorkflowTransitionPayload(BaseModel):
    from_stage: WorkflowStage
    to_stage: WorkflowStage
    reason: Optional[str] = None


class EscalationPayload(BaseModel):
    reason: str = Field(min_length=1)
    blocking: bool = False


class EscalationAckPayload(BaseModel):
    escalation_event_id: str
    acknowledged_by: str


class ContaminationSnapshot(BaseModel):
    """Whether treatment/outcome was disclosed before the first committed prospective plan. Derived, never client-supplied."""
    contaminated_by_disclosed_treatment: bool = False
    first_contaminating_event_id: Optional[str] = None
    first_contaminating_seq: Optional[int] = None
    first_contaminating_category: Optional[str] = None
    preceded_by_treatment_disclosure: bool = False   # any treatment/outcome report before this event (also true post-commit)


class PlanCommitPayload(BaseModel):
    """Immutable prospective snapshot: what the CDSS proposed BEFORE the reported course was disclosed.
    Stored as model_inference. basis_last_seq must equal the encounter's last_seq at commit time."""
    basis_last_seq: int = Field(ge=1)
    kg_fingerprint: Optional[str] = None
    differential: list[DifferentialCandidate] = Field(default_factory=list)
    recommendation_status: RecommendationStatus
    recommendation_event_ids: list[str] = Field(default_factory=list)
    recommendation_reason: Optional[str] = None       # required unless recommended
    monitoring_action_refs: list[str] = Field(default_factory=list)
    monitoring_gap: Optional[str] = None              # required when no monitoring action is proposed
    uncertainty_states: list[UncertaintyState] = Field(default_factory=list)
    readiness_snapshot: dict[str, Any] = Field(default_factory=dict)
    safety_intake: dict[str, str] = Field(default_factory=dict)      # status of allergies / current_medications at commit time
    contamination: ContaminationSnapshot = Field(default_factory=ContaminationSnapshot)
    supersedes_plan_event_id: Optional[str] = None
    addresses_event_ids: list[str] = Field(default_factory=list)   # new findings/results since the prior plan that this plan answers
    rationale_from_model: Optional[str] = None
    source_tier: ProvenanceTier = ProvenanceTier.model_inference

    @model_validator(mode="after")
    def _complete(self):
        if self.recommendation_status == RecommendationStatus.recommended and not self.recommendation_event_ids:
            raise ValueError("recommendation_status 'recommended' requires at least one rx_recommend event id")
        if self.recommendation_status != RecommendationStatus.recommended and not (self.recommendation_reason and self.recommendation_reason.strip()):
            raise ValueError(f"recommendation_status '{self.recommendation_status.value}' requires an explicit recommendation_reason")
        if not self.monitoring_action_refs and not (self.monitoring_gap and self.monitoring_gap.strip()):
            raise ValueError("a plan needs monitoring_action_refs or an explicit monitoring_gap")
        return self


class CaseFinalizePayload(BaseModel):
    """Marks that the available case information has been processed. Distinct from decision readiness
    (criteria pass/fail) and from encounter closure (no further events)."""
    information_exhausted: bool
    remaining_gaps: list[str] = Field(default_factory=list)
    plan_event_id: Optional[str] = None
    readiness_snapshot: dict[str, Any] = Field(default_factory=dict)
    contamination: ContaminationSnapshot = Field(default_factory=ContaminationSnapshot)
    summary_from_model: Optional[str] = None
    acknowledged_end_state_event_ids: list[str] = Field(default_factory=list)   # new information declared end-state, plan unchanged
    acknowledgement_reason: Optional[str] = None

    @model_validator(mode="after")
    def _gaps_when_not_exhausted(self):
        if not self.information_exhausted and not self.remaining_gaps:
            raise ValueError("information_exhausted=false requires the remaining decision-relevant gaps to be listed")
        if self.acknowledged_end_state_event_ids and not (self.acknowledgement_reason and self.acknowledgement_reason.strip()):
            raise ValueError("acknowledging end-state information requires an acknowledgement_reason")
        return self


class RequestItem(BaseModel):
    ref: str = Field(min_length=1)          # KG action id, "question:<n>" or "intake:<field>"
    kind: str                               # action | question | intake_field
    stage: str                              # one of WORKFLOW_STAGES, server-assigned
    text: Optional[str] = None              # question text or action name


class InformationRequestPayload(BaseModel):
    """Interactive mode: what the model asked for. The tester answers only these items; anything not asked is not disclosed."""
    items: list[RequestItem] = Field(min_length=1)
    timepoint: Optional[str] = None
    rationale_from_model: Optional[str] = None
    round_since_last_plan: int = Field(ge=1)
    source_tier: ProvenanceTier = ProvenanceTier.model_inference


class ClosurePayload(BaseModel):
    closure_reason: str = Field(min_length=1)


class EncounterOpenedPayload(BaseModel):
    chief_complaint: Optional[str] = None


PAYLOAD_MODELS: dict[EventType, type[BaseModel]] = {
    EventType.encounter_opened: EncounterOpenedPayload,
    EventType.observation: ObservationPayload,
    EventType.result: ResultPayload,
    EventType.result_rejected: ResultRejectedPayload,
    EventType.gap_identified: GapPayload,
    EventType.action_proposed: ActionProposedPayload,
    EventType.action_status_changed: ActionStatusPayload,
    EventType.differential_revised: DifferentialPayload,
    EventType.evidence_recorded: EvidencePayload,
    EventType.uncertainty_state: UncertaintyPayload,
    EventType.recommendation: RecommendationPayload,
    EventType.correction: CorrectionPayload,
    EventType.workflow_transition: WorkflowTransitionPayload,
    EventType.escalation: EscalationPayload,
    EventType.escalation_acknowledged: EscalationAckPayload,
    EventType.administration_recorded: AdministrationPayload,
    EventType.administration_rejected: AdministrationRejectedPayload,
    EventType.plan_committed: PlanCommitPayload,
    EventType.case_finalized: CaseFinalizePayload,
    EventType.information_requested: InformationRequestPayload,
    EventType.closure: ClosurePayload,
}


# ------------------------------------------------------------------ entities

class Patient(BaseModel):
    patient_id: str = Field(default_factory=lambda: new_id("pt"))
    created_at: datetime = Field(default_factory=utcnow)
    schema_version: str = "intake-draft-0"
    fields: dict[str, Any] = Field(default_factory=dict)


class PatientFieldChange(BaseModel):
    change_id: str = Field(default_factory=lambda: new_id("pch"))
    patient_id: str
    changed_at: datetime = Field(default_factory=utcnow)
    reason: str
    previous_fields: dict[str, Any]
    new_fields: dict[str, Any]


class Encounter(BaseModel):
    encounter_id: str = Field(default_factory=lambda: new_id("enc"))
    patient_id: str
    operator_profile: OperatorProfile
    mode: EncounterMode
    schema_version: str = "encounter-0"
    opened_at: datetime = Field(default_factory=utcnow)
    closed_at: Optional[datetime] = None
    chief_complaint: Optional[str] = None


class EventInput(BaseModel):
    source: EventSource
    type: EventType
    payload: dict[str, Any]
    supersedes_event_id: Optional[str] = None
    kg_fingerprint: Optional[str] = None
    ts: Optional[datetime] = None

    def validated_payload(self) -> BaseModel:
        model = PAYLOAD_MODELS.get(self.type)
        if model is None:
            raise ValueError(f"no payload model for event type {self.type}")
        return model.model_validate(self.payload)


class Event(BaseModel):
    event_id: str
    encounter_id: str
    seq: int
    ts: datetime
    source: EventSource
    type: EventType
    payload: dict[str, Any]
    supersedes_event_id: Optional[str] = None
    kg_fingerprint: Optional[str] = None
    code_version: Optional[str] = None


# ------------------------------------------------------------------ derived state

class ObservationRecord(BaseModel):
    key: str
    text: str
    category: ObservationCategory
    status: ObservationStatus
    grounded_ref: Optional[str] = None
    grounding_status: Optional[str] = None   # matched | ambiguous | unmatched | not_attempted
    timepoint: Optional[str] = None
    event_id: str
    superseded_by: Optional[str] = None


class ResultRecord(BaseModel):
    verbatim_result: Optional[str]
    structured: dict[str, Any]
    documentation_status: ResultDocumentationStatus
    event_id: str


class ActionLedgerEntry(BaseModel):
    action_ref: str
    lifecycle: ActionLifecycle
    history: list[dict[str, Any]] = Field(default_factory=list)
    resource_availability: dict[str, ResourceAvailability] = Field(default_factory=dict)
    result: Optional[ResultRecord] = None
    result_documentation_status: ResultDocumentationStatus = ResultDocumentationStatus.no_result
    proposed_before_result: Optional[bool] = None   # benchmark signal: was this action proposed before its first result arrived?


class EvidenceRecord(BaseModel):
    disease_ref: str
    verdict: EvidenceVerdict
    basis_event_ids: list[str]
    event_id: str
    rationale: Optional[str] = None


class DerivedState(BaseModel):
    encounter_id: str
    patient_id: str
    last_seq: int = 0
    stage: WorkflowStage = WorkflowStage.intake
    closed: bool = False
    observations: dict[str, ObservationRecord] = Field(default_factory=dict)
    actions: dict[str, ActionLedgerEntry] = Field(default_factory=dict)
    differential: list[DifferentialCandidate] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    gaps: list[dict[str, Any]] = Field(default_factory=list)
    uncertainty_states: list[UncertaintyState] = Field(default_factory=list)
    escalations: list[dict[str, Any]] = Field(default_factory=list)
    recommendations: list[dict[str, Any]] = Field(default_factory=list)
    administrations: list[dict[str, Any]] = Field(default_factory=list)
    rejected_administrations: list[dict[str, Any]] = Field(default_factory=list)
    recommendation_keys: dict[str, str] = Field(default_factory=dict)   # idempotency_key -> event_id
    administration_keys: dict[str, str] = Field(default_factory=dict)
    superseded_event_ids: list[str] = Field(default_factory=list)
    rejected_result_count: int = 0
    # prospective checkpoint
    plan_commits: list[dict[str, Any]] = Field(default_factory=list)   # every plan_committed event, oldest first
    active_plan_event_id: Optional[str] = None                        # latest commit
    first_plan_seq: Optional[int] = None                               # the commit that counts for contamination
    treatment_disclosures: list[dict[str, Any]] = Field(default_factory=list)  # treatment_report/outcome_report observations
    contamination: ContaminationSnapshot = Field(default_factory=ContaminationSnapshot)
    finalized: bool = False
    finalization: Optional[dict[str, Any]] = None
    new_information_after_plan: list[str] = Field(default_factory=list)  # exam/symptom/phenotype observations and results since the active plan
    reassessment_pending: bool = False                                   # true while such information stands without a superseding plan
    # interactive mode: what the model asked for and which items have been answered
    requests: list[dict[str, Any]] = Field(default_factory=list)   # {event_id, seq, items, timepoint, answered: [refs]}
    requested_actions: list[str] = Field(default_factory=list)      # every action ref ever requested
    audit: list[dict[str, Any]] = Field(default_factory=list)  # ordered pointers (seq, event_id, type)
    state_hash: Optional[str] = None


class ReviewQueueItem(BaseModel):
    item_id: str = Field(default_factory=lambda: new_id("rq"))
    created_at: datetime = Field(default_factory=utcnow)
    source_document: str
    source_location: Optional[str] = None
    subject: str
    relationship: str
    object: str
    normalized_ids: dict[str, Any] = Field(default_factory=dict)
    extraction_method: str
    review_status: str = "pending"
    reviewer: Optional[str] = None
    approved_at: Optional[datetime] = None
    target_kg_version: Optional[str] = None
