"""Provisional classical V1 document detector (non-Sobel/Canny, CPU-first, ARCH-01).

IMPORTANT (BLK-P6-01): This detector is a PROVISIONAL V1 baseline created under
Option A so the end-to-end scanning pipeline can be built and tested against
synthetic fixtures. It is NOT a benchmark-selected production winner and MUST
NOT be claimed as final until Phase 3 real-dataset evidence (or an explicit
governance waiver) clears detector lock-in.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from app.detection.base import BaseDocumentDetector, DetectionResult
from app.detection.geometry import (
    CornerTuple,
    build_fallback_quad,
    clamp_corners,
    order_corners_tl_tr_br_bl,
    polygon_area,
    scale_corners,
    validate_quad_points,
)


def _to_grayscale(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    if image.ndim == 3 and image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    if image.ndim == 3 and image.shape[2] == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    raise ValueError(f"Unsupported image shape for detection: {image.shape}")


def _resize_for_working(
    image: np.ndarray,
    max_dim: int,
) -> tuple[np.ndarray, float, float]:
    h, w = image.shape[:2]
    long_edge = max(h, w)
    if long_edge <= max_dim:
        return image, 1.0, 1.0
    scale = float(max_dim) / float(long_edge)
    new_w = max(2, int(round(w * scale)))
    new_h = max(2, int(round(h * scale)))
    resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
    return resized, float(w) / float(new_w), float(h) / float(new_h)


def _build_segmentation_masks(gray: np.ndarray) -> list[np.ndarray]:
    """Generate foreground candidate masks using non-Sobel/Canny segmentation.

    Uses Otsu global thresholding, inverse Otsu (for dark pages on light desks),
    and adaptive Gaussian thresholding followed by morphological sealing.
    """
    h, w = gray.shape[:2]
    blur_k = max(3, (min(h, w) // 160) | 1)
    blur_k = min(blur_k, 11)
    blurred = cv2.GaussianBlur(gray, (blur_k, blur_k), 0)

    # Reject completely flat/constant images early.
    if float(np.std(blurred)) < 2.0:
        return []

    morph_k = max(5, (min(h, w) // 90) | 1)
    morph_k = min(morph_k, 21)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (morph_k, morph_k))
    open_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))

    _, otsu_light = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu_dark = cv2.bitwise_not(otsu_light)

    block_size = max(11, (min(h, w) // 18) | 1)
    block_size = min(block_size, 51)
    adapt = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        block_size,
        7,
    )

    masks: list[np.ndarray] = []
    for raw in (otsu_light, otsu_dark, adapt):
        cleaned = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, kernel, iterations=2)
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, open_kernel, iterations=1)
        masks.append(cleaned)
    return masks


def _extract_quad_from_contour(contour: np.ndarray) -> CornerTuple | None:
    """Extract an ordered 4-corner quad via convex hull and approxPolyDP."""
    hull = cv2.convexHull(contour)
    peri = cv2.arcLength(hull, True)
    if peri <= 0.0:
        return None

    for eps_factor in (0.015, 0.02, 0.03, 0.04, 0.05, 0.07):
        approx = cv2.approxPolyDP(hull, eps_factor * peri, True)
        if len(approx) == 4:
            pts = approx.reshape(4, 2).tolist()
            try:
                ordered = order_corners_tl_tr_br_bl(pts)
            except ValueError:
                continue
            ok, _ = validate_quad_points(ordered, min_area=100.0)
            if ok:
                return ordered

    # Fallback: minimum-area bounding rectangle of the convex hull.
    rect = cv2.minAreaRect(hull)
    box = cv2.boxPoints(rect)
    try:
        ordered = order_corners_tl_tr_br_bl(box)
    except ValueError:
        return None
    ok, _ = validate_quad_points(ordered, min_area=100.0)
    return ordered if ok else None


def _score_candidate(
    quad: CornerTuple,
    contour_area: float,
    gray: np.ndarray,
    img_area: float,
) -> float:
    """Compute a bounded heuristic [0.0, 1.0] score (portrait/landscape neutral).

    NOTE: This is a minimal V1 scalar heuristic required by F10/F22 contracts.
    Calibrated confidence scoring (F20) is deferred to Phase 7.
    """
    q_area = polygon_area(quad)
    area_ratio = q_area / max(img_area, 1.0)
    if area_ratio < 0.08 or area_ratio > 0.98:
        return 0.0

    # Solidity / rectangularity parity across portrait and landscape shapes (F13/F14).
    rectangularity = min(contour_area / max(q_area, 1.0), 1.0)
    if rectangularity < 0.65:
        return 0.0

    # Corner-angle sanity (favor plausible perspective quads over slivers).
    min_cos_penalty = 1.0
    for i in range(4):
        p_prev = quad[(i - 1) % 4]
        p_curr = quad[i]
        p_next = quad[(i + 1) % 4]
        v1 = (p_prev[0] - p_curr[0], p_prev[1] - p_curr[1])
        v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
        norm = math.hypot(*v1) * math.hypot(*v2)
        if norm <= 1e-6:
            return 0.0
        cos_theta = abs((v1[0] * v2[0] + v1[1] * v2[1]) / norm)
        if cos_theta > 0.85:
            return 0.0
        min_cos_penalty = min(min_cos_penalty, 1.0 - cos_theta)

    # Interior vs exterior luminance contrast.
    mask = np.zeros(gray.shape[:2], dtype=np.uint8)
    pts_i32 = np.round(np.array(quad, dtype=np.float64)).astype(np.int32)
    cv2.fillConvexPoly(mask, pts_i32, 255)
    interior = gray[mask == 255]
    exterior = gray[mask == 0]
    if interior.size == 0 or exterior.size == 0:
        return 0.0
    contrast_norm = min(
        abs(float(np.mean(interior)) - float(np.mean(exterior))) / 80.0, 1.0
    )

    # Area contribution peaks broadly across 20%..85% of the frame.
    area_score = (
        min(area_ratio / 0.35, 1.0)
        if area_ratio <= 0.85
        else max(0.0, (0.98 - area_ratio) / 0.13)
    )

    score = (
        0.35 * area_score
        + 0.30 * rectangularity
        + 0.25 * contrast_norm
        + 0.10 * min_cos_penalty
    )
    return float(max(0.0, min(1.0, score)))


class ProvisionalClassicalV1Detector(BaseDocumentDetector):
    """Provisional segmentation + morphology + contour/hull classical detector."""

    def __init__(
        self,
        *,
        working_max_dim: int = 1024,
        min_confidence: float = 0.45,
        fallback_inset_ratio: float = 0.05,
    ) -> None:
        self._working_max_dim = max(128, int(working_max_dim))
        self._min_confidence = float(min_confidence)
        self._fallback_inset_ratio = float(fallback_inset_ratio)

    @property
    def pipeline_id(self) -> str:
        return "provisional_classical_seg_contour_v1"

    @property
    def pipeline_version(self) -> str:
        return "0.1.0-provisional"

    @property
    def is_provisional(self) -> bool:
        return True

    def detect(self, image_bgr: np.ndarray) -> DetectionResult:
        if (
            image_bgr is None
            or not isinstance(image_bgr, np.ndarray)
            or image_bgr.size == 0
        ):
            raise ValueError("Input image must be a non-empty NumPy array.")
        if image_bgr.ndim not in (2, 3):
            raise ValueError(f"Unsupported image dimensions: {image_bgr.ndim}")

        full_h, full_w = image_bgr.shape[:2]
        if full_h < 16 or full_w < 16:
            return self._fallback(full_w, full_h, "image_too_small")

        try:
            working, scale_x, scale_y = _resize_for_working(
                image_bgr, self._working_max_dim
            )
            gray = _to_grayscale(working)
            masks = _build_segmentation_masks(gray)
            if not masks:
                return self._fallback(full_w, full_h, "low_variance_image")

            work_h, work_w = gray.shape[:2]
            img_area = float(work_h * work_w)

            best_quad: CornerTuple | None = None
            best_score = 0.0

            for mask in masks:
                contours, _ = cv2.findContours(
                    mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                )
                for contour in contours:
                    c_area = float(cv2.contourArea(contour))
                    if c_area < 0.08 * img_area or c_area > 0.96 * img_area:
                        continue
                    quad = _extract_quad_from_contour(contour)
                    if quad is None:
                        continue
                    score = _score_candidate(quad, c_area, gray, img_area)
                    if score > best_score:
                        best_score = score
                        best_quad = quad

            if best_quad is None or best_score < self._min_confidence:
                return self._fallback(
                    full_w,
                    full_h,
                    "no_document_above_threshold",
                    confidence=round(best_score, 4),
                )

            full_quad = clamp_corners(
                scale_corners(best_quad, scale_x, scale_y), full_w, full_h
            )
            full_quad = order_corners_tl_tr_br_bl(full_quad)
            ok, reason = validate_quad_points(full_quad, min_area=100.0)
            if not ok:
                return self._fallback(full_w, full_h, reason or "invalid_scaled_quad")

            return DetectionResult(
                corners=full_quad,
                confidence=round(best_score, 4),
                auto_detected=True,
                is_clipped=False,
                pipeline_id=self.pipeline_id,
                pipeline_version=self.pipeline_version,
                is_provisional=True,
                failure_reason=None,
            )
        except Exception:
            return self._fallback(full_w, full_h, "detection_internal_fallback")

    def _fallback(
        self,
        width: int,
        height: int,
        reason: str,
        *,
        confidence: float = 0.0,
    ) -> DetectionResult:
        return DetectionResult(
            corners=build_fallback_quad(
                width, height, inset_ratio=self._fallback_inset_ratio
            ),
            confidence=confidence,
            auto_detected=False,
            is_clipped=False,
            pipeline_id=self.pipeline_id,
            pipeline_version=self.pipeline_version,
            is_provisional=True,
            failure_reason=reason,
        )


def get_active_detector(
    *,
    working_max_dim: int = 1024,
) -> BaseDocumentDetector:
    """Return the active classical detector instance.

    Currently returns the provisional V1 baseline pending BLK-P6-01 resolution.
    """
    return ProvisionalClassicalV1Detector(working_max_dim=working_max_dim)
