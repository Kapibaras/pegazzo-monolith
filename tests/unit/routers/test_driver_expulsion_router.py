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


class TestExpelDriver:
    """POST /management/drivers/{id}/expel."""

    def test_expel_sets_status_reason_date_and_owner(self, authorized_client):
        response = authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": f"  {_REASON}  "})

        assert response.status_code == 200
        assert response.json()["status"] == "EXPELLED"
        detail = authorized_client.get(f"{DRIVERS}/DRV-002").json()
        assert detail["status"] == "EXPELLED"
        assert detail["expulsion"]["reason"] == _REASON
        assert detail["expulsion"]["expelledBy"] == "testuser"
        assert datetime.fromisoformat(detail["expulsion"]["expelledAt"]).date() == datetime.now(UTC).date()

    def test_detail_of_a_driver_that_is_not_expelled_has_no_expulsion(self, authorized_client):
        assert authorized_client.get(f"{DRIVERS}/DRV-001").json()["expulsion"] is None

    @pytest.mark.parametrize("reason", ["short", "   too short   ", "x" * 501])
    def test_reason_length_is_checked_after_trimming(self, authorized_client, reason):
        response = authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": reason})

        assert response.status_code == 422
        assert authorized_client.driver_repo.get_by_id("DRV-002").status == DriverStatus.INACTIVE

    @pytest.mark.parametrize("reason", ["x" * 10, "x" * 500])
    def test_reason_length_bounds_are_accepted(self, authorized_client, reason):
        assert authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": reason}).status_code == 200

    def test_reason_is_required(self, authorized_client):
        assert authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={}).status_code == 422

    @pytest.mark.parametrize("fixture", ["admin_authorized_client", "employee_authorized_client"])
    def test_only_an_owner_can_expel(self, request, fixture):
        client = request.getfixturevalue(fixture)

        response = client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": _REASON})

        assert response.status_code == 403
        assert client.driver_repo.get_by_id("DRV-002").status == DriverStatus.INACTIVE

    def test_requires_auth(self, client):
        assert client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": _REASON}).status_code == 401

    def test_unknown_driver(self, authorized_client):
        assert authorized_client.post(f"{DRIVERS}/NOPE/expel", json={"reason": _REASON}).status_code == 404

    def test_soft_deleted_driver_is_not_found(self, authorized_client):
        authorized_client.driver_repo.get_by_id("DRV-002").deleted_at = datetime(2026, 11, 1, tzinfo=UTC)

        assert authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": _REASON}).status_code == 404

    def test_archived_driver_can_be_expelled_and_stays_expelled_when_unarchived(self, authorized_client):
        response = authorized_client.post(f"{DRIVERS}/DRV-003/expel", json={"reason": _REASON})
        authorized_client.patch(f"{DRIVERS}/DRV-003/unarchive")

        assert response.status_code == 200
        assert authorized_client.driver_repo.get_by_id("DRV-003").status == DriverStatus.EXPELLED

    def test_expelling_twice_keeps_the_original_expulsion(self, authorized_client):
        original = _expel(authorized_client)

        response = authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": "Another reason entirely"})

        assert response.status_code == 400
        assert response.json()["code"] == "driver_already_expelled"
        assert (original.expulsion_reason, original.expelled_at) == (_REASON, datetime(2026, 11, 1, tzinfo=UTC))

    def test_reason_is_not_logged(self, authorized_client, caplog):
        with caplog.at_level(logging.DEBUG):
            authorized_client.post(f"{DRIVERS}/DRV-002/expel", json={"reason": _REASON})

        assert _REASON not in caplog.text


class TestExpelledStatusLock:
    """PATCH /management/drivers/{id}/status and EXPELLED."""

    def test_status_cannot_be_set_to_expelled(self, authorized_client):
        response = authorized_client.patch(f"{DRIVERS}/DRV-001/status", json={"status": "EXPELLED"})

        assert response.status_code == 400
        assert response.json()["code"] == "driver_status_expelled_locked"
        assert authorized_client.driver_repo.get_by_id("DRV-001").status == DriverStatus.ACTIVE

    @pytest.mark.parametrize("new_status", ["ACTIVE", "INACTIVE", "SUSPENDED", "EXPELLED"])
    def test_expelled_status_cannot_be_changed(self, authorized_client, new_status):
        _expel(authorized_client)

        response = authorized_client.patch(f"{DRIVERS}/DRV-002/status", json={"status": new_status})

        assert response.status_code == 400
        assert response.json()["code"] == "driver_status_expelled_locked"
        assert authorized_client.driver_repo.get_by_id("DRV-002").status == DriverStatus.EXPELLED

    def test_other_transitions_are_unchanged(self, authorized_client):
        response = authorized_client.patch(f"{DRIVERS}/DRV-001/status", json={"status": "SUSPENDED"})

        assert response.status_code == 200
        assert response.json()["status"] == "SUSPENDED"


