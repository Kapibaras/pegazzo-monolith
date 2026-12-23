import importlib.util  # noqa: I001, RUF100
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text

_MIGRATION_PATH = Path(__file__).parents[3] / "alembic" / "versions" / "d7a3e5c1b9f4_car_identity_section.py"
_FILLED = {
    "passengers_number": 5,
    "unit_billing_value": 300000,
    "bill_number": "BILL-1",
    "battery_model": "B",
    "battery_serial_number": "BS",
    "battery_date": "2026-01-01",
    "is_financed_liquidated": True,
}


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("car_identity_section_pgz_183", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def new_db():
    engine = create_engine("sqlite://")
    columns = ", ".join(f"{name} VARCHAR(30)" for name in _FILLED)
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE car (id VARCHAR(30) PRIMARY KEY, {columns})"))
    return engine


def _insert(engine, car_id: str, **values) -> None:
    row = {"id": car_id, **_FILLED, **values}
    with engine.begin() as conn:
        conn.execute(text(f"INSERT INTO car ({', '.join(row)}) VALUES ({', '.join(f':{k}' for k in row)})"), row)


def _downgrade(migration, engine) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()


def test_revision_hangs_from_previous_head(migration):
    assert migration.down_revision == "c4e9b2f7a1d3"


@pytest.mark.parametrize("column", list(_FILLED))
def test_downgrade_lists_the_cars_it_cannot_keep(migration, new_db, column):
    _insert(new_db, "C-KEEP")
    _insert(new_db, "C-BLOCK", **{column: None})

    with pytest.raises(RuntimeError, match="C-BLOCK") as exc:
        _downgrade(migration, new_db)
    assert "C-KEEP" not in str(exc.value)
