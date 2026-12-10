import importlib.util  # noqa: I001, RUF100
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

_MIGRATION_PATH = Path(__file__).parents[3] / "alembic" / "versions" / "b5e1d7a3c9f2_car_insurance_policies_pgz_182.py"

INSURERS = [(1, "Qualitas"), (2, "AXA Seguros")]

OLD_CARS = [
    ("C-AMPLIA", "POL-1", 1, "2027-05-01 05:30:00", "Amplia"),
    ("C-SPACES", "POL-2", 1, "2027-06-30 23:59:59", "  Limitada  "),
    ("C-BLANK", "POL-3", 2, "2027-01-01 00:00:00", "   "),
]


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("car_insurance_policies_pgz_182", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def old_db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            text("CREATE TABLE insurance (id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL, telephones VARCHAR NOT NULL)"),
        )
        conn.execute(
            text(
                "CREATE TABLE car (id VARCHAR(30) PRIMARY KEY, policy_number VARCHAR(30) NOT NULL, "
                "insurance_provider_id INTEGER NOT NULL, policy_expiration_date DATETIME NOT NULL, "
                "policy_type VARCHAR(20) NOT NULL)",
            ),
        )
        for insurer_id, name in INSURERS:
            conn.execute(text("INSERT INTO insurance VALUES (:id, :name, '[]')"), {"id": insurer_id, "name": name})
        for car_id, number, insurer_id, expiration, policy_type in OLD_CARS:
            conn.execute(
                text("INSERT INTO car VALUES (:id, :number, :insurer, :expiration, :type)"),
                {"id": car_id, "number": number, "insurer": insurer_id, "expiration": expiration, "type": policy_type},
            )
    yield engine
    engine.dispose()


def _run(engine, step):
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def _rows(engine, sql: str) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(sql))]


def _columns(engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def _add_policy(engine, car_id: str, origin: str, number: str, coverage: str | None = None):
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO car_insurance_policy (car_id, insurance_provider_id, policy_number, origin, "
                "coverage_package, expiration_date, created_at, updated_at) VALUES (:car, 2, :number, :origin, "
                ":coverage, '2028-01-01 00:00:00', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            ),
            {"car": car_id, "number": number, "origin": origin, "coverage": coverage},
        )


def test_revision_hangs_from_previous_head(migration):
    assert migration.down_revision == "f2c6a9d4e8b1"


class TestDuplicatedNames:
    """Insurer names that block the unique index."""

    def test_lists_every_spelling_of_a_repeated_name(self, migration):
        names = ["Qualitas", "AXA", " QUALITAS ", "GNP", "qualitas"]

        assert migration.duplicated_names(names) == [" QUALITAS ", "Qualitas", "qualitas"]

    def test_unique_names_return_empty(self, migration):
        assert migration.duplicated_names(["Qualitas", "AXA Seguros", "GNP"]) == []


class TestUpgrade:
    """A database with one policy per car in the car columns after the upgrade."""

    def test_one_policy_per_car(self, migration, old_db):
        _run(old_db, migration.upgrade)

        rows = _rows(
            old_db,
            "SELECT car_id, insurance_provider_id, policy_number, origin, coverage_package, expiration_date, "
            "start_date, agent_name, agent_phone, agent_email FROM car_insurance_policy ORDER BY car_id",
        )
        assert rows == [
            ("C-AMPLIA", 1, "POL-1", "PARTICULAR", "Amplia", "2027-05-01 05:30:00", None, None, None, None),
            ("C-BLANK", 2, "POL-3", "PARTICULAR", None, "2027-01-01 00:00:00", None, None, None, None),
            ("C-SPACES", 1, "POL-2", "PARTICULAR", "Limitada", "2027-06-30 23:59:59", None, None, None, None),
        ]

    def test_drops_the_car_policy_columns(self, migration, old_db):
        _run(old_db, migration.upgrade)

        assert _columns(old_db, "car") == {"id"}

    def test_insurer_email_and_case_insensitive_unique_name(self, migration, old_db):
        _run(old_db, migration.upgrade)

        assert "email" in _columns(old_db, "insurance")
        with pytest.raises(IntegrityError), old_db.begin() as conn:
            conn.execute(text("INSERT INTO insurance (id, name, telephones) VALUES (3, 'QUALITAS', '[]')"))

    def test_duplicated_names_block_the_upgrade(self, migration, old_db):
        with old_db.begin() as conn:
            conn.execute(text("INSERT INTO insurance VALUES (3, 'AXA SEGUROS', '[]')"))

        with pytest.raises(RuntimeError, match="AXA SEGUROS"):
            _run(old_db, migration.upgrade)
        assert "policy_number" in _columns(old_db, "car")


class TestDowngrade:
    """The car columns restored from the policies."""

    @pytest.fixture(autouse=True)
    def foreign_keys(self, migration, monkeypatch):
        calls = []
        monkeypatch.setattr(migration.op, "create_foreign_key", lambda *args: calls.append(args))
        return calls

    def test_restores_the_insurer_foreign_key(self, migration, old_db, foreign_keys):
        _run(old_db, migration.upgrade)
        _run(old_db, migration.downgrade)

        assert foreign_keys == [("car_insurance_provider_id_fkey", "car", "insurance", ["insurance_provider_id"], ["id"])]

    def test_restores_the_migrated_policy(self, migration, old_db):
        _run(old_db, migration.upgrade)
        _run(old_db, migration.downgrade)

        rows = _rows(
            old_db,
            "SELECT id, policy_number, insurance_provider_id, policy_expiration_date, policy_type FROM car ORDER BY id",
        )
        assert rows == [
            ("C-AMPLIA", "POL-1", 1, "2027-05-01 05:30:00", "Amplia"),
            ("C-BLANK", "POL-3", 2, "2027-01-01 00:00:00", None),
            ("C-SPACES", "POL-2", 1, "2027-06-30 23:59:59", "Limitada"),
        ]
        assert "car_insurance_policy" not in inspect(old_db).get_table_names()
        assert "email" not in _columns(old_db, "insurance")

    def test_prefers_the_platform_policy_and_cuts_the_coverage(self, migration, old_db):
        _run(old_db, migration.upgrade)
        _add_policy(old_db, "C-AMPLIA", "PLATFORM", "POL-PLAT", "Amplia Plataformas Plus Uber Didi")

        _run(old_db, migration.downgrade)

        assert _rows(old_db, "SELECT policy_number, policy_type FROM car WHERE id = 'C-AMPLIA'") == [
            ("POL-PLAT", "Amplia Plataformas P"),
        ]

    def test_upgrade_again_skips_cars_left_without_a_policy(self, migration, old_db):
        _run(old_db, migration.upgrade)
        with old_db.begin() as conn:
            conn.execute(text("DELETE FROM car_insurance_policy WHERE car_id = 'C-BLANK'"))
        _run(old_db, migration.downgrade)

        _run(old_db, migration.upgrade)

        assert _rows(old_db, "SELECT car_id FROM car_insurance_policy ORDER BY car_id") == [("C-AMPLIA",), ("C-SPACES",)]

    def test_car_without_policies_keeps_null(self, migration, old_db):
        _run(old_db, migration.upgrade)
        with old_db.begin() as conn:
            conn.execute(text("DELETE FROM car_insurance_policy WHERE car_id = 'C-BLANK'"))

        _run(old_db, migration.downgrade)

        assert _rows(old_db, "SELECT policy_number, insurance_provider_id FROM car WHERE id = 'C-BLANK'") == [
            (None, None),
        ]
