from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from app.enum.crm import CarStatus
from app.models.car import Car, Insurance

COLLECTION = "/pegazzo/management/cars/{car_id}/policies"
ITEM = "/pegazzo/management/cars/{car_id}/policies/{policy_id}"


def _date(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def _body(**overrides) -> dict:
    return {
        "insuranceProviderId": 1,
        "policyNumber": "POL-001",
        "origin": "PLATFORM",
        "coveragePackage": "AMPLIA",
        "startDate": _date(-30),
        "expirationDate": _date(335),
        "agentName": "Laura Méndez",
        "agentPhone": " +52 (55) 1234-5678 ",
        "agentEmail": "Laura@Agentes.MX",
        **overrides,
    }


@pytest.fixture
def car(authorized_client):
    car = Car(id="CAR-1", make="Nissan", deleted_at=None)
    authorized_client.car_repo.cars.append(car)
    return car


def _create(client, car_id="CAR-1", **overrides) -> dict:
    response = client.post(COLLECTION.format(car_id=car_id), json=_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.usefixtures("car")
class TestCreatePolicy:
    """POST /management/cars/{car_id}/policies."""

    def test_first_policy_with_agent_contact(self, authorized_client):
        data = _create(authorized_client)

        assert data["insurer"] == {"id": 1, "name": "AXA", "email": None, "telephones": ["+521234567890"]}
        assert data["policyNumber"] == "POL-001"
        assert data["origin"] == "PLATFORM"
        assert data["coveragePackage"] == "AMPLIA"
        assert data["expiryStatus"] == "valid"
        assert data["agentName"] == "Laura Méndez"
        assert data["agentPhone"] == "+52 (55) 1234-5678"
        assert data["agentEmail"] == "laura@agentes.mx"

    def test_second_policy_of_any_origin_and_a_third_is_rejected(self, authorized_client):
        _create(authorized_client, origin="PARTICULAR")
        _create(authorized_client, origin="PARTICULAR", policyNumber="POL-002")

        response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body(policyNumber="POL-003"))

        assert response.status_code == 400
        assert response.json()["code"] == "car_policy_limit_reached"
        assert len(authorized_client.policy_repo.policies) == 2

    def test_the_limit_is_counted_under_a_lock_on_the_car(self, authorized_client):
        _create(authorized_client)

        assert authorized_client.policy_repo.locked_cars == ["CAR-1"]

    def test_only_the_required_fields(self, authorized_client):
        body = {"insuranceProviderId": 1, "policyNumber": "P", "origin": "PARTICULAR", "expirationDate": _date(10)}

        response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=body)

        assert response.status_code == 201
        data = response.json()
        assert data["startDate"] is None
        assert data["coveragePackage"] is None
        assert data["agentEmail"] is None
        assert data["expiryStatus"] == "expiring_soon"

    def test_car_not_found(self, authorized_client):
        response = authorized_client.post(COLLECTION.format(car_id="NOPE"), json=_body())

        assert response.status_code == 404

    def test_soft_deleted_car_is_not_found(self, authorized_client, car):
        car.deleted_at = datetime.now(UTC)

        response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body())

        assert response.status_code == 404

    def test_archived_car_is_rejected(self, authorized_client, car):
        car.status = CarStatus.ARCHIVED

        response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body())

        assert response.status_code == 400
        assert response.json()["code"] == "car_archived"
        assert authorized_client.policy_repo.policies == []

    def test_insurer_not_found(self, authorized_client):
        response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body(insuranceProviderId=99))

        assert response.status_code == 400
        assert "99" in response.json()["detail"]

    def test_expiration_in_the_past(self, authorized_client):
        response = authorized_client.post(
            COLLECTION.format(car_id="CAR-1"),
            json=_body(startDate=_date(-60), expirationDate=_date(-1)),
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "Policy expiration date must not be in the past"

    @pytest.mark.parametrize("start", [335, 400])
    def test_start_must_be_before_expiration(self, authorized_client, start):
        expiration = _date(335)
        start_date = expiration if start == 335 else _date(start)

        response = authorized_client.post(
            COLLECTION.format(car_id="CAR-1"),
            json=_body(startDate=start_date, expirationDate=expiration),
        )

        assert response.status_code == 400
        assert response.json()["code"] == "policy_start_not_before_expiration"

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("agentEmail", "laura@"),
            ("agentPhone", "12-34"),
            ("agentPhone", "tel. 5512345678"),
            ("origin", "Plataforma"),
            ("policyNumber", "P" * 31),
            ("coveragePackage", "A" * 51),
            ("expirationDate", "2099-01-01T00:00:00"),
        ],
    )
    def test_invalid_fields(self, authorized_client, field, value):
        response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body(**{field: value}))

        assert response.status_code == 422

    def test_employee_is_forbidden(self, employee_authorized_client):
        response = employee_authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body())

        assert response.status_code == 403

    def test_admin_can_create(self, admin_authorized_client):
        response = admin_authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body())

        assert response.status_code == 201

    def test_unauthenticated(self, client):
        response = client.post(COLLECTION.format(car_id="CAR-1"), json=_body())

        assert response.status_code == 401


