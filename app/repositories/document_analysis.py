from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, or_
from sqlalchemy.exc import SQLAlchemyError

from app.enum.document import AnalysisStatus
from app.errors.database import DBOperationError
from app.models.document_analysis import DocumentAnalysis
from app.utils.logging_config import logger

from .abstract import DBRepository


class DocumentAnalysisRepository(DBRepository):
    """Repository for temporary document analyses."""

    def create(self, analysis: DocumentAnalysis) -> DocumentAnalysis:
        """Persist a new analysis (own transaction: the upload URL request has nothing else to save)."""
        try:
            self.db.add(analysis)
            self.db.commit()
            self.db.refresh(analysis)
        except Exception as ex:
            self.db.rollback()
            logger.error("Error creating document analysis %s: %s", analysis.id, ex)
            raise DBOperationError("Error creating document analysis in the database") from ex
        return analysis

    def get(self, analysis_id: UUID) -> DocumentAnalysis | None:
        """Return the analysis with the given id, read fresh from the database."""
        return self.db.query(DocumentAnalysis).filter(DocumentAnalysis.id == analysis_id).populate_existing().first()

    def get_many(self, analysis_ids: list[UUID]) -> list[DocumentAnalysis]:
        """Return the analyses with the given ids (unknown ids are skipped)."""
        if not analysis_ids:
            return []
        return self.db.query(DocumentAnalysis).filter(DocumentAnalysis.id.in_(analysis_ids)).all()

    def claim(self, analysis_id: UUID, now: datetime, stale_before: datetime, max_runs: int) -> bool:
        """Atomically mark an analysis as ``analyzing`` and count the run; return whether this caller got it.

        Claimable: ``uploaded``, ``failed`` or an ``analyzing`` claim started before *stale_before*, with fewer than
        *max_runs* runs. Commits, so no lock is held while the provider is called.
        """
        try:
            claimed = (
                self.db.query(DocumentAnalysis)
                .filter(
                    DocumentAnalysis.id == analysis_id,
                    DocumentAnalysis.attempts < max_runs,
                    or_(
                        DocumentAnalysis.status.in_([AnalysisStatus.UPLOADED.value, AnalysisStatus.FAILED.value]),
                        and_(
                            DocumentAnalysis.status == AnalysisStatus.ANALYZING.value,
                            DocumentAnalysis.analysis_started_at < stale_before,
                        ),
                    ),
                )
                .update(
                    {
                        DocumentAnalysis.status: AnalysisStatus.ANALYZING.value,
                        DocumentAnalysis.analysis_started_at: now,
                        DocumentAnalysis.attempts: DocumentAnalysis.attempts + 1,
                    },
                    synchronize_session=False,
                )
            )
            self.db.commit()
        except Exception as ex:
            self.db.rollback()
            logger.error("Error claiming document analysis %s: %s", analysis_id, ex)
            raise DBOperationError("Error updating document analysis in the database") from ex
        return claimed == 1

    def finish(self, analysis: DocumentAnalysis, claimed_at: datetime) -> bool:
        """Commit the outcome of a run only while the run still owns its claim; return whether it was stored.

        The row is locked by a conditional update on ``analyzing`` and the claim time, so a newer claim, a finished
        result or a consumed analysis is never overwritten by a slow run.
        """
        try:
            with self.db.no_autoflush:
                owned = (
                    self.db.query(DocumentAnalysis)
                    .filter(
                        DocumentAnalysis.id == analysis.id,
                        DocumentAnalysis.status == AnalysisStatus.ANALYZING.value,
                        DocumentAnalysis.analysis_started_at == claimed_at,
                    )
                    .update({DocumentAnalysis.attempts: DocumentAnalysis.attempts}, synchronize_session=False)
                )
            if owned != 1:
                self.db.rollback()
                return False
            self.db.add(analysis)
            self.db.commit()
            self.db.refresh(analysis)
        except Exception as ex:
            self.db.rollback()
            logger.error("Error saving document analysis %s: %s", analysis.id, ex)
            raise DBOperationError("Error updating document analysis in the database") from ex
        return True

    def store_reevaluation(self, analysis: DocumentAnalysis, expected_status: str) -> bool:
        """Commit a re-evaluated result only while the analysis is still *expected_status*; return whether stored."""
        try:
            with self.db.no_autoflush:
                matched = (
                    self.db.query(DocumentAnalysis)
                    .filter(DocumentAnalysis.id == analysis.id, DocumentAnalysis.status == expected_status)
                    .update({DocumentAnalysis.attempts: DocumentAnalysis.attempts}, synchronize_session=False)
                )
            if matched != 1:
                self.db.rollback()
                return False
            self.db.add(analysis)
            self.db.commit()
            self.db.refresh(analysis)
        except Exception as ex:
            self.db.rollback()
            logger.error("Error saving document analysis %s: %s", analysis.id, ex)
            raise DBOperationError("Error updating document analysis in the database") from ex
        return True

    def release_connection(self) -> None:
        """End the session's transaction and return its connection to the pool; loaded analyses stay usable."""
        self.db.close()

    def release(self, analysis_id: UUID, claimed_at: datetime) -> None:
        """Undo a claim whose run did not finish: back to ``uploaded`` with the run refunded (best effort, never raises)."""
        try:
            self.db.rollback()
            self.db.query(DocumentAnalysis).filter(
                DocumentAnalysis.id == analysis_id,
                DocumentAnalysis.status == AnalysisStatus.ANALYZING.value,
                DocumentAnalysis.analysis_started_at == claimed_at,
            ).update(
                {
                    DocumentAnalysis.status: AnalysisStatus.UPLOADED.value,
                    DocumentAnalysis.analysis_started_at: None,
                    DocumentAnalysis.attempts: DocumentAnalysis.attempts - 1,
                },
                synchronize_session=False,
            )
            self.db.commit()
        except SQLAlchemyError as ex:
            self.db.rollback()
            logger.error("Error releasing the claim of document analysis %s: %s", analysis_id, ex)

    def get_many_for_update(self, analysis_ids: list[UUID]) -> dict[UUID, DocumentAnalysis]:
        """Return the analyses with the given ids, row-locked until the caller's transaction ends.

        The lock (``SELECT ... FOR UPDATE``) stops two concurrent saves from promoting the same analysis twice.
        """
        if not analysis_ids:
            return {}
        rows = (
            self.db.query(DocumentAnalysis)
            .filter(DocumentAnalysis.id.in_(analysis_ids))
            .order_by(DocumentAnalysis.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        return {row.id: row for row in rows}

    def mark_consumed(self, analysis: DocumentAnalysis, consumed_at: datetime) -> None:
        """Mark an analysis as consumed; only flushed, the caller commits."""
        try:
            analysis.status = AnalysisStatus.CONSUMED.value
            analysis.consumed_at = consumed_at
            self.db.flush()
        except Exception as ex:
            logger.error("Error marking document analysis %s as consumed: %s", analysis.id, ex)
            raise DBOperationError("Error updating document analysis in the database") from ex

    def list_expired(self, cutoff: datetime) -> list[DocumentAnalysis]:
        """Return the not consumed analyses created before *cutoff* (uses the (status, created_at) index)."""
        return (
            self.db.query(DocumentAnalysis)
            .filter(
                DocumentAnalysis.status != AnalysisStatus.CONSUMED.value,
                DocumentAnalysis.created_at < cutoff,
            )
            .all()
        )

    def delete_many(self, analysis_ids: list[UUID]) -> int:
        """Delete the analyses with the given ids that are still not consumed; return how many were removed."""
        if not analysis_ids:
            return 0
        try:
            deleted = (
                self.db.query(DocumentAnalysis)
                .filter(
                    DocumentAnalysis.id.in_(analysis_ids),
                    DocumentAnalysis.status != AnalysisStatus.CONSUMED.value,
                )
                .delete(synchronize_session=False)
            )
            self.db.commit()
        except Exception as ex:
            self.db.rollback()
            logger.error("Error deleting expired document analyses: %s", ex)
            raise DBOperationError("Error deleting document analyses from the database") from ex
        return deleted
