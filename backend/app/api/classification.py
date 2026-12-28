"""Read-only document classification endpoint (SRS v1.3 API-12, F117–F122).

Exposes the closed Stage 3 classical CV classifier plus Stage 4 F122 heuristic
confidence & uncertainty evaluation via:
``POST /api/v1/sessions/{session_id}/images/{image_id}/classify``.

Strict Phase 9 boundaries:
- Zero OCR cues or activation (unsupported fields like ``use_ocr_cues`` are rejected
  with HTTP 422 via ``extra="forbid"``).
- Never exposes a ``probability`` or calibrated-probability field.
- Never mutates image bytes, session state, page ordering, batch state, or exports.
- Operates independently of boundary detection (uses existing ``warped.png`` when
  available, otherwise ``original``; target used is reported explicitly).
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.scanning import _WARPED_FILE, _image_cache_dir, _load_bgr_image
from app.api.sessions import _run_thread_holding_lease
from app.classification import classify_document
from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.security import AuthPrincipal, get_current_principal
from app.core.storage import resolve_confined_path
from app.services.classification_confidence import (
    CLASSIFICATION_CONFIDENCE_VERSION,
    evaluate_classification_confidence,
)
from app.services.session_manager import SessionManager

router = APIRouter(prefix="/sessions", tags=["Classification"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
ClassificationTarget = Literal["original", "warped"]


class ClassifyRequest(BaseModel):
    """SRS v1.3 API-12 request body for Phase 9 (rejects unsupported fields)."""

    model_config = ConfigDict(extra="forbid")


class RuleContributionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    feature_keys: list[str]
    weight: float
    cue_strength: float
    contribution: float
    explanation: str


class CandidateDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rank: int = Field(ge=1)
    label: str
    classification_score: float = Field(ge=0.0, le=1.0)
    evidence_summary: str
    contributions: list[RuleContributionDTO]


class ClassifyResponse(BaseModel):
    """SRS v1.3 API-12 response (F117–F122; no probability field)."""

    model_config = ConfigDict(extra="forbid")

    label: str
    classification_score: float = Field(ge=0.0, le=1.0)
    confidence_estimate: float = Field(ge=0.0, le=1.0)
    margin: float = Field(ge=0.0, le=1.0)
    is_uncertain: bool
    uncertainty_reasons: list[str]
    confidence_kind: Literal["heuristic_estimate"]
    confidence_version: str
    confidence_threshold: float
    margin_threshold: float
    score_kind: str
    fallback_reason: str | None
    top_k: list[CandidateDTO]
    all_scores: dict[str, float]
    target: ClassificationTarget
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    working_width: int = Field(ge=1)
    working_height: int = Field(ge=1)
    scale_factor: float
    is_blank_or_low_info: bool
    feature_version: str
    algorithm_version: str
    is_provisional: bool
    is_calibrated: bool
    calibration_status: str
    provisional_note: str


@router.post(
    "/{session_id}/images/{image_id}/classify",
    response_model=ClassifyResponse,
)
async def classify_image(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
    body: ClassifyRequest | None = None,
) -> ClassifyResponse:
    """Classify a session image into the 7 SRS v1.3 labels with F122 metadata."""
    _ = body or ClassifyRequest()
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    session = await manager.acquire_operation(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    )
    lease_transferred = False
    try:
        image = await manager.get_image_record_locked(session, image_id)
        cache_dir = _image_cache_dir(session.work_dir, image_id)
        warped_path = resolve_confined_path(cache_dir, _WARPED_FILE)
        if image.has_warped and warped_path.is_file():
            target: ClassificationTarget = "warped"
            img_path = warped_path
        else:
            target = "original"
            img_path = resolve_confined_path(session.uploads_dir, image.filename)
            if not img_path.is_file():
                raise NotFoundError(
                    message="Stored image file is missing.",
                    code="image_not_found",
                )

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        def _run_classify() -> ClassifyResponse:
            try:
                bgr = _load_bgr_image(img_path)
            except ValueError as exc:
                raise UnprocessableEntityError(
                    message="Stored image could not be decoded for classification.",
                    code="invalid_image_state",
                ) from exc
            try:
                cls_result = classify_document(bgr, color_order="BGR")
                conf_result = evaluate_classification_confidence(cls_result)
            except ValueError as exc:
                raise UnprocessableEntityError(
                    message="Image state is unsupported for classification.",
                    code="invalid_image_state",
                ) from exc

            return ClassifyResponse(
                label=conf_result.label,
                classification_score=conf_result.classification_score,
                confidence_estimate=conf_result.confidence_estimate,
                margin=conf_result.margin,
                is_uncertain=conf_result.is_uncertain,
                uncertainty_reasons=list(conf_result.uncertainty_reasons),
                confidence_kind=conf_result.confidence_kind,
                confidence_version=CLASSIFICATION_CONFIDENCE_VERSION,
                confidence_threshold=conf_result.confidence_threshold,
                margin_threshold=conf_result.margin_threshold,
                score_kind=cls_result.score_kind,
                fallback_reason=conf_result.fallback_reason,
                top_k=[
                    CandidateDTO(
                        rank=cand.rank,
                        label=cand.label,
                        classification_score=cand.classification_score,
                        evidence_summary=cand.evidence_summary,
                        contributions=[
                            RuleContributionDTO(
                                rule_id=c.rule_id,
                                feature_keys=list(c.feature_keys),
                                weight=c.weight,
                                cue_strength=c.cue_strength,
                                contribution=c.contribution,
                                explanation=c.explanation,
                            )
                            for c in cand.contributions
                        ],
                    )
                    for cand in conf_result.top_k_candidates
                ],
                all_scores={
                    cs.label: cs.raw_score for cs in conf_result.all_class_scores
                },
                target=target,
                width=cls_result.original_width,
                height=cls_result.original_height,
                working_width=cls_result.working_width,
                working_height=cls_result.working_height,
                scale_factor=cls_result.scale_factor,
                is_blank_or_low_info=cls_result.is_blank_or_low_info,
                feature_version=cls_result.feature_version,
                algorithm_version=cls_result.feature_version,
                is_provisional=conf_result.is_provisional,
                is_calibrated=conf_result.is_calibrated,
                calibration_status=conf_result.calibration_status,
                provisional_note=conf_result.provisional_note,
            )

        return await _run_thread_holding_lease(
            _run_classify,
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
            timeout_seconds=settings.request_timeout_seconds,
            timeout_message="Document classification exceeded the request timeout.",
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)
