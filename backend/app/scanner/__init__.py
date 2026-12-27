"""Document scanning and perspective correction package (F23–F31, F52–F54)."""

from app.scanner.homography import (
    ROTATION_MAX_DEG_EXCLUSIVE,
    ROTATION_MIN_DEG,
    VALID_ASPECT_MODES,
    AspectMode,
    HomographyError,
    WarpResult,
    apply_margin_trim,
    apply_rotation,
    compute_four_point_homography,
    estimate_residual_skew_deg,
    estimate_target_dimensions,
    validate_rotation_deg,
    warp_document_full_res,
)
from app.scanner.service import (
    build_preview_image,
    encode_lossless_png,
    encode_preview_jpeg,
    scan_from_original,
)

__all__ = [
    "ROTATION_MAX_DEG_EXCLUSIVE",
    "ROTATION_MIN_DEG",
    "VALID_ASPECT_MODES",
    "AspectMode",
    "HomographyError",
    "WarpResult",
    "apply_margin_trim",
    "apply_rotation",
    "build_preview_image",
    "compute_four_point_homography",
    "encode_lossless_png",
    "encode_preview_jpeg",
    "estimate_residual_skew_deg",
    "estimate_target_dimensions",
    "scan_from_original",
    "validate_rotation_deg",
    "warp_document_full_res",
]
