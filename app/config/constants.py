from typing import ClassVar


class DocumentConfig:
    """Document-related configuration constants."""

    EXPIRING_SOON_DAYS = 30
    PRESIGNED_URL_EXPIRES_SECONDS = 3600
    ANALYSIS_RETENTION_HOURS = 24


class StorageConfig:
    """R2 client timeouts and retries, so a slow or unreachable R2 never holds a request for minutes."""

    CONNECT_TIMEOUT_SECONDS = 5
    READ_TIMEOUT_SECONDS = 30
    MAX_ATTEMPTS = 3


class ExtractionConfig:
    """Gemini extraction service configuration."""

    GEMINI_PRICES = (
        ("2026-12-31", 0.75, 3.75),
        (None, 1.50, 7.50),
    )
    MAX_OUTPUT_TOKENS = 8192
    INLINE_REQUEST_MAX_BYTES = 50 * 1024 * 1024
    DEFAULT_PAGES: ClassVar[dict[str, int]] = {"first": 3}
    SUPPORTED_MIME_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png", "image/webp"})
    MIN_ATTEMPT_SECONDS = 10.0
    MAX_ATTEMPTS = 3
    RETRY_WAITS = (1.0, 2.0)
    BREAKER_OPEN_SECONDS = 300
    BREAKER_REDIS_TIMEOUT_SECONDS = 1.0


class QualityConfig:
    """Quality gate checks run before extraction: work copy, tiles, caps and the thresholds per format class.

    Every document type in ``CARD_TYPES`` uses the ``card`` thresholds, any other type the ``page`` ones.
    """

    WORK_LONG_SIDE = 1600
    TILE_PX = 64
    TEXT_TILE_STD = 18.0
    GLARE_INK_LUMINANCE = 110.0
    MAX_PIXELS: ClassVar[dict[str, int]] = {"JPEG": 100_000_000, "PNG": 16_000_000, "WEBP": 16_000_000}
    PDF_DPI = 200
    PDF_RENDER_MAX_PIXELS = 8_000_000
    ORIENTATION_MIN_CONFIDENCE = 0.85
    OUTPUT_LONG_SIDE = 4096
    JPEG_DRAFT_LONG_SIDE = 2048
    OUTPUT_JPEG_QUALITY = 95
    CARD_TYPES = frozenset({"ine", "circulation_card", "driver_license"})
    THRESHOLDS: ClassVar[dict[str, dict[str, float]]] = {
        "card": {"dark_luminance": 20.0, "min_text_tiles": 6, "blur_p90": 1.0},
        "page": {"dark_luminance": 20.0, "min_text_tiles": 6, "blur_p90": 1.0},
    }


class AnalysisConfig:
    """Synchronous document analysis endpoint configuration."""

    CLAIM_STALE_SECONDS = 120
    MAX_RELATED_ANALYSES = 10


class ValidationConfig:
    """Level-2 cross-check tolerances, to calibrate with the differences between extracted and saved values."""

    LONG_FIELD_MIN_LENGTH = 10
    LONG_FIELD_MIN_RATIO = 0.9
    SHORT_FIELD_MAX_DIFF = 1


class GuarantorConfig:
    """Guarantor-related configuration constants."""

    MAX_PER_DRIVER = 5


class InsurancePolicyConfig:
    """Insurance policy configuration constants."""

    MAX_PER_CAR = 2


class AppConfig:
    """Application configuration constants."""

    NAME = "Pegazzo Drivers API"
    VERSION = "0.0.1"
    DESCRIPTION = "API para gestión de conductores y tickets"
