"""
Typed API schemas (rebuild Phase 5). Every case response carries the decision, the measured scores, the model
versions and the GenAI / retrieval status, so the client never has to guess what produced a field.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from smart_system.vision.decision import Decision  # re-exported: the one Decision enum

__all__ = ["Decision", "TopK", "QualityReport", "GenAIStatus", "RetrievalStatus", "Evidence", "GradCam",
           "ModelVersions", "CaseContext", "Citation", "ChemicalNote", "CitedItem", "ValidationReport", "Assessment",
           "FollowUpAnswer", "CaseResponse", "CaseRecord", "Message", "FollowUpRequest",
           "FollowUpResponse", "ErrorResponse", "SupportedClass", "SupportedResponse", "Measured", "MeasuredSet", "Sample", "SamplesResponse",
           "HealthResponse", "SecondOpinion", "RESEARCH_NOTICE"]

RESEARCH_NOTICE = ("Research prototype. The result comes from an image model with measured error rates and is not a "
                   "verified diagnosis. Confirm with a local agricultural extension officer before acting.")


class TopK(BaseModel):
    label: str
    crop: str
    condition: str
    display_name: str
    probability: float = Field(ge=0, le=1, description="model probability (temperature-scaled softmax), not a "
                                                       "verified likelihood")


class QualityReport(BaseModel):
    passed: bool
    reasons: list[str]
    messages: list[str]
    metrics: dict[str, float]


class GenAIStatus(BaseModel):
    status: Literal["ok", "degraded", "skipped"]
    model: str | None = None
    latency_ms: float | None = None
    reason: str | None = None
    cached: bool = Field(False, description="true: the reply to this exact prompt was stored earlier and reused "
                                            "(no Gemini call); it was validated again for this response")


class RetrievalStatus(BaseModel):
    status: Literal["ok", "INSUFFICIENT_EVIDENCE", "not_run"]
    reason: str | None = None


class Evidence(BaseModel):
    chunk_id: str
    title: str
    publisher: str
    url: str | None = None
    page: int | None = None
    section: str | None = None
    text: str


class GradCam(BaseModel):
    label: str
    image_png_base64: str
    note: str


class Citation(BaseModel):
    n: int
    chunk_id: str
    publisher: str | None = None
    title: str | None = None
    page: int | None = None
    section: str | None = None
    url: str | None = None


class ChemicalNote(BaseModel):
    name: str
    cibrc: dict[str, dict] = Field(description="per crop: {status: registered | not_in_cibrc_major_uses_for_crop, "
                                               "targets?: [...]}, from the CIB&RC major-uses lists")


class CitedItem(BaseModel):
    type: Literal["cultural", "biological", "chemical", "monitoring"] | None = None
    text: str
    chunk_ids: list[str]
    citations: list[int] = Field(description="numbers into the citations list")
    chemicals: list[ChemicalNote] = []


class ValidationReport(BaseModel):
    items_returned: int
    items_with_valid_citations: int
    items_kept: int
    citation_validity: float | None
    dropped: list[dict]
    blocked_chemicals: list[str]
    blocked_doses: list[str]
    implausible_doses: list[str] = Field(default=[], description="quoted verbatim from a source but implausible "
                                                                 "(e.g. kg per litre); withheld")


class Assessment(BaseModel):
    """GenAI text that passed citation and safety validation. `facts` are the server's values, not the model's."""
    summary: str
    claims: list[CitedItem]
    immediate_actions: list[CitedItem]
    monitoring: list[CitedItem]
    prevention: list[CitedItem]
    uncertainty_and_limits: str
    questions_for_farmer: list[str]
    when_to_contact_expert: str
    citations: list[Citation]
    safety_note: str
    validation: ValidationReport
    facts: dict
    prompt_version: str


class FollowUpAnswer(BaseModel):
    answer: list[CitedItem]
    uncertainty_and_limits: str
    questions_for_farmer: list[str]
    citations: list[Citation]
    safety_note: str
    validation: ValidationReport
    prompt_version: str


class SecondOpinion(BaseModel):
    """Gemini's look at the photo when the trained model gave no answer (smart_system/rag/second_opinion.py).
    Not the trained model; no measured accuracy; chemicals and doses are removed by the server."""
    is_plant_leaf: bool
    crop: str
    condition: str
    confidence: Literal["low", "medium", "high"]
    visible_signs: list[str] = []
    other_possibilities: list[str] = []
    next_steps: list[str] = []
    removed_sentences: int = 0
    note: str
    prompt_version: str


class ModelVersions(BaseModel):
    classifier: str
    gate: str
    policy: str
    preprocessing: str
    index: str | None = None


class CaseContext(BaseModel):
    stated_crop: str | None = None
    growth_stage: str | None = None
    symptoms: str | None = None
    location: str | None = None
    sample_id: str | None = None


class CaseResponse(BaseModel):
    case_id: str
    created_at: str
    decision: Decision
    reasons: list[str]
    messages: list[str] = Field(description="plain-language explanation of the decision")
    top_k: list[TopK]
    crop_restricted: bool = False
    gate_score: float | None = None
    in_dist_score: float | None = None
    quality: QualityReport | None = None
    context: CaseContext
    gradcam: GradCam | None = None
    evidence: list[Evidence] = []
    retrieval: RetrievalStatus
    assessment: Assessment | None = None
    genai: GenAIStatus
    second_opinion: SecondOpinion | None = None
    second_opinion_status: GenAIStatus | None = None
    model_versions: ModelVersions
    latency_ms: float
    notice: str = RESEARCH_NOTICE


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: str


class CaseRecord(CaseResponse):
    conversation: list[Message] = []


class FollowUpRequest(BaseModel):
    # extra fields (e.g. a client-sent "decision" or "assessment") are ignored: facts come from the case store
    model_config = ConfigDict(extra="ignore")
    question: str = Field(min_length=1, max_length=1000)


class FollowUpResponse(BaseModel):
    case_id: str
    decision: Decision
    answer: str | None = Field(description="validated answer text with [n] citation markers; None when there is none")
    answer_detail: FollowUpAnswer | None = None
    evidence: list[Evidence] = []
    retrieval: RetrievalStatus
    genai: GenAIStatus
    conversation: list[Message]
    model_versions: ModelVersions
    notice: str = RESEARCH_NOTICE


class ErrorResponse(BaseModel):
    error: str
    message: str
    decision: Decision | None = None
    model_versions: ModelVersions | None = None


class SupportedClass(BaseModel):
    label: str
    crop: str
    condition: str
    display_name: str
    healthy: bool


class MeasuredSet(BaseModel):
    n: int
    answered_coverage: float = Field(description="share of the set answered (HEALTHY or DISEASE_DETECTED)")
    answered_accuracy: float = Field(description="top-1 accuracy on the answered images")


class Measured(BaseModel):
    """How often answered cases were right on held-out test sets, copied from reports/<run_id>/rejection.json."""
    source: str
    policy: str
    tau_select: float = Field(description="model probability at or above which the model answers (if all other "
                                          "checks pass)")
    sets: dict[str, MeasuredSet] = Field(description="test = held-out lab photos (PlantVillage), field_test = "
                                                     "held-out field photos (PlantDoc test split)")


class SupportedResponse(BaseModel):
    crops: list[str]
    classes: list[SupportedClass]
    model_versions: ModelVersions
    measured: Measured | None = Field(None, description="None when the report file is not present")
    notice: str = RESEARCH_NOTICE


class Sample(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    title: str
    url: str


class SamplesResponse(BaseModel):
    samples: list[Sample]
    note: str


class HealthResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    errors: list[str]
    warnings: list[str] = []                 # e.g. knowledge base missing while KV_REQUIRE_KB=false
    model_versions: ModelVersions | None = None
    device: str | None = None
    genai_key_present: bool
    genai_model: str | None = None
    genai_fallback_models: list[str] = []
    case_store: bool
    knowledge_base: bool
    uptime_s: float
