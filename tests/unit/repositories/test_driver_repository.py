from unittest.mock import MagicMock, call

import pytest
from sqlalchemy.dialects import postgresql

from app.errors.database import DBOperationError
from app.models.driver import Driver
from app.repositories.driver import DriverRepository


@pytest.fixture
def driver_repository_test_setup(request):
    """Set up DriverRepository with a mocked session and no linked rows."""
    mock_db = MagicMock()
    mock_db.execute.return_value.fetchall.return_value = []
    request.cls.db = mock_db
    request.cls.repository = DriverRepository(mock_db)
    request.cls.driver = Driver(id="DRV-003")


@pytest.mark.usefixtures("driver_repository_test_setup")
class TestCascadeDeleteDriver:
    """Transaction handling of cascade_delete_driver."""

    def test_driver_is_expired_before_delete(self):
        keys = self.repository.cascade_delete_driver(self.driver)

        assert keys == []
        calls = self.db.method_calls
        assert calls.index(call.expire(self.driver)) < calls.index(call.delete(self.driver))
        self.db.commit.assert_called_once()

    def test_failure_rolls_back(self):
        self.db.commit.side_effect = RuntimeError("boom")

        with pytest.raises(DBOperationError):
            self.repository.cascade_delete_driver(self.driver)

        self.db.rollback.assert_called_once()


@pytest.mark.usefixtures("driver_repository_test_setup")
class TestSoftDeleteDriver:
    """History detection and soft delete."""

    def test_has_history_when_any_reference_exists(self):
        self.db.query.return_value.filter.return_value.first.side_effect = [None, object()]

        assert self.repository.has_history("DRV-003") is True

    def test_has_no_history_without_references(self):
        self.db.query.return_value.filter.return_value.first.return_value = None

        assert self.repository.has_history("DRV-003") is False

    def test_soft_delete_sets_deleted_at_and_commits(self):
        self.repository.soft_delete_driver(self.driver)

        assert self.driver.deleted_at is not None
        self.db.commit.assert_called_once()
        self.db.delete.assert_not_called()

    def test_soft_delete_failure_rolls_back(self):
        self.db.commit.side_effect = RuntimeError("boom")

        with pytest.raises(DBOperationError):
            self.repository.soft_delete_driver(self.driver)

        self.db.rollback.assert_called_once()


@pytest.mark.usefixtures("driver_repository_test_setup")
class TestFindExpelled:
    """Normalized lookup of expelled drivers."""

    def _where(self) -> str:
        criteria = self.db.query.return_value.filter.call_args.args
        return " AND ".join(
            str(c.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})) for c in criteria
        )

    def test_without_identifiers_does_not_query(self):
        assert self.repository.find_expelled(None, "") is None
        self.db.query.assert_not_called()

    def test_compares_normalized_values_of_expelled_drivers(self):
        self.repository.find_expelled("aaaa 010101-hdf", "lic-001")

        where = self._where()
        assert "driver.status = 'EXPELLED'" in where
        assert "replace(replace(upper(driver.identification_number), ' ', ''), '-', '') = 'AAAA010101HDF'" in where
        assert "replace(replace(upper(driver.license_number), ' ', ''), '-', '') = 'LIC001'" in where
        assert "deleted_at" not in where
        assert "archived_at" not in where

    def test_only_the_given_identifier_is_compared(self):
        self.repository.find_expelled(None, "LIC001")

        assert "identification_number" not in self._where()
