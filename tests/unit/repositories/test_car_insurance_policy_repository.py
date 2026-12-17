from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.errors.database import DBOperationError
from app.models.car import Car
from app.models.car_insurance_policy import CarInsurancePolicy
from app.repositories.car_insurance_policy import CarInsurancePolicyRepository
from app.repositories.insurance import InsuranceRepository


class _PgError(Exception):
    def __init__(self, constraint_name: str):
        super().__init__("duplicate key value violates unique constraint")
        self.diag = type("Diag", (), {"constraint_name": constraint_name})()


@pytest.fixture
def policy_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    CarInsurancePolicy.__table__.create(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _policy(car_id: str, insurer_id: int, number: str = "POL") -> CarInsurancePolicy:
    return CarInsurancePolicy(
        car_id=car_id,
        insurance_provider_id=insurer_id,
        policy_number=number,
        origin="PARTICULAR",
        expiration_date=datetime(2030, 1, 1, tzinfo=UTC),
    )


class TestPolicyRepository:
    """Policies of a car stored in SQLite."""

    def test_create_count_update_and_delete(self, policy_db):
        repository = CarInsurancePolicyRepository(policy_db)
        first = repository.create(_policy("CAR-1", 1, "POL-1"))
        repository.create(_policy("CAR-1", 2, "POL-2"))
        repository.create(_policy("CAR-2", 1))

        assert repository.count_for_car("CAR-1") == 2
        first.agent_name = "Laura"
        assert repository.update(first).agent_name == "Laura"
        repository.delete(first)
        assert repository.get_by_id(first.id) is None
        assert repository.count_for_car("CAR-1") == 1

    def test_count_with_lock_locks_the_car_row(self):
        db = MagicMock()
        car_query, count_query = MagicMock(), MagicMock()
        count_query.filter.return_value.scalar.return_value = 1
        db.query.side_effect = [car_query, count_query]

        assert CarInsurancePolicyRepository(db).count_for_car("CAR-1", lock=True) == 1
        assert db.query.call_args_list[0].args == (Car,)
        car_query.filter.return_value.with_for_update.return_value.first.assert_called_once()

    @pytest.mark.parametrize("method", ["create", "update", "delete"])
    def test_database_errors_are_rolled_back(self, method):
        db = MagicMock()
        db.commit.side_effect = RuntimeError("boom")

        with pytest.raises(DBOperationError):
            getattr(CarInsurancePolicyRepository(db), method)(_policy("CAR-1", 1))
        db.rollback.assert_called_once()


class TestInsurerPolicyQueries:
    """Insurer queries answered from the policies table."""

    def test_counts_distinct_cars_per_insurer(self, policy_db):
        policies = CarInsurancePolicyRepository(policy_db)
        policies.create(_policy("CAR-1", 1, "A"))
        policies.create(_policy("CAR-1", 1, "B"))
        policies.create(_policy("CAR-2", 1))
        policies.create(_policy("CAR-3", 2))
        repository = InsuranceRepository(policy_db)

        assert repository.count_cars_by_insurer([1, 2, 3]) == {1: 2, 2: 1}
        assert repository.count_cars_by_insurer([]) == {}

    def test_insurer_in_use_by_a_policy(self, policy_db):
        CarInsurancePolicyRepository(policy_db).create(_policy("CAR-1", 1))
        repository = InsuranceRepository(policy_db)

        assert repository.is_used_by_policy(1) is True
        assert repository.is_used_by_policy(2) is False

    def test_name_lookup_ignores_case(self):
        queries: list[Query] = []

        def capture(query):
            queries.append(query)

        with patch.object(Query, "first", capture):
            InsuranceRepository(Session()).get_by_name("QUALITAS")

        sql = str(queries[0].statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        assert "lower(insurance.name) = 'qualitas'" in sql

    @pytest.mark.parametrize("method", ["create", "update"])
    def test_duplicated_name_is_raised_after_rollback(self, method):
        db = MagicMock()
        db.commit.side_effect = IntegrityError("INSERT", {}, Exception("uq_insurance_name_lower"))

        with pytest.raises(IntegrityError):
            getattr(InsuranceRepository(db), method)(MagicMock())
        db.rollback.assert_called_once()

    @pytest.mark.parametrize("method", ["create", "update"])
    def test_duplicated_name_is_read_from_the_constraint_name(self, method):
        db = MagicMock()
        db.commit.side_effect = IntegrityError("INSERT", {}, _PgError("uq_insurance_name_lower"))

        with pytest.raises(IntegrityError):
            getattr(InsuranceRepository(db), method)(MagicMock())

    @pytest.mark.parametrize("method", ["create", "update"])
    @pytest.mark.parametrize("orig", [Exception("insurance_pkey"), _PgError("insurance_pkey")])
    def test_any_other_integrity_error_is_a_logged_database_error(self, method, orig):
        db = MagicMock()
        db.commit.side_effect = IntegrityError("INSERT", {}, orig)

        with patch("app.repositories.insurance.logger") as logger, pytest.raises(DBOperationError):
            getattr(InsuranceRepository(db), method)(MagicMock())
        db.rollback.assert_called_once()
        logger.error.assert_called_once()
