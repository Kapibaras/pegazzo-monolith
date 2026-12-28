"""Tests for PGZ-183: the identity section creates the car with its circulation card, and the sections object."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError

from app.models import DocumentAnalysis
from app.services.car import car_sections
from tests.unit.conftest import PROMOTION_ETAG
from tests.unit.routers.test_car_router import seed_car

ENDPOINT = "/pegazzo/management/cars"

pytestmark = pytest.mark.usefixtures("promotion_storage")
CARD_FIELDS = {
    "plate": {"value": "ABC-1234", "check": "pass"},
    "vin": {"value": "1HGBH41JXMN109186", "check": "pass"},
    "engine_number": {"value": "ENG123456", "check": "pass"},
    "brand": {"value": "TOYOTA", "check": "pass"},
    "model_line": {"value": "COROLLA", "check": "pass"},
    "year": {"value": "2022", "check": "pass"},
    "passengers": {"value": "5", "check": "pass"},
    "owner_type": {"value": "PERSON", "check": "pass"},
    "owner_given_name": {"value": "JUAN", "check": "unverified"},
    "owner_surnames": {"value": "GARCIA LOPEZ", "check": "unverified"},
}
BODY = {
    "id": "CAR-001",
    "make": "Toyota",
    "model": "Corolla",
    "year": "2022",
    "color": "Blanco",
    "vin": "1HGBH41JXMN109186",
    "plate": "ABC-1234",
    "bodyType": "Sedan",
    "engineType": "Gasoline",
    "transmission": "TA",
    "engineSerialNumber": "ENG123456",
    "odometer": 0,
    "doorsNumber": 4,
    "passengersNumber": 5,
    "legalOwnerType": "PERSON",
    "legalOwnerName": "Juan",
    "legalOwnerSurnames": "García López",
    "associateId": 1,
}


def add_analysis(
    client,
    declared_type: str = "circulation_card",
    status: str = "analyzed",
    created_by: str = "testuser",
    fields: dict | None = None,
    reason: str | None = None,
) -> str:
    analysis_id = uuid.uuid4()
    client.document_analysis_repo.create(
        DocumentAnalysis(
            id=analysis_id,
            declared_type=declared_type,
            files=[
                {"key": f"tmp/analysis/{analysis_id}/0.jpg", "content_type": "image/jpeg", "size": 10, "etag": PROMOTION_ETAG},
            ],
            status=status,
            reason=reason,
            created_by=created_by,
            extracted_fields=CARD_FIELDS if fields is None and status == "analyzed" else fields,
            prefill={"expiry_date": "2027-03-15"} if declared_type == "circulation_card" and status == "analyzed" else None,
            attempts=1,
        ),
    )
    return str(analysis_id)


def identity_body(client, created_by: str = "testuser", **overrides) -> dict:
    return {"analysisIds": [add_analysis(client, created_by=created_by)], **BODY, **overrides}


def _documents(client) -> list:
    return [document for document in client.document_repo.documents if document.analysis_id is not None]


class TestCreateIdentity:
    """POST /management/cars with the identity section."""

    def test_owner_creates_the_car_with_its_circulation_card(self, authorized_client, promotion_storage):
        body = identity_body(authorized_client)

        response = authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 201
        data = response.json()
        assert data["id"] == "CAR-001"
        assert data["status"] == "AVAILABLE"
        for field in ("unitBillingValue", "billNumber", "isFinancedLiquidated", "batteryModel", "batteryDate"):
            assert data[field] is None
        [document] = _documents(authorized_client)
        assert document.type == "circulation_card"
        assert document.status == "valid"
        assert document.expiry_date == datetime(2027, 3, 15, tzinfo=UTC)
        assert {
            "entity_type": "car",
            "entity_id": "CAR-001",
            "document_id": document.id,
        } in authorized_client.document_repo.links
        analysis = authorized_client.document_analysis_repo.get(uuid.UUID(body["analysisIds"][0]))
        assert analysis.status == "consumed"
        promotion_storage["delete"].assert_called_once_with([f"tmp/analysis/{analysis.id}/0.jpg"])
        assert authorized_client.car_repo.get_by_id("CAR-001").associate[0].id == 1

    def test_saved_values_are_kept_by_extracted_field(self, authorized_client):
        authorized_client.post(ENDPOINT, json=identity_body(authorized_client, plate="ABC-1235"))

        [document] = _documents(authorized_client)
        assert document.extracted_fields["plate"] == {"value": "ABC-1234", "check": "pass", "final": "ABC-1235"}
        assert document.extracted_fields["owner_given_name"]["final"] == "Juan"
        assert document.extracted_fields["passengers"]["final"] == 5

    def test_plates_are_attached_as_evidence(self, authorized_client):
        body = identity_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client, "plates", status="uploaded"))

        response = authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 201
        assert sorted(d.type for d in _documents(authorized_client)) == ["circulation_card", "plates"]

    def test_expiry_date_sent_for_the_document_wins(self, authorized_client):
        body = identity_body(authorized_client)
        body["documents"] = [{"analysisId": body["analysisIds"][0], "expiryDate": "2028-01-31T00:00:00Z"}]

        authorized_client.post(ENDPOINT, json=body)

        assert _documents(authorized_client)[0].expiry_date == datetime(2028, 1, 31, tzinfo=UTC)

    def test_notes_are_stored(self, authorized_client):
        response = authorized_client.post(ENDPOINT, json=identity_body(authorized_client, notes="Llega con golpe"))

        assert response.json()["notes"] == "Llega con golpe"

    def test_passengers_number_is_optional(self, authorized_client):
        body = {key: value for key, value in identity_body(authorized_client).items() if key != "passengersNumber"}

        response = authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 201
        assert response.json()["passengersNumber"] is None

    @pytest.mark.parametrize(("sent", "stored"), [("Café", "Café"), ("  NEGRO ", "Negro")])
    def test_color_is_stored_canonical(self, authorized_client, sent, stored):
        response = authorized_client.post(ENDPOINT, json=identity_body(authorized_client, color=sent))

        assert response.json()["color"] == stored

    def test_owner_types_manual_data_after_a_failed_analysis(self, authorized_client):
        failed = add_analysis(authorized_client, status="failed", reason="provider_unavailable")
        body = {
            **BODY,
            "manualAnalysisIds": [failed],
            "documents": [{"analysisId": failed, "expiryDate": "2027-06-30T00:00:00Z"}],
        }

        response = authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 201
        [document] = _documents(authorized_client)
        assert document.status == "not_analyzed"
        assert document.extracted_fields is None
        assert document.expiry_date == datetime(2027, 6, 30, tzinfo=UTC)


class TestCreateIdentityRejections:
    """Nothing is saved when the identity section is rejected."""

    def _assert_nothing_saved(self, client):
        assert client.car_repo.cars == []
        assert _documents(client) == []

    def test_without_analysis(self, authorized_client):
        response = authorized_client.post(ENDPOINT, json=BODY)

        assert response.status_code == 400
        assert response.json()["code"] == "section_document_required"
        self._assert_nothing_saved(authorized_client)

    def test_only_plates(self, authorized_client):
        body = {**BODY, "analysisIds": [add_analysis(authorized_client, "plates", status="uploaded")]}

        assert authorized_client.post(ENDPOINT, json=body).json()["code"] == "section_document_required"

    def test_two_circulation_cards(self, authorized_client):
        body = identity_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client))

        assert authorized_client.post(ENDPOINT, json=body).json()["code"] == "section_document_required"
        self._assert_nothing_saved(authorized_client)

    def test_document_of_another_section(self, authorized_client):
        body = identity_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client, "invoice"))

        response = authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 400
        assert response.json()["code"] == "document_type_not_allowed"
        self._assert_nothing_saved(authorized_client)

    def test_consumed_analysis(self, authorized_client):
        body = {**BODY, "analysisIds": [add_analysis(authorized_client, status="consumed")]}

        response = authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_consumed"
        self._assert_nothing_saved(authorized_client)

    def test_analysis_of_another_user(self, authorized_client):
        response = authorized_client.post(ENDPOINT, json=identity_body(authorized_client, created_by="someone"))

        assert response.status_code == 404
        self._assert_nothing_saved(authorized_client)

    def test_failed_promotion_leaves_no_car(self, authorized_client, promotion_storage):
        promotion_storage["copy"].side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "CopyObject")

        response = authorized_client.post(ENDPOINT, json=identity_body(authorized_client))

        assert response.status_code == 409
        assert response.json()["code"] == "analysis_file_changed"
        self._assert_nothing_saved(authorized_client)
        promotion_storage["delete"].assert_called_once_with([])

    @pytest.mark.parametrize(
        ("existing", "detail"),
        [
            ({}, "CAR-001"),
            ({"id": "CAR-002", "plate": "XYZ-9999"}, "1HGBH41JXMN109186"),
            ({"id": "CAR-002", "vin": "2HGBH41JXMN109187"}, "ABC-1234"),
        ],
        ids=["id", "vin", "plate"],
    )
    def test_duplicate_car(self, authorized_client, existing, detail):
        seed_car(authorized_client, existing)

        response = authorized_client.post(ENDPOINT, json=identity_body(authorized_client))

        assert response.status_code == 400
        assert detail in response.json()["detail"]
        assert _documents(authorized_client) == []

    def test_unknown_associate(self, authorized_client):
        response = authorized_client.post(ENDPOINT, json=identity_body(authorized_client, associateId=9999))

        assert response.status_code == 400
        assert "9999" in response.json()["detail"]

    @pytest.mark.parametrize("missing", ["associateId", "legalOwnerType", "vin"])
    def test_required_fields(self, authorized_client, missing):
        body = {key: value for key, value in identity_body(authorized_client).items() if key != missing}

        assert authorized_client.post(ENDPOINT, json=body).status_code == 422

    def test_document_data_for_an_analysis_not_sent(self, authorized_client):
        body = identity_body(authorized_client, documents=[{"analysisId": str(uuid.uuid4())}])

        assert authorized_client.post(ENDPOINT, json=body).status_code == 422

    @pytest.mark.parametrize("transmission", ["Automatic", "ta"])
    def test_invalid_transmission(self, authorized_client, transmission):
        assert (
            authorized_client.post(ENDPOINT, json=identity_body(authorized_client, transmission=transmission)).status_code
            == 422
        )

    def test_unauthenticated(self, client):
        assert client.post(ENDPOINT, json=BODY).status_code == 401

    def test_employee(self, employee_authorized_client):
        assert employee_authorized_client.post(ENDPOINT, json=BODY).status_code == 403


class TestCreateIdentityAsAdmin:
    """An administrator only sends the values read from the circulation card."""

    def test_admin_with_the_read_values(self, admin_authorized_client):
        response = admin_authorized_client.post(ENDPOINT, json=identity_body(admin_authorized_client, created_by="adminuser"))

        assert response.status_code == 201

    def test_admin_changing_a_read_value(self, admin_authorized_client):
        body = identity_body(admin_authorized_client, created_by="adminuser", plate="ABC-9999")

        response = admin_authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 403
        assert response.json()["code"] == "field_requires_owner"
        assert "plate" in response.json()["detail"]
        assert admin_authorized_client.car_repo.cars == []

    def test_admin_leaving_a_read_value_empty(self, admin_authorized_client):
        body = identity_body(admin_authorized_client, created_by="adminuser")
        del body["passengersNumber"]

        response = admin_authorized_client.post(ENDPOINT, json=body)

        assert response.status_code == 403
        assert "passengersNumber" in response.json()["detail"]

    def test_admin_can_leave_empty_what_the_card_does_not_print(self, admin_authorized_client):
        fields = {**CARD_FIELDS, "passengers": {"value": None, "check": "unverified", "reason": "not_present"}}
        analysis_id = add_analysis(admin_authorized_client, created_by="adminuser", fields=fields)
        body = {key: value for key, value in BODY.items() if key != "passengersNumber"}

        response = admin_authorized_client.post(ENDPOINT, json={**body, "analysisIds": [analysis_id]})

        assert response.status_code == 201

    def test_admin_cannot_type_manual_data(self, admin_authorized_client):
        failed = add_analysis(admin_authorized_client, status="failed", created_by="adminuser", reason="provider_unavailable")

        response = admin_authorized_client.post(ENDPOINT, json={**BODY, "manualAnalysisIds": [failed]})

        assert response.status_code == 403
        assert response.json()["code"] == "manual_entry_requires_owner"
        assert admin_authorized_client.car_repo.cars == []


class TestSections:
    """GET /management/cars/{car_id} reports the completeness of each section."""

    def _sections(self, client, car_id: str = "CAR-001") -> dict:
        with patch("app.services.car.r2.generate_document_read_url", return_value="https://r2.example/doc"):
            return client.get(f"{ENDPOINT}/{car_id}").json()["sections"]

    def test_after_the_identity_section(self, authorized_client):
        authorized_client.post(ENDPOINT, json=identity_body(authorized_client))
        car = authorized_client.car_repo.get_by_id("CAR-001")
        authorized_client.car_repo.car_documents["CAR-001"] = list(_documents(authorized_client))
        car.insurance_policies = []

        assert self._sections(authorized_client) == {
            "identity": "complete",
            "invoice": "pending",
            "policies": "pending",
            "technical": "pending",
            "photos": "pending",
        }

    def test_car_without_circulation_card(self, authorized_client):
        seed_car(authorized_client)

        assert self._sections(authorized_client)["identity"] == "pending"

    @pytest.mark.parametrize(
        ("policies", "agency_image", "photos", "expected"),
        [
            ([object()], None, ["https://img/1.jpg"], "complete"),
            ([], "https://img/agency.jpg", None, "complete"),
            ([], None, [], "pending"),
        ],
    )
    def test_policies_and_photos(self, policies, agency_image, photos, expected):
        car = SimpleNamespace(
            insurance_policies=policies,
            agency_image=agency_image,
            photos=photos,
            is_financed_liquidated=None,
            bill_number=None,
            battery_model=None,
            battery_serial_number=None,
            battery_date=None,
        )

        sections = car_sections(car, set(), set())

        assert sections.photos == expected
        assert sections.policies == ("complete" if policies else "pending")
