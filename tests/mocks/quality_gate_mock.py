from app.documents.quality import QualityResult


class PassThroughQualityGateMock:
    """Quality gate double that accepts every file unchanged."""

    def check(self, data: bytes, _content_type: str, _declared_type: str) -> QualityResult:
        """Return the same bytes and no reasons."""
        return QualityResult(data=data)
