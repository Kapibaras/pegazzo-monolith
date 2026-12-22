import logging

import pytest

from app.models.car import Car
from tests.unit.routers.test_car_insurance_policy_router import COLLECTION, ITEM, _body
from tests.unit.routers.test_car_router import BASE_PAYLOAD

CARS = "/pegazzo/management/cars"
DRIVERS = "/pegazzo/management/drivers"
FINANCED_PAYLOAD = {
    **BASE_PAYLOAD,
    "isFinancedLiquidated": False,
    "financingAgency": "Financiera Uno",
    "financingPurchaseDate": "2025-01-15",
    "financingTermMonths": 36,
    "financingRemainingAmount": 120000,
    "financingContractNumber": "CTR-001",
}


def _assert_requires_owner(response, *fields: str):
    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "field_requires_owner"
    for field in fields:
        assert field in body["detail"]


@pytest.fixture
def car_id(authorized_client):
    response = authorized_client.post(CARS, json=BASE_PAYLOAD)
    assert response.status_code == 201
    return response.json()["id"]


@pytest.fixture
def financed_car_id(authorized_client):
    response = authorized_client.post(CARS, json=FINANCED_PAYLOAD)
    assert response.status_code == 201
    return response.json()["id"]


@pytest.fixture
def policy_id(authorized_client):
    authorized_client.car_repo.cars.append(Car(id="CAR-1", make="Nissan", deleted_at=None))
    response = authorized_client.post(COLLECTION.format(car_id="CAR-1"), json=_body())
    assert response.status_code == 201
    return response.json()["id"]


class TestCarProtectedFields:
    """PATCH /management/cars/{car_id}: document-sourced fields are owner-only."""

    def test_admin_sending_the_stored_values_is_accepted(self, car_id, admin_authorized_client):
        body = {"plate": "abc 1234", "vin": BASE_PAYLOAD["vin"], "passengersNumber": 5, "legalOwnerName": "JUAN"}
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json=body)
        assert response.status_code == 200

    def test_admin_changing_document_fields_is_rejected_and_nothing_is_saved(self, car_id, admin_authorized_client):
        body = {"plate": "XYZ-9999", "billNumber": "BILL-999", "odometer": 1500}
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json=body)

        _assert_requires_owner(response, "plate", "billNumber")
        assert "odometer" not in response.json()["detail"]
        car = admin_authorized_client.get(f"{CARS}/{car_id}").json()
        assert car["plate"] == BASE_PAYLOAD["plate"]
        assert car["odometer"] == 0

    def test_admin_sending_a_same_value_keeps_the_stored_format(self, car_id, admin_authorized_client):
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"plate": "abc 1234", "odometer": 10})
        assert response.status_code == 200
        assert response.json()["plate"] == BASE_PAYLOAD["plate"]
        assert response.json()["odometer"] == 10

    def test_admin_liquidating_the_financing_cannot_clear_the_contract_number(
        self,
        financed_car_id,
        admin_authorized_client,
    ):
        response = admin_authorized_client.patch(f"{CARS}/{financed_car_id}", json={"isFinancedLiquidated": True})

        _assert_requires_owner(response, "financingContractNumber")
        car = admin_authorized_client.get(f"{CARS}/{financed_car_id}").json()
        assert car["financingContractNumber"] == "CTR-001"
        assert car["isFinancedLiquidated"] is False

    def test_owner_liquidating_the_financing_clears_the_contract_number(self, financed_car_id, authorized_client):
        response = authorized_client.patch(f"{CARS}/{financed_car_id}", json={"isFinancedLiquidated": True})
        assert response.status_code == 200
        assert response.json()["financingContractNumber"] is None

    def test_admin_sending_the_vin_of_another_car_gets_403_not_400(self, car_id, authorized_client, admin_authorized_client):
        other = {**BASE_PAYLOAD, "id": "CAR-002", "vin": "2HGBH41JXMN109187", "plate": "XYZ-9999"}
        assert authorized_client.post(CARS, json=other).status_code == 201

        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"vin": other["vin"]})
        _assert_requires_owner(response, "vin")

    def test_admin_restating_document_fields_still_gets_the_existing_400s(self, car_id, admin_authorized_client):
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"plate": "abc 1234", "associateId": 999})
        assert response.status_code == 400
        assert response.json().get("code") != "field_requires_owner"

    def test_admin_unliquidating_without_financing_data_gets_400(self, car_id, admin_authorized_client):
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"isFinancedLiquidated": False})
        assert response.status_code == 400
        assert response.json().get("code") != "field_requires_owner"

    def test_admin_editing_a_liquidated_car_without_contract_number_is_accepted(self, car_id, admin_authorized_client):
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"odometer": 5})
        assert response.status_code == 200
        assert response.json()["financingContractNumber"] is None

    def test_unknown_car_gets_404_before_403(self, admin_authorized_client):
        response = admin_authorized_client.patch(f"{CARS}/CAR-404", json={"plate": "XYZ-9999"})
        assert response.status_code == 404

    def test_admin_editing_a_manual_field_is_accepted(self, car_id, admin_authorized_client):
        response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"odometer": 1500, "color": "Negro"})
        assert response.status_code == 200
        assert response.json()["odometer"] == 1500

    def test_owner_changing_document_fields_is_accepted(self, car_id, authorized_client):
        response = authorized_client.patch(f"{CARS}/{car_id}", json={"plate": "XYZ-9999", "billNumber": "BILL-999"})
        assert response.status_code == 200
        assert response.json()["plate"] == "XYZ-9999"

    def test_rejected_values_are_not_logged(self, car_id, admin_authorized_client, caplog):
        with caplog.at_level(logging.DEBUG):
            response = admin_authorized_client.patch(f"{CARS}/{car_id}", json={"plate": "SECRET-1"})
        assert response.status_code == 403
        assert "SECRET-1" not in caplog.text
        assert "SECRET-1" not in response.text


