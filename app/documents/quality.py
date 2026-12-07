from dataclasses import dataclass, field
from functools import cache
from typing import Protocol


@dataclass(frozen=True)
class QualityResult:
    """Outcome of the quality gate for one file: the bytes to analyze and the rejection reasons, if any."""

    data: bytes
    reasons: list[str] = field(default_factory=list)


class QualityGate(Protocol):
    """Checks (and may normalize) one file before it is sent to the extractor."""

    def check(self, data: bytes, content_type: str, declared_type: str) -> QualityResult:
        """Return the bytes to analyze and the reasons that reject the file (``low_resolution``, ``blurry``...)."""
        ...


class PassThroughQualityGate:
    """Quality gate that accepts every file unchanged."""

    def check(self, data: bytes, _content_type: str, _declared_type: str) -> QualityResult:
        """Return the same bytes and no reasons."""
        return QualityResult(data=data)


@cache
def get_quality_gate() -> QualityGate:
    """Return the shared quality gate."""
    return PassThroughQualityGate()
