"""Tests for PGZ-178: car statuses, transmission, color, agency color, financing contract number, tires and notes."""

from unittest.mock import patch

import pytest

from app.models.car_tire import CarTire
from tests.unit.routers.test_car_router import BASE_PAYLOAD

ENDPOINT = "/pegazzo/management/cars"

FINANCED = {
    "isFinancedLiquidated": False,
    "financingAgency": "BBVA",
    "financingPurchaseDate": "2024-01-15",
    "financingTermMonths": 36,
    "financingRemainingAmount": 120000,
}


@pytest.fixture
def created_car(authorized_client):
    """Create CAR-001 through the API and return its id."""
    response = authorized_client.post(ENDPOINT, json=BASE_PAYLOAD)
    assert response.status_code == 201
    return response.json()["id"]


def _create(client, **overrides):
    return client.post(ENDPOINT, json={**BASE_PAYLOAD, **overrides})


def _detail(client, car_id: str) -> dict:
    client.car_repo.get_by_id(car_id).insurance_provider = client.car_repo.insurances[0]
    with patch("app.services.car.r2.generate_document_read_url", return_value="https://r2.example/doc"):
        response = client.get(f"{ENDPOINT}/{car_id}")
    assert response.status_code == 200
    return response.json()


class TestCarColor:
    """Color validated against the finite list when it is sent."""

    @pytest.mark.parametrize(("sent", "stored"), [("Café", "Café"), ("cafe", "Café"), ("  NEGRO ", "Negro")])
    def test_create_stores_canonical_color(self, authorized_client, sent, stored):
        response = _create(authorized_client, color=sent)

        assert response.status_code == 201
        assert response.json()["color"] == stored

    def test_create_rejects_color_outside_the_list(self, authorized_client):
        response = _create(authorized_client, color="White")

        assert response.status_code == 422
        assert "Color must be one of" in response.json()["detail"]

    def test_patch_rejects_color_outside_the_list(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"color": "Turquesa"})

        assert response.status_code == 422

    def test_patch_of_other_fields_keeps_legacy_color(self, authorized_client, created_car):
        authorized_client.car_repo.get_by_id(created_car).color = "White"

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"odometer": 1200})

        assert response.status_code == 200
        assert response.json()["color"] == "White"


class TestAgencyColor:
    """Agency color normalized on save."""

    def test_create_normalizes_agency_color(self, authorized_client):
        response = _create(authorized_client, agencyColor="  gris   plata ")

        assert response.status_code == 201
        assert response.json()["agencyColor"] == "Gris Plata"

    def test_patch_normalizes_agency_color(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"agencyColor": "ROJO cristal"})

        assert response.status_code == 200
        assert response.json()["agencyColor"] == "Rojo Cristal"

    def test_blank_agency_color_is_rejected(self, authorized_client):
        response = _create(authorized_client, agencyColor="   ")

        assert response.status_code == 422

    def test_patch_null_clears_agency_color(self, authorized_client):
        car_id = _create(authorized_client, agencyColor="Azul").json()["id"]

        response = authorized_client.patch(f"{ENDPOINT}/{car_id}", json={"agencyColor": None})

        assert response.status_code == 200
        assert response.json()["agencyColor"] is None


class TestTransmission:
    """Transmission is one of TM, TA or TA_CVT."""

    @pytest.mark.parametrize("transmission", ["TM", "TA", "TA_CVT"])
    def test_create_accepts_transmission_codes(self, authorized_client, transmission):
        response = _create(authorized_client, transmission=transmission)

        assert response.status_code == 201
        assert response.json()["transmission"] == transmission

    @pytest.mark.parametrize("transmission", ["Automatic", "CVT", "ta"])
    def test_create_rejects_other_values(self, authorized_client, transmission):
        assert _create(authorized_client, transmission=transmission).status_code == 422

    def test_patch_rejects_invalid_transmission(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"transmission": "Manual"})

        assert response.status_code == 422


class TestRemovedFields:
    """unit_value and the RPV fields no longer exist."""

    def test_removed_fields_are_ignored_and_not_returned(self, authorized_client):
        response = _create(
            authorized_client,
            unitValue=250000,
            publicVehicleRegistry="REG-001",
            altaPublicVehicleRegistry="2026-01-01T00:00:00Z",
            tireSpecification="195/65R15",
        )

        assert response.status_code == 201
        data = response.json()
        for field in ("unitValue", "publicVehicleRegistry", "altaPublicVehicleRegistry", "tireSpecification"):
            assert field not in data
        assert data["unitBillingValue"] == BASE_PAYLOAD["unitBillingValue"]


