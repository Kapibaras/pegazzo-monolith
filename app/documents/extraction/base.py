from dataclasses import dataclass, field
from typing import Literal, NamedTuple, Protocol

from app.enum.document import ExpirySource

MediaResolution = Literal["low", "medium", "high"]
ThinkingLevel = Literal["minimal", "low", "medium", "high"]


class ExtractionFile(NamedTuple):
    """One file of an analysis."""

    data: bytes
    mime_type: str


@dataclass(frozen=True)
class PreparedFile:
    """A file ready to be sent. ``pages`` are the 0-based pages kept (``None`` = image or whole PDF)."""

    data: bytes
    mime_type: str
    pages: list[int] | None
    pages_sent: int


@dataclass(frozen=True)
class ExtractionOptions:
    """Per-call extraction options; ``prepared`` carries files already prepared once for every retry."""

    analysis_id: str | None = None
    attempt: int = 1
    timeout_seconds: float | None = None
    media_resolution: MediaResolution | None = None
    thinking_level: ThinkingLevel | None = None
    prepared: tuple[PreparedFile, ...] | None = None


@dataclass(frozen=True)
class ExtractionResult:
    """Raw extraction of one analysis. ``fields`` holds the values exactly as read (strings or ``None``)."""

    detected_type: str
    issuing_state: str | None
    expiry_source: ExpirySource
    fields: dict[str, str | None]
    unreadable_fields: list[str]
    model_version: str
    input_tokens: int
    output_tokens: int
    estimated_cost: float
    duration_ms: int
    pages_sent: int
    pages: list[list[int] | None] = field(default_factory=list)


class DocumentExtractor(Protocol):
    """Reads the files of one analysis and returns the detected type and the raw fields of the declared type."""

    async def extract(
        self,
        files: list[ExtractionFile],
        declared_type: str,
        options: ExtractionOptions | None = None,
    ) -> ExtractionResult:
        """Extract one document made of 1..N files (e.g. INE front and back)."""
        ...