@pytest.mark.usefixtures("car")
class TestUpdatePolicy:
    """PATCH /management/cars/{car_id}/policies/{policy_id}."""

    def test_edit_agent_contact_of_an_expired_policy(self, authorized_client):
        policy = _create(authorized_client)
        authorized_client.policy_repo.get_by_id(policy["id"]).expiration_date = datetime.now(UTC) - timedelta(days=5)

        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy["id"]),
            json={"agentPhone": "55 8765 4321", "agentEmail": None},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["agentPhone"] == "55 8765 4321"
        assert data["agentEmail"] is None
        assert data["expiryStatus"] == "expired"

    def test_change_insurer_and_origin(self, authorized_client):
        authorized_client.car_repo.insurances.append(Insurance(id=2, name="GNP", telephones=[]))
        policy = _create(authorized_client)

        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy["id"]),
            json={"insuranceProviderId": 2, "origin": "PARTICULAR"},
        )

        assert response.status_code == 200
        assert response.json()["insurer"]["name"] == "GNP"
        assert response.json()["origin"] == "PARTICULAR"

    def test_insurer_not_found(self, authorized_client):
        policy = _create(authorized_client)

        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy["id"]),
            json={"insuranceProviderId": 99},
        )

        assert response.status_code == 400

    def test_sent_expiration_in_the_past(self, authorized_client):
        policy = _create(authorized_client)

        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy["id"]),
            json={"startDate": _date(-60), "expirationDate": _date(-1)},
        )

        assert response.status_code == 400

    def test_start_is_checked_against_the_stored_expiration(self, authorized_client):
        policy = _create(authorized_client)

        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy["id"]),
            json={"startDate": _date(400)},
        )

        assert response.status_code == 400
        assert response.json()["code"] == "policy_start_not_before_expiration"

    def test_expiration_is_checked_against_the_stored_start(self, authorized_client):
        policy = _create(authorized_client, startDate=_date(100), expirationDate=_date(300))

        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy["id"]),
            json={"expirationDate": _date(50)},
        )

        assert response.status_code == 400

    @pytest.mark.parametrize("field", ["policyNumber", "origin", "expirationDate", "insuranceProviderId"])
    def test_required_fields_cannot_be_null(self, authorized_client, field):
        policy = _create(authorized_client)

        response = authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy["id"]), json={field: None})

        assert response.status_code == 422

    def test_empty_body(self, authorized_client):
        policy = _create(authorized_client)

        response = authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy["id"]), json={})

        assert response.status_code == 422

    def test_archived_car_is_rejected(self, authorized_client, car):
        policy = _create(authorized_client)
        car.status = CarStatus.ARCHIVED

        response = authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy["id"]), json={"agentName": "X"})

        assert response.status_code == 400
        assert response.json()["code"] == "car_archived"
        assert authorized_client.policy_repo.get_by_id(policy["id"]).agent_name == "Laura Méndez"

    def test_policy_of_another_car_is_not_found(self, authorized_client):
        authorized_client.car_repo.cars.append(Car(id="CAR-2", deleted_at=None))
        policy = _create(authorized_client, car_id="CAR-2")

        response = authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy["id"]), json={"agentName": "X"})

        assert response.status_code == 404

    def test_employee_is_forbidden(self, employee_authorized_client):
        response = employee_authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=1), json={"agentName": "X"})

        assert response.status_code == 403


