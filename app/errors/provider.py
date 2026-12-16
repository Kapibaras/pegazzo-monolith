from enum import StrEnum


class ProviderErrorClass(StrEnum):
    """How a provider failure is handled: retried, alerted, or returned to the user as a rejection."""

    TRANSIENT = "transient"
    QUOTA_OR_BILLING = "quota_or_billing"
    CONFIGURATION = "configuration"
    INPUT = "input"
    CONTENT_BLOCKED = "content_blocked"
    OUTPUT_LIMIT = "output_limit"
    CIRCUIT_OPEN = "circuit_open"


class CallOutcome(StrEnum):
    """How one provider call ended when it is not one of the ``ProviderErrorClass`` values."""

    OK = "ok"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    MALFORMED_OUTPUT = "malformed_output"


class ProviderUnavailableError(Exception):
    """The provider is temporarily unavailable; retryable. ``call_outcome`` names how the call ended, when known."""

    error_class = ProviderErrorClass.TRANSIENT

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        retry_after: float | None = None,
        provider_status: str | None = None,
        provider_reason: str | None = None,
        call_outcome: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.provider_status = provider_status
        self.provider_reason = provider_reason
        self.call_outcome = call_outcome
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
        self.call_outcome: str | None = None
        self.input_tokens = 0
        self.output_tokens = 0


class InputTooLargeError(ExtractionError):
    """The files of one analysis are too large for one inline request."""
