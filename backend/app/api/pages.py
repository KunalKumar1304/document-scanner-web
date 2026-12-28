"""Multi-page document stack endpoints (SRS v1.3 API-18, F64–F70)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings
from app.core.security import AuthPrincipal, get_current_principal
from app.detection import get_active_detector
from app.models.schemas import (
    PageResponse,
    PagesAddRequest,
    PagesListResponse,
    PagesRemoveRequest,
    PagesReorderRequest,
    PagesReplaceRequest,
    PagesRotateRequest,
    PagesUpdateRequest,
    PagesUpdateResponse,
)
from app.services.session_manager import SessionManager

router = APIRouter(prefix="/sessions", tags=["Pages"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]


def _to_page_responses(
    snapshots: list[dict[str, Any]],
    *,
    session_id: UUID,
    api_v1_prefix: str,
    is_provisional: bool,
) -> list[PageResponse]:
    items: list[PageResponse] = []
    for snap in snapshots:
        image_id = snap["image_id"]
        rotation_deg = snap["rotation_deg"]
        state_revision = snap["state_revision"]
        thumbnail_url = (
            f"{api_v1_prefix}/sessions/{session_id}/images/{image_id}"
            f"?variant=thumbnail&rot={rotation_deg}&rev={state_revision}"
        )
        items.append(
            PageResponse(
                page_id=snap["page_id"],
                image_id=image_id,
                order_index=snap["order_index"],
                rotation_deg=rotation_deg,
                width=snap["width"],
                height=snap["height"],
                warped_width=snap["warped_width"],
                warped_height=snap["warped_height"],
                has_warped=snap["has_warped"],
                has_enhanced=snap["has_enhanced"],
                auto_detected=snap["auto_detected"],
                auto_detected_corners=snap["auto_detected_corners"],
                manual_corners=snap["manual_corners"],
                detection_confidence=snap["detection_confidence"],
                is_clipped=snap["is_clipped"],
                needs_manual_review=snap["needs_manual_review"],
                is_provisional=is_provisional,
                state_revision=state_revision,
                active_batch_id=snap["active_batch_id"],
                thumbnail_url=thumbnail_url,
                created_at=snap["created_at"],
                updated_at=snap["updated_at"],
            )
        )
    return items


@router.get(
    "/{session_id}/pages",
    response_model=PagesListResponse,
)
async def get_pages(
    session_id: UUID,
    request: Request,
    principal: PrincipalDep,
) -> PagesListResponse:
    """Return the ordered multi-page stack and joined metadata (API-18)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    ) as session:
        snapshots = await manager.get_pages_snapshot(session)

    detector = get_active_detector(working_max_dim=settings.detection_working_max_dim)
    is_provisional = bool(getattr(detector, "is_provisional", True))
    pages = _to_page_responses(
        snapshots,
        session_id=session_id,
        api_v1_prefix=settings.api_v1_prefix,
        is_provisional=is_provisional,
    )
    return PagesListResponse(
        pages=pages,
        total_pages=len(pages),
        max_pages=settings.max_pages_per_document,
    )


@router.put(
    "/{session_id}/pages",
    response_model=PagesUpdateResponse,
)
async def update_pages(
    session_id: UUID,
    body: PagesUpdateRequest,
    request: Request,
    principal: PrincipalDep,
) -> PagesUpdateResponse:
    """Apply an atomic add/remove/reorder/replace/rotate operation (API-18)."""
    settings: Settings = request.app.state.settings
    manager: SessionManager = request.app.state.session_manager

    async with manager.use_session(
        session_id,
        owner_subject=principal.subject,
        is_operator=(principal.role == "operator"),
    ) as session:
        if isinstance(body, PagesAddRequest):
            snapshots = await manager.apply_page_action(
                session,
                action="add",
                image_ids=body.image_ids,
                insert_index=body.insert_index,
            )
        elif isinstance(body, PagesRemoveRequest):
            snapshots = await manager.apply_page_action(
                session,
                action="remove",
                page_ids=body.page_ids,
            )
        elif isinstance(body, PagesReorderRequest):
            snapshots = await manager.apply_page_action(
                session,
                action="reorder",
                page_order=body.page_order,
            )
        elif isinstance(body, PagesReplaceRequest):
            snapshots = await manager.apply_page_action(
                session,
                action="replace",
                page_id=body.page_id,
                image_id=body.image_id,
                preserve_rotation=body.preserve_rotation,
            )
        elif isinstance(body, PagesRotateRequest):
            snapshots = await manager.apply_page_action(
                session,
                action="rotate",
                page_ids=body.page_ids,
                delta_deg=body.delta_deg,
            )
        else:  # pragma: no cover - exhaustive discriminated union
            raise AssertionError(f"Unexpected page action payload: {type(body)!r}")

    detector = get_active_detector(working_max_dim=settings.detection_working_max_dim)
    is_provisional = bool(getattr(detector, "is_provisional", True))
    pages = _to_page_responses(
        snapshots,
        session_id=session_id,
        api_v1_prefix=settings.api_v1_prefix,
        is_provisional=is_provisional,
    )
    return PagesUpdateResponse(pages=pages, total_pages=len(pages))
