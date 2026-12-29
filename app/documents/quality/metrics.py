from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

from app.config.constants import QualityConfig
from app.enum.document import DocumentErrorReason


@dataclass(frozen=True)
class ImageMetrics:
    """Tile metrics of one image; ``sharpness_p90`` and ``luminance`` are None without text-like tiles."""

    text_tiles: int
    luminance: float | None
    sharpness_p90: float | None
    glare: float | None
    anisotropy: float | None
    brightness: float
    width: int
    height: int

    def to_dict(self) -> dict[str, Any]:
        """Return the metrics rounded for the log."""
        return {key: round(value, 3) if isinstance(value, float) else value for key, value in self.__dict__.items()}


def measure(image: Image.Image) -> ImageMetrics:
    """Measure an RGB image on a grayscale copy (long side ``WORK_LONG_SIDE``) split into square tiles.

    Only text-like tiles (standard deviation over ``TEXT_TILE_STD``) count. Sharpness is the p90 of each tile's
    gradient energy divided by its contrast (standard deviation); glare is the share of text tiles whose darkest
    pixels are no longer dark; anisotropy is the horizontal / vertical gradient energy ratio (motion blur).
    """
    gray = image.convert("L")
    scale = QualityConfig.WORK_LONG_SIDE / max(gray.size)
    if scale < 1:
        gray = gray.resize((round(gray.width * scale), round(gray.height * scale)), Image.Resampling.LANCZOS)
    pixels = np.asarray(gray, dtype=np.float32)
    size = QualityConfig.TILE_PX
    rows, cols = pixels.shape[0] // size, pixels.shape[1] // size
    tiles = pixels[: rows * size, : cols * size].reshape(rows, size, cols, size).swapaxes(1, 2).reshape(-1, size, size)
    deviation = tiles.std(axis=(1, 2))
    text = tiles[deviation >= QualityConfig.TEXT_TILE_STD]
    text_deviation = deviation[deviation >= QualityConfig.TEXT_TILE_STD]
    base = {"brightness": float(pixels.mean()), "width": image.width, "height": image.height}
    if not len(text):
        return ImageMetrics(0, None, None, None, None, **base)
    horizontal = np.square(np.diff(text, axis=2)).mean(axis=(1, 2))
    vertical = np.square(np.diff(text, axis=1)).mean(axis=(1, 2))
    sharpness = (horizontal + vertical) / 2 / text_deviation
    darkest = np.percentile(text.reshape(len(text), -1), 5, axis=1)
    return ImageMetrics(
        text_tiles=len(text),
        luminance=float(text.mean()),
        sharpness_p90=float(np.percentile(sharpness, 90)),
        glare=float((darkest > QualityConfig.GLARE_INK_LUMINANCE).mean()),
        anisotropy=float(max(horizontal.sum(), 1e-6) / max(vertical.sum(), 1e-6)),
        **base,
    )


def reasons_for(metrics: ImageMetrics, thresholds: dict[str, float]) -> list[str]:
    """Return the rejection reasons of *metrics*, in priority order.

    Without text-like tiles, a near-black frame (whole-image brightness under the dark threshold) is also ``too_dark``.
    """
    if metrics.text_tiles < thresholds["min_text_tiles"]:
        reasons = [DocumentErrorReason.DOCUMENT_NOT_FOUND.value]
        if metrics.brightness < thresholds["dark_luminance"]:
            reasons.append(DocumentErrorReason.TOO_DARK.value)
        return reasons
    reasons = []
    if metrics.luminance is not None and metrics.luminance < thresholds["dark_luminance"]:
        reasons.append(DocumentErrorReason.TOO_DARK.value)
    if metrics.sharpness_p90 is not None and metrics.sharpness_p90 < thresholds["blur_p90"]:
        reasons.append(DocumentErrorReason.BLURRY.value)
    return reasons
