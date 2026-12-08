from unittest.mock import patch

import pytest
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Query, Session

from app.enum.balance import SortOrder
from app.enum.crm import CarSortBy, DriverSortBy
from app.repositories.associate import AssociateRepository
from app.repositories.car import CarRepository
from app.repositories.driver import DriverRepository
from app.repositories.insurance import InsuranceRepository
from app.repositories.search import escape_like, looks_like_folio


def _sql(query: Query) -> str:
    return str(query.statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


@pytest.fixture
def search_db():
    db = Session()
    queries: list[Query] = []

    def capture(query):
        queries.append(query)
        return []

    with patch.object(db, "execute") as execute, patch.object(Query, "all", capture):
        yield db, execute, queries
    db.close()


def _list_cars(search_db, search: str | None, associate_id: int | None = None) -> Query:
    db, _, queries = search_db
    CarRepository(db).list_cars(None, search, None, False, CarSortBy.CREATED_AT, SortOrder.DESC, 10, 0, associate_id)
    return queries[-1]


def _list_drivers(search_db, search: str | None) -> Query:
    db, _, queries = search_db
    DriverRepository(db).list_drivers(None, search, False, DriverSortBy.CREATED_AT, SortOrder.DESC, 10, 0)
    return queries[-1]


class TestEscapeLike:
    """LIKE wildcard escaping."""

    def test_escapes_wildcards_and_backslash(self):
        assert escape_like("A%B_C\\D") == "A\\%B\\_C\\\\D"

    def test_plain_text_unchanged(self):
        assert escape_like("VRS(TA)") == "VRS(TA)"


class TestLooksLikeFolio:
    """Folio detection used to rank id matches."""

    @pytest.mark.parametrize("text", ["US-GDR", "VRS(TA)", "0002", "CD-ANA"])
    def test_folio_like(self, text):
        assert looks_like_folio(text) is True

    @pytest.mark.parametrize("text", ["ana", "Rio", "nissan versa", "VRS"])
    def test_plain_text(self, text):
        assert looks_like_folio(text) is False


def _case_order(sql: str, first: str, second: str) -> bool:
    case_sql = sql[sql.index("CASE") :]
    return case_sql.index(first) < case_sql.index(second)


class TestCarSearchQuery:
    """SQL built by the car search."""

    def test_search_requires_a_match(self, search_db):
        sql = _sql(_list_cars(search_db, "BMW"))

        assert "car.id ILIKE '%%BMW%%'" in sql
        assert "car.model %%> 'BMW'" in sql
        assert "car.make %%> 'BMW'" in sql
        assert "> 0" in sql

    def test_search_sets_similarity_threshold(self, search_db):
        _list_cars(search_db, "versa")

        execute = search_db[1]
        execute.assert_called_once()
        assert "set_config" in str(execute.call_args.args[0])

    def test_without_search_does_not_set_threshold(self, search_db):
        _list_cars(search_db, None)

        search_db[1].assert_not_called()

    def test_search_escapes_wildcards(self, search_db):
        query = _list_cars(search_db, "CD_0%")
        params = set(query.statement.compile(dialect=postgresql.dialect()).params.values())

        assert {"CD\\_0\\%", "CD\\_0\\%%", "%CD\\_0\\%%"} <= params

    def test_plain_text_ranks_model_before_id_prefix(self, search_db):
        sql = _sql(_list_cars(search_db, "Rio"))

        assert _case_order(sql, "car.model %%> 'Rio'", "car.id ILIKE 'Rio%%'")

    def test_folio_like_text_ranks_id_prefix_before_model(self, search_db):
        sql = _sql(_list_cars(search_db, "US-RIO"))

        assert _case_order(sql, "car.id ILIKE 'US-RIO%%'", "car.model %%> 'US-RIO'")

    def test_associate_filter(self, search_db):
        sql = _sql(_list_cars(search_db, None, associate_id=7))

        assert "associate_car.associate_id = 7" in sql


class TestDriverSearchQuery:
    """SQL built by the driver search."""

    def test_search_requires_a_match(self, search_db):
        sql = _sql(_list_drivers(search_db, "CD-001"))

        assert "driver.id ILIKE 'CD-001'" in sql
        assert "driver.id ILIKE 'CD-001%%'" in sql
        assert "driver.surnames %%> 'CD-001'" in sql
        assert "driver.name %%> 'CD-001'" in sql
        assert "> 0" in sql
        assert _case_order(sql, "driver.id ILIKE 'CD-001%%'", "driver.surnames %%> 'CD-001'")
        search_db[1].assert_called_once()

    def test_plain_text_ranks_surnames_before_id_prefix(self, search_db):
        sql = _sql(_list_drivers(search_db, "ana"))

        assert _case_order(sql, "driver.surnames %%> 'ana'", "driver.id ILIKE 'ana%%'")


class TestCatalogSearchQuery:
    """Associate and insurance searches match wildcards literally."""

    def test_associate_search_escapes_wildcards(self, search_db):
        db, _, queries = search_db
        AssociateRepository(db).list_all(search="a_%")
        params = set(queries[-1].statement.compile(dialect=postgresql.dialect()).params.values())
        sql = str(queries[-1].statement.compile(dialect=sqlite.dialect()))

        assert params == {"%a\\_\\%%"}
        assert sql.count("ESCAPE '\\'") == 2

    def test_insurance_search_escapes_wildcards(self, search_db):
        db, _, queries = search_db
        InsuranceRepository(db).list_all(search="a_%")
        params = set(queries[-1].statement.compile(dialect=postgresql.dialect()).params.values())
        sql = str(queries[-1].statement.compile(dialect=sqlite.dialect()))

        assert params == {"%a\\_\\%%"}
        assert "ESCAPE '\\'" in sql
