import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.errors.database import DBOperationError
from app.models import Document, DocumentAnalysis
from app.repositories.document import DocumentRepository
from app.repositories.document_analysis import DocumentAnalysisRepository


def _new(status="uploaded", created_at=None, **values):
    return DocumentAnalysis(
        id=uuid.uuid4(),
        declared_type="ine",
        files=[{"key": "tmp/analysis/x/0.jpg", "content_type": "image/jpeg", "size": 1}],
        status=status,
        created_by="owner1",
        created_at=created_at or datetime.now(UTC),
        **values,
    )


class TestDocumentAnalysisRepository:
    """DocumentAnalysisRepository against a real SQLite session."""

    def test_create_and_get_many(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        first, second = repo.create(_new()), repo.create(_new())

        found = repo.get_many_for_update([first.id, second.id, uuid.uuid4()])

        assert set(found) == {first.id, second.id}

    def test_get_many_refreshes_rows_already_loaded(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new(status="analyzed"))
        other = sessionmaker(bind=analysis_db.get_bind())()
        other.get(DocumentAnalysis, analysis.id).status = "consumed"
        other.commit()
        other.close()

        found = repo.get_many_for_update([analysis.id])

        assert found[analysis.id] is analysis
        assert analysis.status == "consumed"

    def test_get_many_with_no_ids(self, analysis_db):
        assert DocumentAnalysisRepository(analysis_db).get_many_for_update([]) == {}

    def test_mark_consumed_only_flushes(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new(status="analyzed"))
        now = datetime.now(UTC)

        repo.mark_consumed(analysis, now)
        analysis_db.rollback()

        assert analysis_db.get(DocumentAnalysis, analysis.id).status == "analyzed"

    def test_list_expired_and_delete_many(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        old = datetime.now(UTC) - timedelta(hours=25)
        expired = repo.create(_new(created_at=old))
        consumed = repo.create(_new(status="consumed", created_at=old))
        recent = repo.create(_new())

        cutoff = datetime.now(UTC) - timedelta(hours=24)
        assert [a.id for a in repo.list_expired(cutoff)] == [expired.id]

        assert repo.delete_many([expired.id, consumed.id]) == 1
        remaining = {a.id for a in analysis_db.query(DocumentAnalysis).all()}
        assert remaining == {consumed.id, recent.id}

    def test_delete_many_with_no_ids(self, analysis_db):
        assert DocumentAnalysisRepository(analysis_db).delete_many([]) == 0

    def test_create_failure_rolls_back(self):
        db = Mock(spec=Session)
        db.commit.side_effect = RuntimeError("db down")

        with pytest.raises(DBOperationError):
            DocumentAnalysisRepository(db).create(_new())

        db.rollback.assert_called_once()

    def test_mark_consumed_failure(self):
        db = Mock(spec=Session)
        db.flush.side_effect = RuntimeError("db down")

        with pytest.raises(DBOperationError):
            DocumentAnalysisRepository(db).mark_consumed(_new(), datetime.now(UTC))

        db.rollback.assert_not_called()

    def test_delete_many_failure_rolls_back(self):
        db = Mock(spec=Session)
        db.query.return_value.filter.return_value.delete.side_effect = RuntimeError("db down")

        with pytest.raises(DBOperationError):
            DocumentAnalysisRepository(db).delete_many([uuid.uuid4()])

        db.rollback.assert_called_once()

    def test_commit_and_rollback_passthrough(self):
        db = Mock(spec=Session)
        repo = DocumentAnalysisRepository(db)

        repo.commit()
        repo.rollback()

        db.commit.assert_called_once()
        db.rollback.assert_called_once()


class TestAnalysisClaim:
    """Reads, the atomic claim and the save of the analysis endpoint."""

    def test_get_and_get_many(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        first, second = repo.create(_new()), repo.create(_new())

        assert repo.get(first.id).id == first.id
        assert repo.get(uuid.uuid4()) is None
        assert {a.id for a in repo.get_many([first.id, second.id, uuid.uuid4()])} == {first.id, second.id}
        assert repo.get_many([]) == []

    @pytest.mark.parametrize("status", ["uploaded", "failed"])
    def test_claims_uploaded_and_failed(self, analysis_db, status):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new(status=status))
        now = datetime.now(UTC)

        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, status) is True

        claimed = repo.get(analysis.id)
        assert claimed.status == "analyzing"
        assert claimed.attempts == 1
        assert claimed.analysis_started_at is not None

    def test_second_claim_loses(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new())
        now = datetime.now(UTC)

        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, "uploaded") is True
        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, "uploaded") is False
        assert repo.get(analysis.id).attempts == 1

    def test_no_claim_when_the_status_changed_since_it_was_read(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new(status="failed"))
        now = datetime.now(UTC)

        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, "uploaded") is False
        assert repo.get(analysis.id).status == "failed"

    def test_stale_claim_is_claimable(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new())
        then = datetime.now(UTC) - timedelta(minutes=10)
        repo.claim(analysis.id, then, then - timedelta(minutes=2), 3, "uploaded")
        now = datetime.now(UTC)

        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, "analyzing") is True
        assert repo.get(analysis.id).attempts == 2

    def test_fresh_claim_is_not_claimable(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new())
        now = datetime.now(UTC)
        repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, "uploaded")

        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, "analyzing") is False

    @pytest.mark.parametrize("status", ["failed", "analyzing"])
    def test_no_claim_once_the_runs_are_spent(self, analysis_db, status):
        repo = DocumentAnalysisRepository(analysis_db)
        long_ago = datetime.now(UTC) - timedelta(minutes=10)
        analysis = repo.create(_new(status=status, attempts=3, analysis_started_at=long_ago))
        now = datetime.now(UTC)

        assert repo.claim(analysis.id, now, now - timedelta(minutes=2), 3, status) is False
        assert repo.get(analysis.id).attempts == 3

    def test_analyzing_requires_a_start_time(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)

        with pytest.raises(DBOperationError):
            repo.create(_new(status="analyzing"))

    @pytest.mark.parametrize("status", ["analyzed", "rejected", "consumed"])
    def test_finished_analyses_are_not_claimable(self, analysis_db, status):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new(status=status))
        now = datetime.now(UTC)

        assert repo.claim(analysis.id, now, now, 3, status) is False

    @staticmethod
    def _claimed(repo):
        analysis = repo.create(_new())
        claimed_at = datetime.now(UTC)
        repo.claim(analysis.id, claimed_at, claimed_at - timedelta(minutes=2), 3, "uploaded")
        return repo.get(analysis.id), claimed_at

    def test_finish_stores_the_outcome_of_the_owner(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        analysis.status = "analyzed"
        analysis.result = {"status_code": 200, "body": {}}

        assert repo.finish(analysis, claimed_at) is True

        other = sessionmaker(bind=analysis_db.get_bind())()
        stored = other.get(DocumentAnalysis, analysis.id)
        assert stored.status == "analyzed"
        assert stored.result == {"status_code": 200, "body": {}}

    def test_finish_after_the_connection_was_released(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        analysis.files = [{"key": "k", "etag": "e1"}]

        repo.release_connection()
        analysis.status = "analyzed"
        analysis.result = {"status_code": 200, "body": {}}

        assert repo.finish(analysis, claimed_at) is True
        stored = repo.get(analysis.id)
        assert (stored.status, stored.files) == ("analyzed", [{"key": "k", "etag": "e1"}])

    def test_finish_of_an_overtaken_run_changes_nothing(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        newer = claimed_at + timedelta(minutes=3)
        repo.claim(analysis.id, newer, claimed_at + timedelta(seconds=1), 3, "analyzing")
        analysis = repo.get(analysis.id)
        analysis.status = "failed"

        assert repo.finish(analysis, claimed_at) is False

        stored = repo.get(analysis.id)
        assert stored.status == "analyzing"
        assert stored.attempts == 2

    @pytest.mark.parametrize("status", ["analyzed", "consumed"])
    def test_finish_never_overwrites_a_finished_analysis(self, analysis_db, status):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        other = sessionmaker(bind=analysis_db.get_bind())()
        other.get(DocumentAnalysis, analysis.id).status = status
        other.commit()
        analysis = repo.get(analysis.id)
        analysis.status = "failed"

        assert repo.finish(analysis, claimed_at) is False
        assert repo.get(analysis.id).status == status

    def test_store_reevaluation_only_while_the_status_is_unchanged(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis = repo.create(_new(status="analyzed"))
        analysis.status = "rejected"

        assert repo.store_reevaluation(analysis, "analyzed") is True
        assert repo.get(analysis.id).status == "rejected"

        other = sessionmaker(bind=analysis_db.get_bind())()
        other.get(DocumentAnalysis, analysis.id).status = "consumed"
        other.commit()
        analysis = repo.get(analysis.id)
        analysis.status = "analyzed"

        assert repo.store_reevaluation(analysis, "rejected") is False
        assert repo.get(analysis.id).status == "consumed"

    @pytest.mark.parametrize("status", ["uploaded", "failed"])
    def test_release_restores_the_status_and_refunds_the_run(self, analysis_db, status):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)

        repo.release(analysis.id, claimed_at, status, refund=True)

        stored = repo.get(analysis.id)
        assert stored.status == status
        assert stored.analysis_started_at is None
        assert stored.attempts == 0

    def test_release_without_refund_keeps_the_run_charged(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)

        repo.release(analysis.id, claimed_at, "failed", refund=False)

        stored = repo.get(analysis.id)
        assert (stored.status, stored.attempts, stored.analysis_started_at) == ("failed", 1, None)

    def test_release_of_an_overtaken_run_changes_nothing(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)

        repo.release(analysis.id, claimed_at - timedelta(seconds=1), "uploaded", refund=True)

        assert repo.get(analysis.id).status == "analyzing"

    def test_release_after_finish_changes_nothing(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        analysis.status = "analyzed"
        repo.finish(analysis, claimed_at)

        repo.release(analysis.id, claimed_at, "uploaded", refund=True)

        stored = repo.get(analysis.id)
        assert (stored.status, stored.attempts) == ("analyzed", 1)

    def test_refresh_claim_restarts_the_time_and_keeps_the_read_files(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        analysis.files = [{"key": "k", "etag": "e1"}]
        refreshed_at = claimed_at + timedelta(minutes=1)

        assert repo.refresh_claim(analysis, claimed_at, refreshed_at) is True

        other = sessionmaker(bind=analysis_db.get_bind())()
        stored = other.get(DocumentAnalysis, analysis.id)
        assert stored.analysis_started_at.replace(tzinfo=UTC) == refreshed_at
        assert stored.files == [{"key": "k", "etag": "e1"}]
        assert repo.finish(analysis, refreshed_at) is True

    def test_refresh_claim_of_an_overtaken_run_changes_nothing(self, analysis_db):
        repo = DocumentAnalysisRepository(analysis_db)
        analysis, claimed_at = self._claimed(repo)
        newer = claimed_at + timedelta(minutes=3)
        repo.claim(analysis.id, newer, claimed_at + timedelta(seconds=1), 3, "analyzing")
        analysis = repo.get(analysis.id)
        analysis.files = [{"key": "k", "etag": "stale"}]

        assert repo.refresh_claim(analysis, claimed_at, newer + timedelta(seconds=1)) is False

        stored = repo.get(analysis.id)
        assert stored.analysis_started_at.replace(tzinfo=UTC) == newer
        assert stored.files != [{"key": "k", "etag": "stale"}]

    def test_release_never_raises(self):
        db = Mock(spec=Session)
        db.commit.side_effect = SQLAlchemyError("db down")

        DocumentAnalysisRepository(db).release(uuid.uuid4(), datetime.now(UTC), "uploaded", refund=True)

        assert db.rollback.call_count == 2

    @pytest.mark.parametrize("method", ["claim", "finish", "store_reevaluation", "refresh_claim"])
    def test_failures_roll_back(self, method):
        db = Mock(spec=Session)
        db.commit.side_effect = RuntimeError("db down")
        db.query.return_value.filter.return_value.update.return_value = 1
        repo = DocumentAnalysisRepository(db)
        now = datetime.now(UTC)
        args = {
            "claim": (uuid.uuid4(), now, now, 3, "uploaded"),
            "finish": (_new(), now),
            "refresh_claim": (_new(), now, now),
            "store_reevaluation": (_new(), "analyzed"),
        }[method]

        with pytest.raises(DBOperationError):
            getattr(repo, method)(*args)

        db.rollback.assert_called_once()


class TestDocumentRepositoryCommitFlag:
    """``commit=False`` joins the caller's transaction; the default keeps committing."""

    def test_create_without_commit_only_flushes(self, analysis_db):
        repo = DocumentRepository(analysis_db)
        document = repo.create(Document(type="ine", url="driver/X/1.jpg"), commit=False)

        assert document.id is not None
        analysis_db.rollback()
        assert analysis_db.query(Document).count() == 0

    def test_create_with_commit_persists(self, analysis_db):
        DocumentRepository(analysis_db).create(Document(type="ine", url="driver/X/1.jpg"))
        analysis_db.rollback()

        assert analysis_db.query(Document).count() == 1

    def test_create_without_commit_failure_does_not_roll_back(self):
        db = Mock(spec=Session)
        db.flush.side_effect = RuntimeError("db down")

        with pytest.raises(DBOperationError):
            DocumentRepository(db).create(Document(type="ine", url="x"), commit=False)

        db.rollback.assert_not_called()

    def test_create_with_commit_failure_rolls_back(self):
        db = Mock(spec=Session)
        db.commit.side_effect = RuntimeError("db down")

        with pytest.raises(DBOperationError):
            DocumentRepository(db).create(Document(type="ine", url="x"))

        db.rollback.assert_called_once()

    @pytest.mark.parametrize(
        ("method", "entity_id"),
        [("link_to_car", "CAR1"), ("link_to_driver", "DRV1"), ("link_to_guarantor", 1), ("link_to_garage", 1)],
    )
    def test_link_commit_flag(self, method, entity_id):
        db = Mock(spec=Session)
        repo = DocumentRepository(db)

        getattr(repo, method)(1, entity_id, commit=False)
        db.commit.assert_not_called()

        getattr(repo, method)(1, entity_id)
        db.commit.assert_called_once()

    @pytest.mark.parametrize("commit", [True, False])
    def test_link_failure(self, commit):
        db = Mock(spec=Session)
        db.execute.side_effect = RuntimeError("db down")

        with pytest.raises(DBOperationError, match="Error linking document to car"):
            DocumentRepository(db).link_to_car(1, "CAR1", commit=commit)

        assert db.rollback.called is commit
