import os

from app.utils.logging_config import logger

from .constants import AnalysisConfig, ExtractionConfig
from .variables import AI, ENVIRONMENT, UPLOADS


def validate_ai_settings() -> None:
    """Fail fast on a missing key (outside LOCAL) or inconsistent limits. Never includes the key in errors."""
    if ENVIRONMENT != "LOCAL" and not AI.GOOGLE_API_KEY:
        raise ValueError("GOOGLE_API_KEY environment variable is required")
    if AI.GEMINI_TIMEOUT_SECONDS < ExtractionConfig.MIN_ATTEMPT_SECONDS:
        raise ValueError(
            f"GEMINI_TIMEOUT_SECONDS must be >= {ExtractionConfig.MIN_ATTEMPT_SECONDS} "
            f"(the provider minimum deadline, got {AI.GEMINI_TIMEOUT_SECONDS})",
        )
    if AI.RETRY_BUDGET_SECONDS < AI.GEMINI_TIMEOUT_SECONDS:
        raise ValueError(
            f"AI_RETRY_BUDGET_SECONDS ({AI.RETRY_BUDGET_SECONDS}) must be >= "
            f"GEMINI_TIMEOUT_SECONDS ({AI.GEMINI_TIMEOUT_SECONDS})",
        )
    if AI.RETRY_BUDGET_SECONDS >= AnalysisConfig.CLAIM_STALE_SECONDS:
        raise ValueError(
            f"AI_RETRY_BUDGET_SECONDS ({AI.RETRY_BUDGET_SECONDS}) must be below the claim expiry "
            f"({AnalysisConfig.CLAIM_STALE_SECONDS})",
        )
    if AI.MAX_CONCURRENT_CALLS <= 0:
        raise ValueError(f"AI_MAX_CONCURRENT_CALLS must be > 0 (got {AI.MAX_CONCURRENT_CALLS})")
    if AI.MAX_ANALYSIS_RUNS <= 0:
        raise ValueError(f"AI_MAX_ANALYSIS_RUNS must be > 0 (got {AI.MAX_ANALYSIS_RUNS})")


def validate_upload_settings() -> None:
    """Fail fast on non-positive upload limits; warn while the document limit comes from ``AI_MAX_DOCUMENT_BYTES``."""
    for name, value in (
        ("UPLOAD_MAX_DOCUMENT_BYTES", UPLOADS.MAX_DOCUMENT_BYTES),
        ("UPLOAD_MAX_IMAGE_BYTES", UPLOADS.MAX_IMAGE_BYTES),
    ):
        if value <= 0:
            raise ValueError(f"{name} must be > 0 (got {value})")
    if not os.getenv("UPLOAD_MAX_DOCUMENT_BYTES") and os.getenv("AI_MAX_DOCUMENT_BYTES"):
        logger.warning("AI_MAX_DOCUMENT_BYTES is deprecated; rename it to UPLOAD_MAX_DOCUMENT_BYTES")
