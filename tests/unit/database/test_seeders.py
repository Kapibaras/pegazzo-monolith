from unittest.mock import Mock

import pytest

from app.database.seeders import seeders
from app.models.users import Role


@pytest.fixture
def mock_db():
    """Fixture that simulates an empty database.

    Simulates that the roles do not exist, so they will be added.
    """
    # Mock
    db = Mock()
    db.query.return_value = db
    db.filter_by.return_value = db
    db.first.return_value = None
    return db


@pytest.fixture
def existing_role_db():
    """Fixture that simulates a database with existing roles.

    Simulates that the roles exist and therefore will be updated, not inserted.
    """
    # Mock
    db = Mock()
    db.query.return_value = db
    db.filter_by.side_effect = lambda **_: db
    db.first.side_effect = lambda: Role(id=1, name="old_owner") if db.query.call_count == 1 else Role(id=2, name="old_user")
    return db


@pytest.mark.usefixtures("client")
class TestSeeders:
    """Class of tests for the seeders function, which inserts or updates roles in the database."""

    def test_seed_roles_insert_if_not_exists(self, mock_db):
        """Verifies that roles and car models are added when they do not exist previously in the database."""

        # Act
        seeders(mock_db)

        # Assert — 3 roles + 14 car models + 2 associates + 2 owner_associates + 1 user
        assert mock_db.add.call_count == 22
        mock_db.commit.assert_called_once()

    def test_seed_roles_update_if_exists(self, existing_role_db):
        """Verifies that the role name is updated when it already exists in the database."""

        # Act
        seeders(existing_role_db)

        # Assert
        existing_role_db.add.assert_not_called()
        existing_role_db.commit.assert_called_once()

    def test_postgres_associate_sequence_follows_seeded_ids(self, mock_db):
        mock_db.get_bind.return_value.dialect.name = "postgresql"

        seeders(mock_db)

        statement = str(mock_db.execute.call_args.args[0])
        assert "setval(pg_get_serial_sequence('associate', 'id')" in statement
        mock_db.commit.assert_called_once()

    def test_sequence_untouched_outside_postgres(self, mock_db):
        mock_db.get_bind.return_value.dialect.name = "sqlite"

        seeders(mock_db)

        mock_db.execute.assert_not_called()
