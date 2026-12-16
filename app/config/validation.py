from .constants import AnalysisConfig, ExtractionConfig, StorageConfig
from .variables import AI, ENVIRONMENT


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
    longest_run = AI.RETRY_BUDGET_SECONDS + StorageConfig.READ_TIMEOUT_SECONDS
    if longest_run >= AnalysisConfig.CLAIM_STALE_SECONDS:
        raise ValueError(
            f"AI_RETRY_BUDGET_SECONDS ({AI.RETRY_BUDGET_SECONDS}) plus the storage read timeout "
            f"({StorageConfig.READ_TIMEOUT_SECONDS}) must be below the claim expiry ({AnalysisConfig.CLAIM_STALE_SECONDS})",
        )
    if AI.MAX_DOCUMENT_BYTES <= 0:
        raise ValueError(f"AI_MAX_DOCUMENT_BYTES must be > 0 (got {AI.MAX_DOCUMENT_BYTES})")
    if AI.MAX_CONCURRENT_CALLS <= 0:
        raise ValueError(f"AI_MAX_CONCURRENT_CALLS must be > 0 (got {AI.MAX_CONCURRENT_CALLS})")
    if AI.MAX_ANALYSIS_RUNS <= 0:
        raise ValueError(f"AI_MAX_ANALYSIS_RUNS must be > 0 (got {AI.MAX_ANALYSIS_RUNS})")
