from datetime import UTC, datetime
from uuid import UUID

from app.enum.document import AnalysisStatus
from app.models.document_analysis import DocumentAnalysis


class DocumentAnalysisRepositoryMock:
    """In-memory mock of DocumentAnalysisRepository."""

    def __init__(self):
        """Start with no analyses."""
        self.analyses: dict[UUID, DocumentAnalysis] = {}
        self.released_connections = 0
        self.claimed_attempts: dict[UUID, int] = {}

    def reset(self):
        """Reset the mock state."""
        self.__init__()

    def create(self, analysis: DocumentAnalysis) -> DocumentAnalysis:
        """Store the analysis."""
        analysis.created_at = analysis.created_at or datetime.now(UTC)
        self.analyses[analysis.id] = analysis
        return analysis

    def get(self, analysis_id: UUID) -> DocumentAnalysis | None:
        """Return the stored analysis."""
        return self.analyses.get(analysis_id)

    def get_many(self, analysis_ids: list[UUID]) -> list[DocumentAnalysis]:
        """Return the stored analyses with the given ids."""
        return [self.analyses[i] for i in analysis_ids if i in self.analyses]

    def claim(self, analysis_id: UUID, now: datetime, stale_before: datetime, max_runs: int, from_status: str) -> bool:
        """Mark the analysis as analyzing when it is claimable and still *from_status*."""
        analysis = self.analyses.get(analysis_id)
        if analysis is None or (analysis.attempts or 0) >= max_runs or analysis.status != from_status:
            return False
        started = analysis.analysis_started_at
        stale = analysis.status == AnalysisStatus.ANALYZING.value and started is not None and started < stale_before
        if analysis.status not in {AnalysisStatus.UPLOADED.value, AnalysisStatus.FAILED.value} and not stale:
            return False
        analysis.status = AnalysisStatus.ANALYZING.value
        analysis.analysis_started_at = now
        analysis.attempts = (analysis.attempts or 0) + 1
        self.claimed_attempts[analysis_id] = analysis.attempts
        return True

    def finish(self, analysis: DocumentAnalysis, claimed_at: datetime) -> bool:
        """Store the outcome when the run still owns its claim."""
        stored = self.analyses.get(analysis.id)
        if stored is None or stored.analysis_started_at != claimed_at:
            return False
        self.analyses[analysis.id] = analysis
        return True

    def store_reevaluation(self, analysis: DocumentAnalysis, _expected_status: str) -> bool:
        """Store the re-evaluated result."""
        self.analyses[analysis.id] = analysis
        return True

    def release_connection(self) -> None:
        """Count the released connections."""
        self.released_connections += 1

    def refresh_claim(self, analysis: DocumentAnalysis, claimed_at: datetime, now: datetime) -> bool:
        """Restart the claim time when the run still owns its claim."""
        stored = self.analyses.get(analysis.id)
        if stored is None or stored.status != AnalysisStatus.ANALYZING.value or stored.analysis_started_at != claimed_at:
            return False
        stored.analysis_started_at = now
        return True

    def release(self, analysis_id: UUID, claimed_at: datetime, status: str, *, refund: bool) -> None:
        """Undo a claim: back to *status*, with the run refunded when *refund*; in-memory changes are discarded."""
        analysis = self.analyses.get(analysis_id)
        if analysis is None or analysis.analysis_started_at != claimed_at:
            return
        analysis.status = status
        analysis.analysis_started_at = None
        analysis.attempts = self.claimed_attempts.get(analysis_id, analysis.attempts or 0) - (1 if refund else 0)

    def get_many_for_update(self, analysis_ids: list[UUID]) -> dict[UUID, DocumentAnalysis]:
        """Return the stored analyses with the given ids."""
        return {i: self.analyses[i] for i in analysis_ids if i in self.analyses}

    def mark_consumed(self, analysis: DocumentAnalysis, consumed_at: datetime) -> None:
        """Mark the analysis consumed."""
        analysis.status = AnalysisStatus.CONSUMED.value
        analysis.consumed_at = consumed_at

    def list_expired(self, cutoff: datetime) -> list[DocumentAnalysis]:
        """Return not consumed analyses older than cutoff."""
        return [a for a in self.analyses.values() if a.status != AnalysisStatus.CONSUMED.value and a.created_at < cutoff]

    def delete_many(self, analysis_ids: list[UUID]) -> int:
        """Delete the given not consumed analyses."""
        removed = [i for i in analysis_ids if i in self.analyses and self.analyses[i].status != "consumed"]
        for i in removed:
            del self.analyses[i]
        return len(removed)
