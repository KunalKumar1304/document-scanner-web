"""Document scanning and perspective correction package (F23–F25, F28, F30–F31)."""

from app.scanner.homography import (
    HomographyError,
    WarpResult,
    apply_margin_trim,
    compute_four_point_homography,
    estimate_target_dimensions,
    warp_document_full_res,
)
from app.scanner.service import (
    build_preview_image,
    encode_lossless_png,
    encode_preview_jpeg,
    scan_from_original,
)

__all__ = [
    "HomographyError",
    "WarpResult",
    "apply_margin_trim",
    "build_preview_image",
    "compute_four_point_homography",
    "encode_lossless_png",
    "encode_preview_jpeg",
    "estimate_target_dimensions",
    "scan_from_original",
    "warp_document_full_res",
]