@pytest.mark.usefixtures("car")
class TestDeletePolicy:
    """DELETE /management/cars/{car_id}/policies/{policy_id}."""

    def test_delete_frees_a_slot(self, authorized_client):
        first = _create(authorized_client)
        _create(authorized_client, policyNumber="POL-002")

        response = authorized_client.delete(ITEM.format(car_id="CAR-1", policy_id=first["id"]))

        assert response.status_code == 200
        assert "removed" in response.json()["message"]
        _create(authorized_client, policyNumber="POL-003")

    def test_archived_car_is_rejected(self, authorized_client, car):
        policy = _create(authorized_client)
        car.status = CarStatus.ARCHIVED

        response = authorized_client.delete(ITEM.format(car_id="CAR-1", policy_id=policy["id"]))

        assert response.status_code == 400
        assert response.json()["code"] == "car_archived"
        assert authorized_client.policy_repo.get_by_id(policy["id"]) is not None

    def test_not_found(self, authorized_client):
        response = authorized_client.delete(ITEM.format(car_id="CAR-1", policy_id=99))

        assert response.status_code == 404

    def test_employee_is_forbidden(self, employee_authorized_client):
        response = employee_authorized_client.delete(ITEM.format(car_id="CAR-1", policy_id=1))

        assert response.status_code == 403


class TestCarDetailPolicies:
    """The car detail lists its policies instead of the insurance block."""

    def test_detail_lists_each_policy_with_its_expiry_status(self, authorized_client):
        authorized_client.post(
            "/pegazzo/management/cars",
            json={
                "id": "CAR-9",
                "make": "Toyota",
                "model": "Corolla",
                "year": "2024",
                "color": "Blanco",
                "bodyType": "Sedan",
                "engineType": "Gasoline",
                "transmission": "TA",
                "vin": "1HGBH41JXMN109999",
                "plate": "ABC-9999",
                "engineSerialNumber": "ENG-1",
                "odometer": 0,
                "doorsNumber": 4,
                "passengersNumber": 5,
                "unitBillingValue": 300000,
                "billNumber": "BILL-1",
                "batteryModel": "B",
                "batterySerialNumber": "BS",
                "batteryDate": _date(30),
                "legalOwnerName": "Juan",
                "legalOwnerSurnames": "Pérez",
                "isFinancedLiquidated": True,
                "features": {},
                "details": {},
            },
        )
        authorized_client.car_repo.get_by_id("CAR-9").associate = []
        _create(authorized_client, car_id="CAR-9", origin="PLATFORM", expirationDate=_date(10))
        _create(authorized_client, car_id="CAR-9", origin="PARTICULAR", policyNumber="POL-002", expirationDate=_date(200))

        with patch("app.services.car.r2.generate_document_read_url", return_value="https://r2.example/doc"):
            response = authorized_client.get("/pegazzo/management/cars/CAR-9")

        assert response.status_code == 200
        policies = response.json()["policies"]
        assert [(p["origin"], p["policyNumber"], p["expiryStatus"]) for p in policies] == [
            ("PLATFORM", "POL-001", "expiring_soon"),
            ("PARTICULAR", "POL-002", "valid"),
        ]
        assert policies[0]["insurer"]["name"] == "AXA"
        assert policies[0]["agentEmail"] == "laura@agentes.mx"
