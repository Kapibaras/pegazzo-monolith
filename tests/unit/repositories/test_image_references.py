from unittest.mock import patch

from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Query, Session

from app.repositories.image_references import image_in_use

URL = "https://pub.example.com/car_photo/CAR-001/a.jpg"


def _run(first_results):
    queries: list[str] = []
    results = iter(first_results)

    def capture(query):
        queries.append(str(query.statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})))
        return next(results)

    db = Session()
    with patch.object(Query, "first", capture):
        found = image_in_use(db, URL)
    db.close()
    return found, queries


class TestImageInUse:
    """The reference check looks at every car and driver, soft-deleted ones included."""

    def test_a_car_reference_is_found_without_checking_drivers(self):
        found, queries = _run([("CAR-002",)])

        assert found is True
        assert len(queries) == 1
        assert f"car.agency_image = '{URL}'" in queries[0]
        assert f"'{URL}' = ANY (car.photos)" in queries[0]
        assert "deleted_at" not in queries[0]

    def test_a_driver_reference_is_found(self):
        found, queries = _run([None, ("DRV-001",)])

        assert found is True
        assert f"driver.photo = '{URL}'" in queries[1]
        assert "deleted_at" not in queries[1]

    def test_no_reference(self):
        found, _ = _run([None, None])

        assert found is False