class TestDriverProtectedFields:
    """PATCH /management/drivers/{driver_id}: name, surnames and CURP are owner-only."""

    def test_admin_sending_the_stored_values_is_accepted(self, admin_authorized_client):
        body = {"name": "luis", "surnames": "Garcia Lopez", "identificationNumber": "AAAA010101HDFXXX01"}
        response = admin_authorized_client.patch(f"{DRIVERS}/DRV-001", json=body)
        assert response.status_code == 200

    def test_admin_changing_the_curp_is_rejected(self, admin_authorized_client):
        response = admin_authorized_client.patch(
            f"{DRIVERS}/DRV-001",
            json={"identificationNumber": "BBBB020202MDFXXX02", "telephones": ["+525559876543"]},
        )

        _assert_requires_owner(response, "identificationNumber")
        driver = admin_authorized_client.get(f"{DRIVERS}/DRV-001").json()
        assert driver["identificationNumber"] == "AAAA010101HDFXXX01"
        assert driver["telephones"] == ["+521234567890"]

    def test_admin_changing_the_name_and_surnames_is_rejected_without_logging_them(self, admin_authorized_client, caplog):
        with caplog.at_level(logging.DEBUG):
            response = admin_authorized_client.patch(
                f"{DRIVERS}/DRV-001",
                json={"name": "SECRET-NAME", "surnames": "SECRET-SURNAMES"},
            )

        _assert_requires_owner(response, "name", "surnames")
        assert "SECRET-NAME" not in caplog.text
        assert "SECRET-SURNAMES" not in caplog.text
        assert admin_authorized_client.get(f"{DRIVERS}/DRV-001").json()["name"] == "Luis"

    def test_admin_sending_a_same_value_keeps_the_stored_format(self, admin_authorized_client):
        response = admin_authorized_client.patch(f"{DRIVERS}/DRV-001", json={"name": "LUIS", "surnames": "garcia lopez"})
        assert response.status_code == 200
        assert response.json()["name"] == "Luis"
        assert response.json()["surnames"] == "García López"

    def test_unknown_driver_gets_404_before_403(self, admin_authorized_client):
        response = admin_authorized_client.patch(f"{DRIVERS}/DRV-404", json={"name": "Pedro"})
        assert response.status_code == 404

    def test_owner_changing_the_name_is_accepted(self, authorized_client):
        response = authorized_client.patch(f"{DRIVERS}/DRV-001", json={"name": "Pedro"})
        assert response.status_code == 200
        assert response.json()["name"] == "Pedro"


