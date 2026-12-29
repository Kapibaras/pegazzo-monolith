from dataclasses import dataclass, field
from functools import cache
from typing import Any, Protocol


@dataclass(frozen=True)
class QualityResult:
    """Outcome of the quality gate for one file: the bytes and MIME type to analyze, the rejection reasons and metrics.

    ``mime_type`` is empty when the bytes are the original file (the declared content type applies).
    """

    data: bytes
    reasons: list[str] = field(default_factory=list)
    mime_type: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def status(self) -> str:
        """Return ``rejected`` when there is any reason, else ``ok``."""
        return "rejected" if self.reasons else "ok"


class QualityGate(Protocol):
    """Checks (and may normalize) one file before it is sent to the extractor."""

    def check(self, data: bytes, content_type: str, declared_type: str) -> QualityResult:
        """Return the bytes to analyze and every reason that rejects the file (``blurry``, ``too_dark``...)."""
        ...


@cache
def get_quality_gate() -> QualityGate:
    """Return the shared quality gate (its image libraries load on first use)."""
    from app.documents.quality.gate import DocumentQualityGate

    return DocumentQualityGate()