class TestFinancingContractNumber:
    """Optional contract number, cleared when the car is liquidated."""

    def test_stored_when_financed(self, authorized_client):
        response = _create(authorized_client, **FINANCED, financingContractNumber="CTR-2024-001")

        assert response.status_code == 201
        assert response.json()["financingContractNumber"] == "CTR-2024-001"

    def test_optional_when_financed(self, authorized_client):
        response = _create(authorized_client, **FINANCED)

        assert response.status_code == 201
        assert response.json()["financingContractNumber"] is None

    def test_dropped_when_created_liquidated(self, authorized_client):
        response = _create(authorized_client, financingContractNumber="CTR-2024-001")

        assert response.status_code == 201
        assert response.json()["financingContractNumber"] is None

    def test_cleared_when_patch_liquidates_the_car(self, authorized_client):
        car_id = _create(authorized_client, **FINANCED, financingContractNumber="CTR-2024-001").json()["id"]

        response = authorized_client.patch(f"{ENDPOINT}/{car_id}", json={"isFinancedLiquidated": True})

        assert response.status_code == 200
        assert response.json()["financingContractNumber"] is None

    def test_patch_on_liquidated_car_does_not_store_it(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"financingContractNumber": "CTR-9"})

        assert response.status_code == 200
        assert response.json()["financingContractNumber"] is None

    def test_patch_on_financed_car_updates_it(self, authorized_client):
        car_id = _create(authorized_client, **FINANCED).json()["id"]

        response = authorized_client.patch(f"{ENDPOINT}/{car_id}", json={"financingContractNumber": "CTR-9"})

        assert response.status_code == 200
        assert response.json()["financingContractNumber"] == "CTR-9"

    def test_too_long_is_rejected(self, authorized_client):
        assert _create(authorized_client, **FINANCED, financingContractNumber="X" * 51).status_code == 422


class TestStatuses:
    """AVAILABLE on creation, ARCHIVED only through the archive endpoint."""

    def test_status_endpoint_rejects_archived_with_code(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/status", json={"status": "ARCHIVED"})

        assert response.status_code == 400
        assert response.json()["code"] == "car_status_not_assignable"
        assert authorized_client.car_repo.get_by_id(created_car).status == "AVAILABLE"

    def test_archive_sets_archived_status_and_timestamp(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/archive")

        assert response.status_code == 200
        assert response.json()["status"] == "ARCHIVED"
        assert response.json()["archivedAt"] is not None

    def test_unarchive_always_returns_to_available(self, authorized_client, created_car):
        authorized_client.patch(f"{ENDPOINT}/{created_car}/status", json={"status": "IN_REPAIR"})
        authorized_client.patch(f"{ENDPOINT}/{created_car}/archive")

        response = authorized_client.patch(f"{ENDPOINT}/{created_car}/unarchive")

        assert response.status_code == 200
        assert response.json()["status"] == "AVAILABLE"
        assert response.json()["archivedAt"] is None

    def test_archived_status_is_listed_only_with_archived_true(self, authorized_client, created_car):
        authorized_client.patch(f"{ENDPOINT}/{created_car}/archive")

        default = authorized_client.get(ENDPOINT, params={"status": "ARCHIVED"}).json()
        archived = authorized_client.get(ENDPOINT, params={"status": "ARCHIVED", "archived": True}).json()

        assert default["cars"] == []
        assert [c["id"] for c in archived["cars"]] == [created_car]

    def test_list_sorted_by_status(self, authorized_client):
        for i, status in enumerate(["RENTED", "AVAILABLE", "IN_REPAIR"]):
            car_id = _create(authorized_client, id=f"CAR-00{i}", vin=f"VIN0000000000000{i}", plate=f"PLT-00{i}").json()["id"]
            authorized_client.patch(f"{ENDPOINT}/{car_id}/status", json={"status": status})

        response = authorized_client.get(ENDPOINT, params={"sortBy": "status", "sortOrder": "asc"})

        assert [c["status"] for c in response.json()["cars"]] == ["AVAILABLE", "IN_REPAIR", "RENTED"]

    def test_list_rejects_old_status_values(self, authorized_client):
        assert authorized_client.get(ENDPOINT, params={"status": "ACTIVE"}).status_code == 422


class TestTiresAndNotes:
    """Tires sorted by position and notes at the top level of the car responses."""

    def test_detail_returns_tires_sorted_by_position(self, authorized_client, created_car):
        authorized_client.car_repo.get_by_id(created_car).tires = [
            CarTire(position=position, brand="Michelin", mileage_km=1000 * i, specification="185/65 R15")
            for i, position in enumerate(["RR", "FL", "RL", "FR"])
        ]

        tires = _detail(authorized_client, created_car)["tires"]

        assert [t["position"] for t in tires] == ["FL", "FR", "RL", "RR"]
        assert tires[0] == {"position": "FL", "brand": "Michelin", "mileageKm": 1000, "specification": "185/65 R15"}

    def test_detail_without_tires_or_notes(self, authorized_client, created_car):
        data = _detail(authorized_client, created_car)

        assert data["tires"] == []
        assert data["notes"] is None

    def test_detail_exposes_notes_from_details(self, authorized_client):
        car_id = _create(authorized_client, details={"notes": "Golpe en defensa trasera"}).json()["id"]

        data = _detail(authorized_client, car_id)

        assert data["notes"] == "Golpe en defensa trasera"
        assert data["details"] == {"notes": "Golpe en defensa trasera"}

    def test_non_string_notes_are_ignored(self, authorized_client):
        response = _create(authorized_client, details={"notes": 123})

        assert response.status_code == 201
        data = _detail(authorized_client, response.json()["id"])
        assert data["notes"] is None
        assert data["details"] == {"notes": 123}

    def test_write_response_includes_notes_and_tires(self, authorized_client, created_car):
        response = authorized_client.patch(f"{ENDPOINT}/{created_car}", json={"details": {"notes": "Revisar frenos"}})

        assert response.status_code == 200
        assert response.json()["notes"] == "Revisar frenos"
        assert response.json()["tires"] == []

    def test_detail_includes_new_fields(self, authorized_client):
        car_id = _create(authorized_client, **FINANCED, financingContractNumber="CTR-1", agencyColor="azul").json()["id"]

        data = _detail(authorized_client, car_id)

        assert data["financingContractNumber"] == "CTR-1"
        assert data["agencyColor"] == "Azul"