class TestPolicyProtectedFields:
    """PATCH /management/cars/{car_id}/policies/{policy_id}: insurer, number and dates are owner-only."""

    def test_admin_sending_the_stored_values_is_accepted(self, policy_id, admin_authorized_client):
        body = {"insuranceProviderId": 1, "policyNumber": "pol 001", "agentName": "Mario Ruiz"}
        response = admin_authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy_id), json=body)
        assert response.status_code == 200
        assert response.json()["agentName"] == "Mario Ruiz"
        assert response.json()["policyNumber"] == "POL-001"

    def test_admin_changing_the_policy_number_and_dates_is_rejected(self, policy_id, admin_authorized_client):
        body = {"policyNumber": "POL-999", "expirationDate": "2099-01-31T00:00:00Z"}
        response = admin_authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy_id), json=body)

        _assert_requires_owner(response, "policyNumber", "expirationDate")
        assert admin_authorized_client.policy_repo.get_by_id(policy_id).policy_number == "POL-001"

    @pytest.mark.parametrize(
        ("body", "field"),
        [
            ({"insuranceProviderId": 2}, "insuranceProviderId"),
            ({"startDate": "2020-01-01T00:00:00Z"}, "startDate"),
        ],
    )
    def test_admin_changing_the_insurer_or_start_date_is_rejected(self, policy_id, admin_authorized_client, body, field):
        response = admin_authorized_client.patch(ITEM.format(car_id="CAR-1", policy_id=policy_id), json=body)
        _assert_requires_owner(response, field)

    def test_admin_sending_the_same_date_with_another_time_keeps_the_stored_time(self, policy_id, admin_authorized_client):
        stored = admin_authorized_client.policy_repo.get_by_id(policy_id).start_date
        other_time = stored.replace(hour=0 if stored.hour else 12)
        response = admin_authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy_id),
            json={"startDate": other_time.isoformat()},
        )
        assert response.status_code == 200
        assert admin_authorized_client.policy_repo.get_by_id(policy_id).start_date == stored

    def test_unknown_policy_gets_404_before_403(self, policy_id, admin_authorized_client):
        response = admin_authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy_id + 100),
            json={"policyNumber": "POL-999"},
        )
        assert response.status_code == 404

    def test_owner_changing_the_policy_number_is_accepted(self, policy_id, authorized_client):
        response = authorized_client.patch(
            ITEM.format(car_id="CAR-1", policy_id=policy_id),
            json={"policyNumber": "POL-999"},
        )
        assert response.status_code == 200
        assert response.json()["policyNumber"] == "POL-999"

    def test_admin_cannot_remove_a_policy(self, policy_id, admin_authorized_client):
        response = admin_authorized_client.delete(ITEM.format(car_id="CAR-1", policy_id=policy_id))
        assert response.status_code == 403
        assert admin_authorized_client.policy_repo.get_by_id(policy_id) is not None

    def test_owner_can_remove_a_policy(self, policy_id, authorized_client):
        response = authorized_client.delete(ITEM.format(car_id="CAR-1", policy_id=policy_id))
        assert response.status_code == 200
        assert authorized_client.policy_repo.get_by_id(policy_id) is None
