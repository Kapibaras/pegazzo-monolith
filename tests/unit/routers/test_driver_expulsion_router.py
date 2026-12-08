import logging
from datetime import UTC, datetime

import pytest

from app.enum.crm import DriverStatus

DRIVERS = "/pegazzo/management/drivers"
_EXPELLED_CURP = "AAAA010101HDFXXX02"
_EXPELLED_LICENSE = "LIC002"
_REASON = "Repeated unpaid weekly fees"

_NEW_DRIVER = {
    "name": "Carlos",
    "surnames": "Ramírez Vega",
    "status": "ACTIVE",
    "telephones": ["+525551234567"],
    "licenseNumber": "LICNEW",
    "licenseValidity": "2028-06-01T00:00:00+00:00",
    "identificationNumber": "NEWW010101HDFXXX01",
    "addressFields": {
        "street": "Calle Nueva",
        "exteriorNumber": "10",
        "neighborhood": "Centro",
        "postalCode": "06000",
        "municipality": "Cuauhtémoc",
        "state": "CDMX",
    },
}


def _expel(client, driver_id="DRV-002", expelled_at=datetime(2026, 11, 1, tzinfo=UTC), **changes):
    driver = client.driver_repo.get_by_id(driver_id, include_deleted=True)
    driver.status = DriverStatus.EXPELLED
    driver.expelled_at = expelled_at
    driver.expulsion_reason = _REASON
    driver.expelled_by = "testuser"
    for field, value in changes.items():
        setattr(driver, field, value)
    return driver


class TestCreateExpelledDriver:
    """POST /management/drivers against expelled drivers."""

    def test_expelled_status_cannot_be_assigned(self, authorized_client):
        response = authorized_client.post(DRIVERS, json={**_NEW_DRIVER, "status": "EXPELLED"})

        assert response.status_code == 400
        assert response.json()["code"] == "driver_status_not_assignable"

    @pytest.mark.parametrize(
        "identity",
        [
            {"identificationNumber": _EXPELLED_CURP},
            {"licenseNumber": _EXPELLED_LICENSE},
            {"identificationNumber": "aaaa010101hdfxxx02"},
            {"licenseNumber": "lic-002"},
            {"licenseNumber": "LIC 002"},
        ],
    )
    def test_matching_identity_is_rejected(self, authorized_client, identity):
        _expel(authorized_client)

        response = authorized_client.post(DRIVERS, json={**_NEW_DRIVER, **identity})

        assert response.status_code == 409
        assert response.json()["code"] == "driver_expelled"
        assert len(authorized_client.driver_repo.drivers) == 3

    @pytest.mark.parametrize(
        "changes",
        [{"archived_at": datetime(2026, 11, 2, tzinfo=UTC)}, {"deleted_at": datetime(2026, 11, 3, tzinfo=UTC)}],
    )
    def test_archived_or_deleted_expelled_driver_still_blocks(self, authorized_client, changes):
        _expel(authorized_client, **changes)

        response = authorized_client.post(DRIVERS, json={**_NEW_DRIVER, "identificationNumber": _EXPELLED_CURP})

        assert response.status_code == 409

    def test_expulsion_is_checked_before_uniqueness(self, authorized_client):
        _expel(authorized_client)

        response = authorized_client.post(DRIVERS, json={**_NEW_DRIVER, "licenseNumber": _EXPELLED_LICENSE})

        assert response.json()["code"] == "driver_expelled"

    def test_identity_of_a_driver_that_is_not_expelled_is_only_a_duplicate(self, authorized_client):
        response = authorized_client.post(DRIVERS, json={**_NEW_DRIVER, "identificationNumber": _EXPELLED_CURP})

        assert response.status_code == 400
        assert "code" not in response.json()

    def test_identifiers_are_not_logged(self, authorized_client, caplog):
        _expel(authorized_client)

        with caplog.at_level(logging.DEBUG):
            authorized_client.post(DRIVERS, json={**_NEW_DRIVER, "identificationNumber": _EXPELLED_CURP})

        assert _EXPELLED_CURP not in caplog.text
        assert _REASON not in caplog.text


class TestUpdateExpelledIdentity:
    """PATCH /management/drivers/{id} and expelled identities."""

    @pytest.mark.parametrize(
        "body",
        [{"identificationNumber": "BBBB010101HDFXXX09"}, {"licenseNumber": "LIC999"}],
    )
    def test_identity_of_an_expelled_driver_is_locked(self, authorized_client, body):
        _expel(authorized_client)

        response = authorized_client.patch(f"{DRIVERS}/DRV-002", json=body)

        assert response.status_code == 400
        assert response.json()["code"] == "driver_expelled_identity_locked"
        assert authorized_client.driver_repo.get_by_id("DRV-002").identification_number == _EXPELLED_CURP

    def test_other_fields_of_an_expelled_driver_stay_editable(self, authorized_client):
        _expel(authorized_client)

        response = authorized_client.patch(
            f"{DRIVERS}/DRV-002",
            json={"telephones": ["+525550000000"], "identificationNumber": _EXPELLED_CURP},
        )

        assert response.status_code == 200
        assert response.json()["telephones"] == ["+525550000000"]

    @pytest.mark.parametrize("body", [{"identificationNumber": "aaaa010101hdfxxx02"}, {"licenseNumber": "lic-002"}])
    def test_another_driver_cannot_take_an_expelled_identity(self, authorized_client, body):
        _expel(authorized_client)

        response = authorized_client.patch(f"{DRIVERS}/DRV-001", json=body)

        assert response.status_code == 409
        assert response.json()["code"] == "driver_expelled"
