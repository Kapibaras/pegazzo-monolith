from unittest.mock import patch

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Query, Session

from app.enum.balance import SortOrder
from app.enum.crm import CarSortBy, CarStatus
from app.repositories.car import CarRepository


def _sql(query: Query) -> str:
    return str(query.statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


@pytest.fixture
def car_db():
    db = Session()
    queries: list[Query] = []

    def capture(query):
        queries.append(query)
        return []

    with patch.object(db, "execute"), patch.object(Query, "all", capture):
        yield db, queries
    db.close()


class TestArchivedFilter:
    """The archived listing filter is based on the ARCHIVED status."""

    def test_default_listing_excludes_archived_status(self, car_db):
        db, queries = car_db
        CarRepository(db).list_cars(None, None, None, False, CarSortBy.CREATED_AT, SortOrder.DESC, 10, 0)

        assert "car.status != 'ARCHIVED'" in _sql(queries[-1])

    def test_archived_listing_returns_archived_status(self, car_db):
        db, queries = car_db
        CarRepository(db).list_cars(None, None, None, True, CarSortBy.CREATED_AT, SortOrder.DESC, 10, 0)

        assert "car.status = 'ARCHIVED'" in _sql(queries[-1])

    def test_status_filter_is_combined(self, car_db):
        db, queries = car_db
        CarRepository(db).list_cars(CarStatus.RENTED, None, None, False, CarSortBy.STATUS, SortOrder.ASC, 10, 0)
        sql = _sql(queries[-1])

        assert "car.status = 'RENTED'" in sql
        assert "ORDER BY car.status ASC" in sql


class TestCarTires:
    """Tires of a car."""

    def test_get_car_tires_filters_by_car_and_orders_by_position(self, car_db):
        db, queries = car_db
        CarRepository(db).get_car_tires("CAR-001")
        sql = _sql(queries[-1])

        assert "car_tire.car_id = 'CAR-001'" in sql
        assert "ORDER BY car_tire.position" in sql
