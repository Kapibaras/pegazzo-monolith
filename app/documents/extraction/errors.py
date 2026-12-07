from enum import StrEnum


class ProviderErrorClass(StrEnum):
    """How a provider failure is handled: retried, alerted, or returned to the user as a rejection."""

    TRANSIENT = "transient"
    QUOTA_OR_BILLING = "quota_or_billing"
    CONFIGURATION = "configuration"
    INPUT = "input"
    CONTENT_BLOCKED = "content_blocked"
    OUTPUT_LIMIT = "output_limit"


class ProviderUnavailableError(Exception):
    """The provider is temporarily unavailable; retryable."""

    error_class = ProviderErrorClass.TRANSIENT

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        retry_after: float | None = None,
        provider_status: str | None = None,
        provider_reason: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.provider_status = provider_status
        self.provider_reason = provider_reason
        self.input_tokens = 0
        self.output_tokens = 0


class ExtractionError(Exception):
    """The document cannot be extracted; not retryable."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_class: ProviderErrorClass = ProviderErrorClass.INPUT,
        provider_status: str | None = None,
        provider_reason: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.error_class = error_class
        self.provider_status = provider_status
        self.provider_reason = provider_reason
        self.input_tokens = 0
        self.output_tokens = 0


class InputTooLargeError(ExtractionError):
    """The files of one analysis are too large for one inline request."""
