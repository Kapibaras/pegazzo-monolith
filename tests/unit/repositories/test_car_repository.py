from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.enum.balance import SortOrder
from app.enum.crm import CarSortBy, CarStatus
from app.models.car_tire import CarTire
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


@pytest.fixture
def tire_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    CarTire.__table__.create(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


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


class TestCarTireTable:
    """car_tire rows stored in a real database."""

    def test_get_car_tires_returns_only_that_car_in_position_order(self, tire_db):
        tire_db.add_all([CarTire(car_id="CAR-001", position=p) for p in ("RR", "FL", "RL", "FR")])
        tire_db.add(CarTire(car_id="CAR-002", position="FL"))
        tire_db.commit()

        tires = CarRepository(tire_db).get_car_tires("CAR-001")

        assert [t.position for t in tires] == ["FL", "FR", "RL", "RR"]

    def test_same_position_twice_for_a_car_is_rejected(self, tire_db):
        tire_db.add_all([CarTire(car_id="CAR-001", position="FL"), CarTire(car_id="CAR-001", position="FL")])

        with pytest.raises(IntegrityError):
            tire_db.commit()

    def test_same_position_on_different_cars_is_allowed(self, tire_db):
        tire_db.add_all([CarTire(car_id="CAR-001", position="FL"), CarTire(car_id="CAR-002", position="FL")])
        tire_db.commit()

        assert tire_db.query(CarTire).count() == 2

    @pytest.mark.parametrize(("mileage", "accepted"), [(-1, False), (0, True), (None, True)])
    def test_mileage_cannot_be_negative(self, tire_db, mileage, accepted):
        tire_db.add(CarTire(car_id="CAR-001", position="FL", mileage_km=mileage))

        if accepted:
            tire_db.commit()
        else:
            with pytest.raises(IntegrityError):
                tire_db.commit()