class TestDeleteExpelledDriver:
    """DELETE /management/drivers/{id} of an expelled driver."""

    def test_expelled_driver_without_history_is_soft_deleted(self, authorized_client):
        _expel(authorized_client, archived_at=datetime(2026, 11, 2, tzinfo=UTC))

        response = authorized_client.delete(f"{DRIVERS}/DRV-002")

        assert response.status_code == 200
        assert "expulsion preserved" in response.json()["message"]
        assert authorized_client.driver_repo.get_by_id("DRV-002") is None
        assert authorized_client.driver_repo.get_by_id("DRV-002", include_deleted=True).deleted_at is not None
        blocked = authorized_client.post(DRIVERS, json={**_NEW_DRIVER, "identificationNumber": _EXPELLED_CURP})
        assert blocked.status_code == 409

    def test_expelled_driver_must_be_archived_first(self, authorized_client):
        _expel(authorized_client)

        assert authorized_client.delete(f"{DRIVERS}/DRV-002").status_code == 400


class TestListExpelled:
    """GET /management/drivers?status=EXPELLED."""

    def test_filter_by_expelled(self, authorized_client):
        _expel(authorized_client)

        response = authorized_client.get(DRIVERS, params={"status": "EXPELLED"})

        assert response.status_code == 200
        assert [d["id"] for d in response.json()["drivers"]] == ["DRV-002"]


class TestExpelledCheck:
    """POST /management/drivers/expelled/check."""

    URL = f"{DRIVERS}/expelled/check"

    @pytest.mark.parametrize(
        "params",
        [
            {"curp": _EXPELLED_CURP},
            {"licenseNumber": _EXPELLED_LICENSE},
            {"curp": "aaaa 010101-hdfxxx02"},
            {"curp": "NEWW010101HDFXXX01", "licenseNumber": "lic-002"},
        ],
    )
    def test_match(self, authorized_client, params):
        _expel(authorized_client)

        response = authorized_client.post(self.URL, json=params)

        assert response.status_code == 200
        assert response.json() == {"expelled": True, "expelledAt": "2026-11-01T00:00:00Z", "reason": _REASON}

    def test_clean(self, authorized_client):
        response = authorized_client.post(self.URL, json={"curp": _EXPELLED_CURP, "licenseNumber": "LIC002"})

        assert response.status_code == 200
        assert response.json() == {"expelled": False}

    def test_archived_and_deleted_expelled_drivers_match(self, authorized_client):
        _expel(authorized_client, "DRV-003")
        _expel(authorized_client, "DRV-002", deleted_at=datetime(2026, 11, 3, tzinfo=UTC))

        assert authorized_client.post(self.URL, json={"licenseNumber": "LIC003"}).json()["expelled"] is True
        assert authorized_client.post(self.URL, json={"licenseNumber": "LIC002"}).json()["expelled"] is True

    def test_most_recent_expulsion_wins(self, authorized_client):
        _expel(authorized_client, "DRV-002", expelled_at=datetime(2026, 10, 1, tzinfo=UTC))
        _expel(authorized_client, "DRV-003", expelled_at=datetime(2026, 11, 5, tzinfo=UTC), expulsion_reason="Later one")

        response = authorized_client.post(self.URL, json={"curp": _EXPELLED_CURP, "licenseNumber": "LIC003"})

        assert response.json()["reason"] == "Later one"

    @pytest.mark.parametrize("params", [{}, {"curp": ""}, {"curp": None, "licenseNumber": None}])
    def test_an_identifier_is_required(self, authorized_client, params):
        assert authorized_client.post(self.URL, json=params).status_code == 422

    def test_admin_allowed(self, admin_authorized_client):
        assert admin_authorized_client.post(self.URL, json={"curp": _EXPELLED_CURP}).status_code == 200

    def test_employee_forbidden(self, employee_authorized_client):
        assert employee_authorized_client.post(self.URL, json={"curp": _EXPELLED_CURP}).status_code == 403

    def test_requires_auth(self, client):
        assert client.post(self.URL, json={"curp": _EXPELLED_CURP}).status_code == 401

    def test_identifiers_are_not_logged(self, authorized_client, caplog):
        _expel(authorized_client)

        with caplog.at_level(logging.DEBUG):
            authorized_client.post(self.URL, json={"curp": _EXPELLED_CURP, "licenseNumber": _EXPELLED_LICENSE})

        assert _EXPELLED_CURP not in caplog.text
        assert _EXPELLED_LICENSE not in caplog.text

    def test_snake_case_license_number_is_accepted(self, authorized_client):
        _expel(authorized_client)

        assert authorized_client.post(self.URL, json={"license_number": "LIC002"}).json()["expelled"] is True
