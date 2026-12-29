"""Tests for PGZ-129: partial update of a car and the dedicated status endpoint."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.errors.database import DBOperationError
from app.models.car import Associate
from tests.unit.conftest import IMAGES_PUBLIC_URL
from tests.unit.routers.test_car_router import BASE_PAYLOAD

ENDPOINT = "/pegazzo/management/cars"


@pytest.fixture
def created_car(authorized_client):
    """Create CAR-001 through the API and return its id."""
    response = authorized_client.post(ENDPOINT, json=BASE_PAYLOAD)
    assert response.status_code == 201
    return response.json()["id"]


OLD_UUID = "5d2e8f1a-3b4c-4d6e-8f9a-0b1c2d3e4f5a"
KEPT_UUID = "0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b"


def _image(car_id: str, folder: str, file_uuid: str) -> str:
    return f"{IMAGES_PUBLIC_URL}/{folder}/{car_id}/{file_uuid}.jpg"


def _future(days: int = 365) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


class TestUpdateCar:
    """PATCH /management/cars/{car_id}."""

    def test_update_several_fields(self, authorized_client, created_car):
        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"color": "Negro", "odometer": 1500, "features": {"ac": True}},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["color"] == "Negro"
        assert data["odometer"] == 1500
        assert data["features"] == {"ac": True}
        # Untouched fields keep their value
        assert data["make"] == "Toyota"
        assert data["status"] == "AVAILABLE"

    def test_update_does_not_change_status(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"color": "Azul", "status": "RENTED"})

        assert response.status_code == 200
        assert response.json()["status"] == "AVAILABLE"

    def test_update_same_vin_and_plate_of_the_car_is_allowed(self, authorized_client, created_car):
        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"vin": BASE_PAYLOAD["vin"], "plate": BASE_PAYLOAD["plate"]},
        )

        assert response.status_code == 200

    def test_update_vin_already_used_by_another_car(self, authorized_client, created_car):
        other = {**BASE_PAYLOAD, "id": "CAR-002", "vin": "2HGBH41JXMN109187", "plate": "XYZ-9999"}
        assert authorized_client.post(ENDPOINT, json=other).status_code == 201

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"vin": other["vin"]})

        assert response.status_code == 400
        assert "VIN" in response.json()["detail"]

    def test_update_plate_already_used_by_another_car(self, authorized_client, created_car):
        other = {**BASE_PAYLOAD, "id": "CAR-002", "vin": "2HGBH41JXMN109187", "plate": "XYZ-9999"}
        assert authorized_client.post(ENDPOINT, json=other).status_code == 201

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"plate": other["plate"]})

        assert response.status_code == 400
        assert "plate" in response.json()["detail"]

    def test_former_policy_fields_are_not_car_fields(self, authorized_client, created_car):
        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"policyExpirationDate": _future(400), "insuranceProviderId": 999, "policyType": "BASIC"},
        )

        assert response.status_code == 422
        assert "At least one field" in response.text

    def test_update_associate_must_exist(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"associateId": 999})

        assert response.status_code == 400
        assert "Associate" in response.json()["detail"]

    def test_update_associate_success(self, authorized_client, created_car):
        associate = Associate(id=2, name="Ana", surnames="Lopez", telephones=["+520000000001"])
        authorized_client.car_repo.associates.append(associate)

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"associateId": 2})

        assert response.status_code == 200
        car = authorized_client.car_repo.get_by_id(created_car)
        assert [a.id for a in car.associate] == [2]

    @pytest.mark.usefixtures("stored_uploads")
    def test_update_image_urls(self, authorized_client, created_car):
        agency = f"{IMAGES_PUBLIC_URL}/car_agency_image/{created_car}/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.jpg"
        photo = f"{IMAGES_PUBLIC_URL}/car_photo/{created_car}/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.jpg"

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"agencyImage": agency, "photos": [photo]})

        assert response.status_code == 200
        data = response.json()
        assert data["agencyImage"] == agency
        assert data["photos"] == [photo]

    @pytest.mark.usefixtures("stored_uploads")
    @pytest.mark.parametrize(
        ("field", "path"),
        [
            ("agencyImage", None),
            ("agencyImage", "car_agency_image/OTHER-CAR"),
            ("agencyImage", "car_photo/{car}"),
            ("photos", None),
            ("photos", "car_agency_image/{car}"),
        ],
    )
    def test_update_rejects_images_not_issued_for_the_car(self, authorized_client, created_car, field, path):
        url = (
            f"{IMAGES_PUBLIC_URL}/{path.format(car=created_car)}/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.jpg"
            if path
            else "https://img.example/a.png"
        )
        body = {field: [url] if field == "photos" else url}

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json=body)

        assert response.status_code == 400
        assert response.json()["code"] == "invalid_upload_reference"

    @pytest.mark.usefixtures("stored_uploads")
    @pytest.mark.parametrize(
        ("current", "field", "slot"),
        [
            ("agency_image", "photos", "car_agency_image"),
            ("photos", "agencyImage", "car_photo"),
        ],
    )
    def test_update_rejects_an_image_of_the_car_moved_to_another_slot(
        self,
        authorized_client,
        created_car,
        current,
        field,
        slot,
    ):
        url = f"{IMAGES_PUBLIC_URL}/{slot}/{created_car}/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.jpg"
        car = authorized_client.car_repo.get_by_id(created_car)
        setattr(car, current, [url] if current == "photos" else url)

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={field: [url] if field == "photos" else url})

        assert response.status_code == 400
        assert response.json()["code"] == "invalid_upload_reference"

    def test_update_checks_the_other_fields_before_the_storage(self, authorized_client, created_car, stored_uploads):
        photo = f"{IMAGES_PUBLIC_URL}/car_photo/{created_car}/0b6f3c9e-8d3a-4f6e-9b1a-2c4d5e6f7a8b.jpg"

        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"isFinancedLiquidated": False, "photos": [photo]},
        )

        assert response.status_code == 400
        assert "financing" in response.json()["detail"].lower()
        stored_uploads.head_image.assert_not_called()
        stored_uploads.delete_image.assert_not_called()

    def test_update_keeps_images_the_car_already_has(self, authorized_client, created_car):
        car = authorized_client.car_repo.get_by_id(created_car)
        car.photos = ["https://legacy.example/transferred.jpg"]

        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"photos": ["https://legacy.example/transferred.jpg"]},
        )

        assert response.status_code == 200

    def test_update_to_not_liquidated_requires_financing_data(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"isFinancedLiquidated": False})

        assert response.status_code == 400
        assert "financingAgency" not in response.json()["detail"]  # snake_case field names are reported
        assert "financing_agency" in response.json()["detail"]

    def test_update_to_not_liquidated_with_financing_data(self, authorized_client, created_car):
        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={
                "isFinancedLiquidated": False,
                "financingAgency": "Bank",
                "financingPurchaseDate": "2024-01-10",
                "financingTermMonths": 24,
                "financingRemainingAmount": 100000,
            },
        )

        assert response.status_code == 200
        assert response.json()["financingAgency"] == "Bank"

    def test_update_empty_body_is_rejected(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={})

        assert response.status_code == 422

    @pytest.mark.usefixtures("stored_uploads")
    def test_update_moves_the_images_the_car_no_longer_has(self, authorized_client, created_car, stored_uploads):
        car = authorized_client.car_repo.get_by_id(created_car)
        car.agency_image = _image(created_car, "car_agency_image", OLD_UUID)
        car.photos = [_image(created_car, "car_photo", OLD_UUID), _image(created_car, "car_photo", KEPT_UUID)]

        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"agencyImage": None, "photos": [_image(created_car, "car_photo", KEPT_UUID)]},
        )

        assert response.status_code == 200
        assert [c.args[0] for c in stored_uploads.soft_delete_image.call_args_list] == [
            _image(created_car, "car_agency_image", OLD_UUID),
            _image(created_car, "car_photo", OLD_UUID),
        ]

    @pytest.mark.usefixtures("stored_uploads")
    def test_update_reordering_the_photos_moves_nothing(self, authorized_client, created_car, stored_uploads):
        photos = [_image(created_car, "car_photo", OLD_UUID), _image(created_car, "car_photo", KEPT_UUID)]
        authorized_client.car_repo.get_by_id(created_car).photos = photos

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"photos": photos[::-1]})

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    @pytest.mark.usefixtures("stored_uploads")
    def test_update_keeps_an_image_referenced_by_another_record(self, authorized_client, created_car, stored_uploads):
        photo = _image(created_car, "car_photo", OLD_UUID)
        authorized_client.car_repo.get_by_id(created_car).photos = [photo]
        authorized_client.car_repo.referenced_urls.add(photo)

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"photos": None})

        assert response.status_code == 200
        stored_uploads.soft_delete_image.assert_not_called()

    @pytest.mark.usefixtures("stored_uploads")
    def test_update_moves_nothing_when_the_save_fails(self, authorized_client, created_car, stored_uploads, monkeypatch):
        authorized_client.car_repo.get_by_id(created_car).photos = [_image(created_car, "car_photo", OLD_UUID)]
        monkeypatch.setattr(
            authorized_client.car_repo,
            "update_car",
            MagicMock(side_effect=DBOperationError("Error updating car in the database")),
        )

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"photos": None})

        assert response.status_code == 500
        stored_uploads.soft_delete_image.assert_not_called()

    def test_update_null_clears_agency_image_and_photos(self, authorized_client, created_car):
        authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"agencyImage": "https://img.example/a.png", "photos": ["https://img.example/1.png"]},
        )

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"agencyImage": None, "photos": None})

        assert response.status_code == 200
        assert response.json()["agencyImage"] is None
        assert response.json()["photos"] is None

    def test_update_null_clears_financing_data_when_liquidated(self, authorized_client, created_car):
        authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={
                "isFinancedLiquidated": False,
                "financingAgency": "Bank",
                "financingPurchaseDate": "2024-01-10",
                "financingTermMonths": 24,
                "financingRemainingAmount": 100000,
            },
        )

        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={
                "isFinancedLiquidated": True,
                "financingAgency": None,
                "financingPurchaseDate": None,
                "financingTermMonths": None,
                "financingRemainingAmount": None,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["isFinancedLiquidated"] is True
        assert data["financingAgency"] is None
        assert data["financingTermMonths"] is None

    def test_update_null_on_required_field_is_rejected(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"vin": None})

        assert response.status_code == 422
        assert "vin" in str(response.json())

    def test_update_null_on_required_field_next_to_valid_one_is_not_ignored(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"color": "Azul", "make": None})

        assert response.status_code == 422
        assert authorized_client.car_repo.get_by_id(created_car).color != "Blue"

    def test_update_invalid_value_is_rejected(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"odometer": -1})

        assert response.status_code == 422

    def test_update_naive_datetime_is_rejected(self, authorized_client, created_car):
        response = authorized_client.patch(
            f"{ENDPOINT}/{created_car}",
            json={"batteryDate": "2099-01-01T00:00:00"},
        )

        assert response.status_code == 422

    def test_update_car_not_found(self, authorized_client):
        response = authorized_client.patch(f"{ENDPOINT}/NOPE", json={"color": "Azul"})

        assert response.status_code == 404

    def test_update_soft_deleted_car_is_not_found(self, authorized_client, created_car):
        authorized_client.car_repo.get_by_id(created_car).deleted_at = datetime.now(UTC)

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"color": "Azul"})

        assert response.status_code == 404

    def test_update_requires_auth(self, client):
        response = client.patch(f"{ENDPOINT}/CAR-001", json={"color": "Azul"})

        assert response.status_code == 401

    def test_update_forbidden_for_employee(self, employee_authorized_client):
        response = employee_authorized_client.patch(f"{ENDPOINT}/CAR-001", json={"color": "Azul"})

        assert response.status_code == 403

    def test_update_allowed_for_admin(self, admin_authorized_client):
        admin_authorized_client.post(ENDPOINT, json=BASE_PAYLOAD)

        response = admin_authorized_client.patch(f"{ENDPOINT}/CAR-001", json={"color": "Azul"})

        assert response.status_code == 200


class TestUpdateCarStatus:
    """PATCH /management/cars/{car_id}/status."""

    @pytest.mark.parametrize("new_status", ["AVAILABLE", "RENTED", "IN_REPAIR"])
    def test_update_status_valid_values(self, authorized_client, created_car, new_status):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/status", json={"status": new_status})

        assert response.status_code == 200
        assert response.json()["status"] == new_status

    def test_update_status_of_archived_car_is_rejected(self, authorized_client, created_car):
        assert authorized_client.patch(f"{ENDPOINT}/{created_car}/archive").status_code == 200

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/status", json={"status": "RENTED"})

        assert response.status_code == 400
        assert "archived" in response.json()["detail"]
        assert response.json()["code"] == "car_archived"
        assert authorized_client.car_repo.get_by_id(created_car).status == "ARCHIVED"

    def test_update_status_invalid_value(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/status", json={"status": "BROKEN"})

        assert response.status_code == 422

    def test_update_status_missing_body(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/status", json={})

        assert response.status_code == 422

    def test_update_status_car_not_found(self, authorized_client):
        response = authorized_client.patch(f"{ENDPOINT}/NOPE/status", json={"status": "RENTED"})

        assert response.status_code == 404

    def test_update_status_requires_auth(self, client):
        response = client.patch(f"{ENDPOINT}/CAR-001/status", json={"status": "RENTED"})

        assert response.status_code == 401

    def test_update_status_forbidden_for_employee(self, employee_authorized_client):
        response = employee_authorized_client.patch(f"{ENDPOINT}/CAR-001/status", json={"status": "RENTED"})

        assert response.status_code == 403
