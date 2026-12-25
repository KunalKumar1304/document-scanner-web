"""D4 approved RGB/RGBA image conversion policy with full provenance metadata.

Policy:
  - RGB: preserve unchanged.
  - Fully opaque RGBA (all alpha == 255): drop alpha channel preserving RGB values exactly.
  - Transparent RGBA (any alpha < 255): composite onto a white (255, 255, 255) background.
  - Unsupported image modes / channel counts: reject with a structured EvaluationError.

Never modifies input arrays or source dataset files.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

from evaluation.contracts import (
    ContractValidationError,
    ErrorCategory,
    ErrorRecoverability,
    EvaluationError,
)


@dataclass(frozen=True)
class ImageConversionMetadata:
    """Structured provenance for one D4 image conversion operation."""

    original_mode: str
    original_channels: int
    alpha_condition: str
    conversion_operation: str
    resulting_mode: str
    resulting_channels: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_mode": self.original_mode,
            "original_channels": self.original_channels,
            "alpha_condition": self.alpha_condition,
            "conversion_operation": self.conversion_operation,
            "resulting_mode": self.resulting_mode,
            "resulting_channels": self.resulting_channels,
        }


@dataclass(frozen=True)
class ImageConversionResult:
    """Non-mutating conversion result holding the resulting RGB uint8 array and metadata."""

    image_rgb: np.ndarray
    metadata: ImageConversionMetadata


def _unsupported_mode_error(mode: str, detail: str) -> ContractValidationError:
    return ContractValidationError(
        [
            EvaluationError(
                category=ErrorCategory.PREPROCESSING,
                code="UNSUPPORTED_IMAGE_MODE_FOR_CONVERSION",
                message=f"Unsupported image format for D4 conversion ({mode!r}): {detail}",
                recoverability=ErrorRecoverability.RECOVERABLE_SAMPLE_LEVEL,
                context={"original_mode": mode},
            )
        ]
    )


def convert_image_d4(image: Image.Image | np.ndarray) -> ImageConversionResult:
    """Apply the approved D4 RGB/RGBA policy without mutating the source image."""
    if isinstance(image, Image.Image):
        mode = str(image.mode)
        if mode == "RGB":
            arr = np.array(image, dtype=np.uint8, copy=True)
            return ImageConversionResult(
                image_rgb=arr,
                metadata=ImageConversionMetadata(
                    original_mode="RGB",
                    original_channels=3,
                    alpha_condition="not_applicable",
                    conversion_operation="identity_rgb_preserved",
                    resulting_mode="RGB",
                    resulting_channels=3,
                ),
            )
        if mode == "RGBA":
            rgba = np.array(image, dtype=np.uint8, copy=True)
            return _convert_rgba_array(rgba, original_mode="RGBA")
        raise _unsupported_mode_error(mode, "Only RGB and RGBA modes are permitted.")

    if isinstance(image, np.ndarray):
        if image.ndim != 3:
            raise _unsupported_mode_error(
                f"ndarray_ndim_{image.ndim}",
                f"Expected 3D (H, W, C) array, got shape {image.shape}.",
            )
        if image.dtype != np.uint8:
            raise _unsupported_mode_error(
                f"ndarray_dtype_{image.dtype}",
                f"Expected uint8 array, got dtype {image.dtype}.",
            )
        ch = int(image.shape[2])
        if ch == 3:
            return ImageConversionResult(
                image_rgb=image.copy(),
                metadata=ImageConversionMetadata(
                    original_mode="RGB",
                    original_channels=3,
                    alpha_condition="not_applicable",
                    conversion_operation="identity_rgb_preserved",
                    resulting_mode="RGB",
                    resulting_channels=3,
                ),
            )
        if ch == 4:
            return _convert_rgba_array(image.copy(), original_mode="RGBA")
        raise _unsupported_mode_error(
            f"ndarray_channels_{ch}",
            f"Expected 3 (RGB) or 4 (RGBA) channels, got {ch}.",
        )

    raise _unsupported_mode_error(
        type(image).__name__,
        "Expected PIL.Image.Image or numpy.ndarray.",
    )


def _convert_rgba_array(rgba: np.ndarray, *, original_mode: str) -> ImageConversionResult:
    rgb = rgba[:, :, :3]
    alpha = rgba[:, :, 3]

    if bool(np.all(alpha == 255)):
        return ImageConversionResult(
            image_rgb=rgb.copy(),
            metadata=ImageConversionMetadata(
                original_mode=original_mode,
                original_channels=4,
                alpha_condition="all_opaque",
                conversion_operation="drop_opaque_alpha",
                resulting_mode="RGB",
                resulting_channels=3,
            ),
        )

    # Composite onto white (255, 255, 255) background in float64 for clean rounding.
    a = alpha.astype(np.float64)[:, :, None] / 255.0
    comp = rgb.astype(np.float64) * a + 255.0 * (1.0 - a)
    comp_u8 = np.clip(np.rint(comp), 0, 255).astype(np.uint8)
    return ImageConversionResult(
        image_rgb=comp_u8,
        metadata=ImageConversionMetadata(
            original_mode=original_mode,
            original_channels=4,
            alpha_condition="has_transparency",
            conversion_operation="composite_white_background",
            resulting_mode="RGB",
            resulting_channels=3,
        ),
    )
