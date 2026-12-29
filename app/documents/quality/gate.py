import time
from contextlib import closing
from typing import Any

from PIL import Image, UnidentifiedImageError
from pypdfium2 import PdfiumError

from app.config.constants import QualityConfig
from app.documents.extraction.errors import ExtractionError
from app.documents.quality import QualityResult
from app.documents.quality.image import UnreadableFileError, decode, encode_jpeg
from app.documents.quality.metrics import measure, reasons_for
from app.documents.quality.orientation import upright
from app.documents.quality.pdf import selected_pages
from app.enum.document import DocumentErrorReason
from app.utils.logging_config import logger

PDF_MIME_TYPE = "application/pdf"
JPEG_MIME_TYPE = "image/jpeg"
BAD_INPUT_ERRORS = (
    UnreadableFileError,
    UnidentifiedImageError,
    Image.DecompressionBombError,
    OSError,
    SyntaxError,
    ExtractionError,
    PdfiumError,
)


def format_class(declared_type: str) -> str:
    """Return ``card`` for the card-sized document types, else ``page``."""
    return "card" if declared_type in QualityConfig.CARD_TYPES else "page"


class DocumentQualityGate:
    """Permissive quality gate: rejects only clearly unusable files and turns photos upright.

    Corrupt files, files over the pixel or page caps, images without text-like content, near-black images and strongly
    blurred images are rejected. Glare, motion blur, brightness, resolution and rotation are only measured for the log.
    An unexpected error lets the file through unchanged (the extraction validation still protects).
    """

    def check(self, data: bytes, content_type: str, declared_type: str) -> QualityResult:
        """Check one file; return the bytes to send (normalized for rotated photos) or every rejection reason."""
        started = time.monotonic()
        format_name = format_class(declared_type)
        metrics: dict[str, Any] = {"class": format_name}
        try:
            if content_type == PDF_MIME_TYPE:
                result = self._check_pdf(data, declared_type, format_name, metrics)
            else:
                result = self._check_image(data, format_name, metrics)
        except BAD_INPUT_ERRORS as ex:
            metrics["error"] = type(ex).__name__
            result = QualityResult(data=data, reasons=[DocumentErrorReason.UNREADABLE.value])
        except Exception:  # noqa: BLE001, RUF100
            logger.exception("Quality gate failed unexpectedly; the file is sent unchanged")
            metrics["error"] = "unexpected"
            result = QualityResult(data=data)
        metrics["ms"] = int((time.monotonic() - started) * 1000)
        return QualityResult(data=result.data, reasons=result.reasons, mime_type=result.mime_type, metrics=metrics)

    @staticmethod
    def _check_image(data: bytes, format_name: str, metrics: dict[str, Any]) -> QualityResult:
        image, exif_rotated = decode(data)
        measured = measure(image)
        metrics.update(measured.to_dict())
        reasons = reasons_for(measured, QualityConfig.THRESHOLDS[format_name])
        if reasons:
            return QualityResult(data=data, reasons=reasons)
        turned, angle, confidence = upright(image)
        metrics.update(exif_rotated=exif_rotated, angle=angle, angle_confidence=round(confidence, 3))
        metrics["rotated"] = turned is not image
        if not exif_rotated and turned is image:
            return QualityResult(data=data)
        return QualityResult(data=encode_jpeg(turned), mime_type=JPEG_MIME_TYPE)

    @staticmethod
    def _check_pdf(data: bytes, declared_type: str, format_name: str, metrics: dict[str, Any]) -> QualityResult:
        pages = []
        metrics["pages"] = pages
        with closing(selected_pages(data, declared_type)) as pages_iter:
            for page in pages_iter:
                measured = measure(page.image)
                pages.append({"page": page.index, **measured.to_dict()})
                reasons = reasons_for(measured, QualityConfig.THRESHOLDS[format_name])
                if reasons:
                    return QualityResult(data=data, reasons=reasons)
        return QualityResult(data=data)
