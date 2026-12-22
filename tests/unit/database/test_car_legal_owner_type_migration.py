import importlib.util  # noqa: I001, RUF100
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text

_MIGRATION_PATH = Path(__file__).parents[3] / "alembic" / "versions" / "c4e9b2f7a1d3_car_legal_owner_type.py"


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("car_legal_owner_type_pgz_207", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def new_db():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE car (id VARCHAR(30) PRIMARY KEY, legal_owner_type VARCHAR(10) NOT NULL, "
                "legal_owner_name VARCHAR(150) NOT NULL, legal_owner_surnames VARCHAR(100))",
            ),
        )
    return engine


def _insert(engine, car_id: str, owner_type: str, name: str, surnames: str | None) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO car VALUES (:id, :type, :name, :surnames)"),
            {"id": car_id, "type": owner_type, "name": name, "surnames": surnames},
        )


def _downgrade(migration, engine) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()


def test_revision_hangs_from_previous_head(migration):
    assert migration.down_revision == "a8e4c2f6d9b1"


@pytest.mark.parametrize(
    ("owner_type", "name", "surnames"),
    [("COMPANY", "Transportes del Norte S.A. de C.V.", None), ("PERSON", "A" * 51, "Flores")],
    ids=["company owner", "long name"],
)
def test_downgrade_lists_the_cars_it_cannot_keep(migration, new_db, owner_type, name, surnames):
    _insert(new_db, "C-KEEP", "PERSON", "Ana", "Flores")
    _insert(new_db, "C-BLOCK", owner_type, name, surnames)

    with pytest.raises(RuntimeError, match="C-BLOCK") as exc:
        _downgrade(migration, new_db)
    assert "C-KEEP" not in str(exc.value)
