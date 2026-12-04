import importlib.util  # noqa: I001, RUF100
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

_MIGRATION_PATH = Path(__file__).parents[3] / "alembic" / "versions" / "f2c6a9d4e8b1_car_model_changes_pgz_178.py"

OLD_CARS = [
    ("C-ACTIVE", "ACTIVE", "Automatic", "205/55 R16", None),
    ("C-INACTIVE", "INACTIVE", "Manual", "185/65 R15", None),
    ("C-MAINT", "IN_MAINTENANCE", " automático ", "195/65R15", None),
    ("C-ARCH-ACT", "ACTIVE", "AT", "205/55 R16", "2026-01-01 00:00:00"),
    ("C-ARCH-MNT", "IN_MAINTENANCE", "CVT", "215/60 R17", "2026-01-01 00:00:00"),
    ("C-ESTANDAR", "INACTIVE", "Estándar", "  ", None),
]


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("car_model_changes_pgz_178", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def old_db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE car (id VARCHAR(30) PRIMARY KEY, status VARCHAR(20) NOT NULL, "
                "transmission VARCHAR(30) NOT NULL, tire_specification VARCHAR(20) NOT NULL, "
                "unit_value NUMERIC(12, 2) NOT NULL, public_vehicle_registry VARCHAR(30) NOT NULL, "
                "alta_public_vehicle_registry DATETIME NOT NULL, archived_at DATETIME)",
            ),
        )
        for car_id, status, transmission, tire, archived_at in OLD_CARS:
            conn.execute(
                text(
                    "INSERT INTO car VALUES (:id, :status, :transmission, :tire, 300000, 'RPV-1', "
                    "'2025-01-01 00:00:00', :archived_at)",
                ),
                {"id": car_id, "status": status, "transmission": transmission, "tire": tire, "archived_at": archived_at},
            )
    yield engine
    engine.dispose()


def _run(engine, step):
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def _cars(engine, columns: str) -> dict:
    with engine.connect() as conn:
        return {row[0]: tuple(row[1:]) for row in conn.execute(text(f"SELECT id, {columns} FROM car"))}


def _columns(engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


class TestTransmissionCode:
    """Legacy free-text transmissions mapped to TM / TA / TA_CVT."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("Automatic", "TA"),
            ("automatic", "TA"),
            (" Automático ", "TA"),
            ("automatica", "TA"),
            ("AUTOMÁTICA", "TA"),
            ("auto", "TA"),
            ("TA", "TA"),
            ("AT", "TA"),
            ("Manual", "TM"),
            ("Estándar", "TM"),
            ("estandar", "TM"),
            ("Standard", "TM"),
            ("TM", "TM"),
            ("MT", "TM"),
            ("CVT", "TA_CVT"),
            ("cvt", "TA_CVT"),
        ],
    )
    def test_known_values(self, migration, value, expected):
        assert migration.transmission_code(value) == expected

    @pytest.mark.parametrize("value", ["Semi-automatic", "", "DSG", None])
    def test_unknown_values_have_no_code(self, migration, value):
        assert migration.transmission_code(value) is None


class TestUnknownTransmissions:
    """Values that block the upgrade until they are normalized."""

    def test_lists_only_unknown_values_in_original_form(self, migration):
        values = ["Automatic", "Semi-automatic", "Manual", "DSG", "cvt"]

        assert migration.unknown_transmissions(values) == ["Semi-automatic", "DSG"]

    def test_all_known_values_return_empty(self, migration):
        assert migration.unknown_transmissions(["Automatic", "Manual", "AT", "CVT"]) == []


def test_revision_hangs_from_previous_head(migration):
    assert migration.down_revision == "e7a3c9d1f5b2"


class TestUpgradeData:
    """Rows of a database with cars in every old status after the upgrade."""

    def test_statuses(self, migration, old_db):
        _run(old_db, migration.upgrade)

        assert _cars(old_db, "status") == {
            "C-ACTIVE": ("AVAILABLE",),
            "C-INACTIVE": ("AVAILABLE",),
            "C-MAINT": ("IN_REPAIR",),
            "C-ARCH-ACT": ("ARCHIVED",),
            "C-ARCH-MNT": ("ARCHIVED",),
            "C-ESTANDAR": ("AVAILABLE",),
        }

    def test_transmissions(self, migration, old_db):
        _run(old_db, migration.upgrade)

        assert _cars(old_db, "transmission") == {
            "C-ACTIVE": ("TA",),
            "C-INACTIVE": ("TM",),
            "C-MAINT": ("TA",),
            "C-ARCH-ACT": ("TA",),
            "C-ARCH-MNT": ("TA_CVT",),
            "C-ESTANDAR": ("TM",),
        }

    def test_four_tires_per_car_with_the_old_specification(self, migration, old_db):
        _run(old_db, migration.upgrade)

        with old_db.connect() as conn:
            rows = conn.execute(
                text("SELECT car_id, position, specification, brand, mileage_km FROM car_tire ORDER BY car_id, position"),
            ).all()
        by_car = {}
        for car_id, position, specification, brand, mileage in rows:
            by_car.setdefault(car_id, []).append((position, specification, brand, mileage))

        assert by_car["C-ACTIVE"] == [(p, "205/55 R16", None, None) for p in ("FL", "FR", "RL", "RR")]
        assert by_car["C-ESTANDAR"] == [(p, None, None, None) for p in ("FL", "FR", "RL", "RR")]
        assert len(rows) == 4 * len(OLD_CARS)

    def test_columns(self, migration, old_db):
        _run(old_db, migration.upgrade)
        columns = _columns(old_db, "car")

        assert {"agency_color", "financing_contract_number"} <= columns
        assert not columns & {"unit_value", "public_vehicle_registry", "alta_public_vehicle_registry", "tire_specification"}

    def test_unknown_transmission_stops_before_changing_data(self, migration, old_db):
        with old_db.begin() as conn:
            conn.execute(text("UPDATE car SET transmission = 'DSG' WHERE id = 'C-ACTIVE'"))

        with pytest.raises(RuntimeError, match="DSG"):
            _run(old_db, migration.upgrade)

        assert _cars(old_db, "status, transmission")["C-INACTIVE"] == ("INACTIVE", "Manual")
        assert "car_tire" not in inspect(old_db).get_table_names()


class TestDowngradeData:
    """Rows after upgrade and downgrade; the free text and ACTIVE / INACTIVE distinction are lost."""

    def test_round_trip(self, migration, old_db):
        _run(old_db, migration.upgrade)
        _run(old_db, migration.downgrade)

        assert _cars(old_db, "status, transmission, tire_specification") == {
            "C-ACTIVE": ("ACTIVE", "Automatic", "205/55 R16"),
            "C-INACTIVE": ("ACTIVE", "Manual", "185/65 R15"),
            "C-MAINT": ("IN_MAINTENANCE", "Automatic", "195/65R15"),
            "C-ARCH-ACT": ("INACTIVE", "Automatic", "205/55 R16"),
            "C-ARCH-MNT": ("INACTIVE", "Automatic", "215/60 R17"),
            "C-ESTANDAR": ("ACTIVE", "Manual", None),
        }
        assert "car_tire" not in inspect(old_db).get_table_names()
        assert not _columns(old_db, "car") & {"agency_color", "financing_contract_number"}
