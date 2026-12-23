import os

from dotenv import load_dotenv

load_dotenv(encoding="utf-8")

ENVIRONMENT = os.getenv("ENVIRONMENT", "LOCAL").upper()
DEBUG = os.getenv("DEBUG", "false").lower() == "true"


def _require_env(key: str, fallback: str | None = None) -> str:
    value = os.getenv(key)
    if value:
        return value
    if ENVIRONMENT == "LOCAL" and fallback is not None:
        return fallback
    raise ValueError(f"{key} environment variable is required")


def _int_env(*keys: str, default: int) -> int:
    for key in keys:
        raw = os.getenv(key)
        if raw:
            try:
                return int(raw)
            except ValueError:
                raise ValueError(f"{key} must be an integer (got {raw!r})") from None
    return default


DATABASE_URL = _require_env("DATABASE_URL", "sqlite:///./dev.db")
CORS_ORIGINS: list[str] = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]


DOCS_USER: str = os.getenv("DOCS_USER", "")
DOCS_PASSWORD: str = os.getenv("DOCS_PASSWORD", "")


class R2:
    """Cloudflare R2 object storage configuration.

    Uses os.getenv instead of _require_env so that services which never
    touch R2 (e.g. Celery beat) can start without these variables.
    Actual validation happens at the point of use (R2 storage client).
    """

    ACCOUNT_ID: str = os.getenv("R2_ACCOUNT_ID", "")
    ACCESS_KEY_ID: str = os.getenv("R2_ACCESS_KEY_ID", "")
    SECRET_ACCESS_KEY: str = os.getenv("R2_SECRET_ACCESS_KEY", "")
    ENDPOINT: str = os.getenv("R2_ENDPOINT", "")
    DOCUMENTS_BUCKET: str = os.getenv("R2_DOCUMENTS_BUCKET", "pegazzo-documents")
    IMAGES_BUCKET: str = os.getenv("R2_IMAGES_BUCKET", "pegazzo-images")
    PUBLIC_URL: str = os.getenv("R2_PUBLIC_URL", "")


class UPLOADS:
    """Upload size limits shared by the upload URLs, the confirmation checks and the extraction service."""

    MAX_DOCUMENT_BYTES: int = _int_env("UPLOAD_MAX_DOCUMENT_BYTES", "AI_MAX_DOCUMENT_BYTES", default=15728640)
    MAX_IMAGE_BYTES: int = _int_env("UPLOAD_MAX_IMAGE_BYTES", default=10485760)


class CELERY:
    """Celery task queue configuration."""

    BROKER_URL: str = _require_env("CELERY_BROKER_URL", "redis://localhost:6379/0")
    RESULT_BACKEND: str = _require_env("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
    TASK_ALWAYS_EAGER: bool = os.getenv("CELERY_TASK_ALWAYS_EAGER", "false").lower() == "true"
    WORKER_STUCK_TASK_MINUTES: int = int(os.getenv("WORKER_STUCK_TASK_MINUTES", "10"))


class AI:
    """AI document analysis provider (Gemini) configuration."""

    GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL") or "gemini-3.8-flash"
    GEMINI_THINKING_LEVEL: str = os.getenv("GEMINI_THINKING_LEVEL") or "low"
    GEMINI_TIMEOUT_SECONDS: float = float(os.getenv("GEMINI_TIMEOUT_SECONDS") or "30")
    RETRY_BUDGET_SECONDS: float = float(os.getenv("AI_RETRY_BUDGET_SECONDS") or "55")
    MAX_CONCURRENT_CALLS: int = int(os.getenv("AI_MAX_CONCURRENT_CALLS") or "4")
    MAX_ANALYSIS_RUNS: int = int(os.getenv("AI_MAX_ANALYSIS_RUNS") or "3")


class AUTHORIZATION:
    """Authorization configuration."""

    JWT_SECRET_KEY: str = _require_env("JWT_SECRET_KEY", "top_secret")
    JWT_ACCESS_TOKEN_EXPIRES_MIN: int = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES_MIN", "15"))
    JWT_REFRESH_TOKEN_EXPIRES_DAYS: int = int(os.getenv("JWT_REFRESH_TOKEN_EXPIRES_DAYS", "7"))
