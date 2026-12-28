"""Read-only document quality assessment endpoint (SRS v1.3 API-11, F111–F116).

Exposes existing Stage 1 primitives and Stage 2 composite scoring/recommendations
via ``POST /api/v1/sessions/{session_id}/images/{image_id}/quality``.

Strict read-only guarantees:
- Does not trigger scanning or detection.
- Never silently substitutes ``original`` when ``target="warped"`` is unavailable.
- Never mutates image bytes, session state, page ordering, batch state, or exports.
- Preserves provisional/uncalibrated metadata (``is_provisional=True``,
  ``is_calibrated=False``, ``calibration_status="provisional_uncalibrated"``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.scanning import _WARPED_FILE, _image_cache_dir, _load_bgr_image
from app.api.sessions import _run_thread_holding_lease
from app.core.config import Settings
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.security import AuthPrincipal, get_current_principal
from app.core.storage import resolve_confined_path
from app.quality import QualityAssessmentReport, assess_document_quality
from app.services.session_manager import SessionManager

router = APIRouter(prefix="/sessions", tags=["Quality"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
QualityTarget = Literal["original", "warped"]


class QualityAssessRequest(BaseModel):
    """SRS v1.3 API-11 request body (strict: rejects unknown fields)."""

    model_config = ConfigDict(extra="forbid")

    target: QualityTarget = "warped"


class BlurDiagnosticsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    laplacian_variance: float
    modified_laplacian: float
    luminance_std: float
    original_width: int
    original_height: int
    working_width: int
    working_height: int
    scale_factor: float
    is_flat: bool
    is_too_small: bool
    normalized_score: float | None
    normalized_score_basis: str
    tier: str
    warning: bool
    interpretation: str
    is_provisional: bool
    calibration_status: str


class BrightnessDiagnosticsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mean: float
    std: float
    p5: float
    p50: float
    p95: float
    local_mean_std: float
    local_min_mean: float
    local_max_mean: float
    local_range: float
    grid_rows: int
    grid_cols: int
    normalized_score: float
    normalized_score_basis: str
    classification: str
    is_too_dark: bool
    is_too_bright: bool
    is_uneven: bool
    warning: bool
    interpretation: str
    is_provisional: bool
    calibration_status: str


class GlareClusterDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bbox: list[int] = Field(min_length=4, max_length=4)
    area_px: int
    area_percent: float
    mean_luminance: float
    max_luminance: float
    surrounding_mean: float
    surrounding_contrast: float
    is_near_border: bool
    overlaps_text_region: bool


class OverexposureDiagnosticsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    saturated_percent: float
    interior_saturated_percent: float
    margin_saturated_percent: float
    pure_clipped_percent: float
    midtone_paper_percent: float
    dark_content_percent: float
    largest_cluster_area_percent: float
    localized_glare_cluster_count: int
    text_overlapping_glare_count: int
    clusters: list[GlareClusterDTO]
    normalized_score: float
    normalized_score_basis: str
    likely_white_background: bool
    has_localized_glare: bool
    is_widespread_overexposure: bool
    text_region_clipped: bool
    classification: str
    warning: bool
    interpretation: str
    is_provisional: bool
    calibration_status: str


class ContrastDiagnosticsDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rms_contrast: float
    dynamic_range: float
    p5: float
    p95: float
    michelson_global: float
    local_contrast_median: float
    local_michelson_median: float
    grid_rows: int
    grid_cols: int
    otsu_threshold: float | None
    background_mean: float | None
    foreground_mean: float | None
    foreground_fraction: float | None
    text_background_delta: float | None
    is_blank_or_uniform: bool
    normalized_score: float | None
    normalized_score_basis: str
    is_low_dynamic_range: bool
    is_low_rms: bool
    is_low_separation: bool
    is_low_local_contrast: bool
    classification: str
    warning: bool
    interpretation: str
    is_provisional: bool
    calibration_status: str


class QualitySubScoresDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    blur: float | None
    brightness: float | None
    overexposure: float | None
    contrast: float | None


class QualityCapDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    cap_value: float
    evidence_keys: list[str]
    reason: str


class SuggestedActionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    label: str
    params: dict[str, Any]


class QualityRecommendationDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    dimension: str
    category: str
    priority: str
    message: str
    evidence_keys: list[str]
    suggested_action: SuggestedActionDTO | None = None
    irreversible_loss_note: str | None = None


class QualityAssessResponse(BaseModel):
    """SRS v1.3 API-11 structured response exposing F111–F116 diagnostics."""

    model_config = ConfigDict(extra="forbid")

    target: QualityTarget
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    algorithm_version: str
    scoring_config_version: str
    recommendations_version: str
    is_provisional: bool
    is_calibrated: bool
    calibration_status: str
    blur: BlurDiagnosticsDTO
    brightness: BrightnessDiagnosticsDTO
    overexposure: OverexposureDiagnosticsDTO
    contrast: ContrastDiagnosticsDTO
    sub_scores: QualitySubScoresDTO
    raw_weighted_score: float | None
    score: float | None
    tier: str
    is_indeterminate: bool
    indeterminate_reasons: list[str]
    applied_caps: list[QualityCapDTO]
    weights: dict[str, float]
    recommendations: list[QualityRecommendationDTO]


def _serialize_report(
    report: QualityAssessmentReport, target: QualityTarget
) -> QualityAssessResponse:
    b = report.blur
    br = report.brightness
    ov = report.overexposure
    co = report.contrast
    comp = report.composite
    return QualityAssessResponse(
        target=target,
        width=report.width,
        height=report.height,
        algorithm_version=report.algorithm_version,
        scoring_config_version=report.scoring_config_version,
        recommendations_version=report.recommendations_version,
        is_provisional=report.is_provisional,
        is_calibrated=report.is_calibrated,
        calibration_status=report.calibration_status,
        blur=BlurDiagnosticsDTO(
            laplacian_variance=b.laplacian_variance,
            modified_laplacian=b.modified_laplacian,
            luminance_std=b.luminance_std,
            original_width=b.original_width,
            original_height=b.original_height,
            working_width=b.working_width,
            working_height=b.working_height,
            scale_factor=b.scale_factor,
            is_flat=b.is_flat,
            is_too_small=b.is_too_small,
            normalized_score=b.normalized_score,
            normalized_score_basis=b.normalized_score_basis,
            tier=b.tier,
            warning=b.warning,
            interpretation=b.interpretation,
            is_provisional=b.is_provisional,
            calibration_status=b.calibration_status,
        ),
        brightness=BrightnessDiagnosticsDTO(
            mean=br.mean,
            std=br.std,
            p5=br.p5,
            p50=br.p50,
            p95=br.p95,
            local_mean_std=br.local_mean_std,
            local_min_mean=br.local_min_mean,
            local_max_mean=br.local_max_mean,
            local_range=br.local_range,
            grid_rows=br.grid_rows,
            grid_cols=br.grid_cols,
            normalized_score=br.normalized_score,
            normalized_score_basis=br.normalized_score_basis,
            classification=br.classification,
            is_too_dark=br.is_too_dark,
            is_too_bright=br.is_too_bright,
            is_uneven=br.is_uneven,
            warning=br.warning,
            interpretation=br.interpretation,
            is_provisional=br.is_provisional,
            calibration_status=br.calibration_status,
        ),
        overexposure=OverexposureDiagnosticsDTO(
            saturated_percent=ov.saturated_percent,
            interior_saturated_percent=ov.interior_saturated_percent,
            margin_saturated_percent=ov.margin_saturated_percent,
            pure_clipped_percent=ov.pure_clipped_percent,
            midtone_paper_percent=ov.midtone_paper_percent,
            dark_content_percent=ov.dark_content_percent,
            largest_cluster_area_percent=ov.largest_cluster_area_percent,
            localized_glare_cluster_count=ov.localized_glare_cluster_count,
            text_overlapping_glare_count=ov.text_overlapping_glare_count,
            clusters=[
                GlareClusterDTO(
                    bbox=list(c.bbox),
                    area_px=c.area_px,
                    area_percent=c.area_percent,
                    mean_luminance=c.mean_luminance,
                    max_luminance=c.max_luminance,
                    surrounding_mean=c.surrounding_mean,
                    surrounding_contrast=c.surrounding_contrast,
                    is_near_border=c.is_near_border,
                    overlaps_text_region=c.overlaps_text_region,
                )
                for c in ov.clusters
            ],
            normalized_score=ov.normalized_score,
            normalized_score_basis=ov.normalized_score_basis,
            likely_white_background=ov.likely_white_background,
            has_localized_glare=ov.has_localized_glare,
            is_widespread_overexposure=ov.is_widespread_overexposure,
            text_region_clipped=ov.text_region_clipped,
            classification=ov.classification,
            warning=ov.warning,
            interpretation=ov.interpretation,
            is_provisional=ov.is_provisional,
            calibration_status=ov.calibration_status,
        ),
        contrast=ContrastDiagnosticsDTO(
            rms_contrast=co.rms_contrast,
            dynamic_range=co.dynamic_range,
            p5=co.p5,
            p95=co.p95,
            michelson_global=co.michelson_global,
            local_contrast_median=co.local_contrast_median,
            local_michelson_median=co.local_michelson_median,
            grid_rows=co.grid_rows,
            grid_cols=co.grid_cols,
            otsu_threshold=co.otsu_threshold,
            background_mean=co.background_mean,
            foreground_mean=co.foreground_mean,
            foreground_fraction=co.foreground_fraction,
            text_background_delta=co.text_background_delta,
            is_blank_or_uniform=co.is_blank_or_uniform,
            normalized_score=co.normalized_score,
            normalized_score_basis=co.normalized_score_basis,
            is_low_dynamic_range=co.is_low_dynamic_range,
            is_low_rms=co.is_low_rms,
            is_low_separation=co.is_low_separation,
            is_low_local_contrast=co.is_low_local_contrast,
            classification=co.classification,
            warning=co.warning,
            interpretation=co.interpretation,
            is_provisional=co.is_provisional,
            calibration_status=co.calibration_status,
        ),
        sub_scores=QualitySubScoresDTO(
            blur=comp.sub_scores.blur,
            brightness=comp.sub_scores.brightness,
            overexposure=comp.sub_scores.overexposure,
            contrast=comp.sub_scores.contrast,
        ),
        raw_weighted_score=comp.raw_weighted_score,
        score=comp.score,
        tier=comp.tier,
        is_indeterminate=comp.is_indeterminate,
        indeterminate_reasons=list(comp.indeterminate_reasons),
        applied_caps=[
            QualityCapDTO(
                code=cap.code,
                cap_value=cap.cap_value,
                evidence_keys=list(cap.evidence_keys),
                reason=cap.reason,
            )
            for cap in comp.applied_caps
        ],
        weights=dict(comp.weights),
        recommendations=[
            QualityRecommendationDTO(
                id=rec.id,
                dimension=rec.dimension,
                category=rec.category,
                priority=rec.priority,
                message=rec.message,
                evidence_keys=list(rec.evidence_keys),
                suggested_action=(
                    SuggestedActionDTO(
                        action_id=rec.suggested_action.action_id,
                        label=rec.suggested_action.label,
                        params=dict(rec.suggested_action.params),
                    )
                    if rec.suggested_action is not None
                    else None
                ),
                irreversible_loss_note=rec.irreversible_loss_note,
            )
            for rec in report.recommendations
        ],
    )


@router.post(
    "/{session_id}/images/{image_id}/quality",
    response_model=QualityAssessResponse,
)
async def assess_image_quality(
    session_id: UUID,
    image_id: UUID,
    request: Request,
    principal: PrincipalDep,
    body: QualityAssessRequest | None = None,
) -> QualityAssessResponse:
    """Assess document quality on ``original`` or existing ``warped`` image (API-11)."""
    req_body = body or QualityAssessRequest()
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
        if req_body.target == "original":
            img_path = resolve_confined_path(session.uploads_dir, image.filename)
            if not img_path.is_file():
                raise NotFoundError(
                    message="Stored image file is missing.",
                    code="image_not_found",
                )
        else:
            cache_dir = _image_cache_dir(session.work_dir, image_id)
            img_path = resolve_confined_path(cache_dir, _WARPED_FILE)
            if not image.has_warped or not img_path.is_file():
                raise UnprocessableEntityError(
                    message=(
                        "Warped image is not available for quality assessment. "
                        "Run Scan document first or request target='original'."
                    ),
                    code="warped_image_unavailable",
                )

        def _mark_transferred() -> None:
            nonlocal lease_transferred
            lease_transferred = True

        def _run_quality() -> QualityAssessResponse:
            try:
                bgr = _load_bgr_image(img_path)
            except ValueError as exc:
                raise UnprocessableEntityError(
                    message="Stored image could not be decoded for quality assessment.",
                    code="invalid_image_state",
                ) from exc
            try:
                report = assess_document_quality(
                    bgr,
                    color_order="BGR",
                    target=req_body.target,
                )
            except ValueError as exc:
                raise UnprocessableEntityError(
                    message="Image state is unsupported for quality assessment.",
                    code="invalid_image_state",
                ) from exc
            return _serialize_report(report, req_body.target)

        return await _run_thread_holding_lease(
            _run_quality,
            manager=manager,
            session_id=session_id,
            detached_tasks=request.app.state.detached_thread_tasks,
            on_lease_transferred=_mark_transferred,
            timeout_seconds=settings.request_timeout_seconds,
            timeout_message="Quality assessment exceeded the request timeout.",
        )
    finally:
        if not lease_transferred:
            await manager.release_operation(session_id)
