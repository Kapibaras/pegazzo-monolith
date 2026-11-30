from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from app.config.constants import DocumentConfig
from app.repositories.document_analysis import DocumentAnalysisRepository
from app.storage import r2
from app.worker.base import BaseTask
from app.worker.celery_app import app

logger = logging.getLogger(__name__)


@app.task(name="app.worker.tasks.analysis_cleanup.cleanup_expired_analyses", base=BaseTask, bind=True)
def cleanup_expired_analyses(self: BaseTask) -> dict:
    """Delete expired, not consumed analyses and their temporary files."""
    cutoff = datetime.now(UTC) - timedelta(hours=DocumentConfig.ANALYSIS_RETENTION_HOURS)
    repository = DocumentAnalysisRepository(self.db)

    expired = repository.list_expired(cutoff)
    keys = [file["key"] for analysis in expired for file in analysis.files or []]
    deleted = repository.delete_many([analysis.id for analysis in expired])
    files_deleted = r2.delete_documents_best_effort(keys)

    logger.info(
        "Analysis cleanup: %d expired analyses deleted, %d of %d temporary files removed",
        deleted,
        files_deleted,
        len(keys),
    )
    return {"deleted": deleted, "files": files_deleted}
