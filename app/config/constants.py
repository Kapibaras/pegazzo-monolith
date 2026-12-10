from typing import ClassVar


class DocumentConfig:
    """Document-related configuration constants."""

    EXPIRING_SOON_DAYS = 30
    MAX_FILE_BYTES = 15 * 1024 * 1024
    PRESIGNED_URL_EXPIRES_SECONDS = 3600
    ANALYSIS_RETENTION_HOURS = 24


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
