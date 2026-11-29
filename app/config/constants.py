class DocumentConfig:
    """Document-related configuration constants."""

    EXPIRING_SOON_DAYS = 30
    MAX_FILE_BYTES = 15 * 1024 * 1024
    PRESIGNED_URL_EXPIRES_SECONDS = 3600
    ANALYSIS_RETENTION_HOURS = 24


class GuarantorConfig:
    """Guarantor-related configuration constants."""

    MAX_PER_DRIVER = 5


class AppConfig:
    """Application configuration constants."""

    NAME = "Pegazzo Drivers API"
    VERSION = "0.0.1"
    DESCRIPTION = "API para gestión de conductores y tickets"
