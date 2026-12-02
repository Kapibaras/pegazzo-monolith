class ProviderUnavailableError(Exception):
    """The provider is temporarily unavailable; retryable."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class ExtractionError(Exception):
    """The document cannot be extracted; not retryable."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class InputTooLargeError(ExtractionError):
    """The files of one analysis are too large for one inline request."""
