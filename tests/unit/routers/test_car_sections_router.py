"""Tests for PGZ-211: the invoice / financing and technical sections of a car."""

import uuid

import pytest
from botocore.exceptions import ClientError

from app.enum.crm import CarStatus
from app.models import Document, DocumentAnalysis
from app.models.car_tire import CarTire
from tests.unit.conftest import PROMOTION_ETAG
from tests.unit.routers.test_car_router import seed_car

CARS = "/pegazzo/management/cars"
INVOICE = f"{CARS}/CAR-001/invoice"
TECHNICAL = f"{CARS}/CAR-001/technical"

pytestmark = pytest.mark.usefixtures("promotion_storage")

INVOICE_FIELDS = {
    "invoice_number": {"value": "FAC-100", "check": "pass"},
    "vin": {"value": "1HGBH41JXMN109186", "check": "pass"},
    "total": {"value": "250000.00", "check": "pass"},
    "color": {"value": "GRIS PLATA", "check": "unverified"},
}
INVOICE_WITHOUT_VALUE_FIELDS = {
    **INVOICE_FIELDS,
    "total": {"value": None, "check": "unverified", "reason": "not_present"},
}
LETTER_FIELDS = {
    "financier": {"value": "BBVA", "check": "pass"},
    "contract_number": {"value": "CTR-001", "check": "pass"},
    "vin": {"value": "1HGBH41JXMN109186", "check": "pass"},
}
CREDIT_FIELDS = {
    "financier": {"value": "BBVA", "check": "pass"},
    "loan_term_months": {"value": "36", "check": "pass"},
}
FIELDS = {"invoice": INVOICE_FIELDS, "invoice_letter": LETTER_FIELDS, "credit_contract": CREDIT_FIELDS}
LIQUIDATED = {"isFinancedLiquidated": True, "billNumber": "FAC-100", "unitBillingValue": 250000, "agencyColor": "gris plata"}
FINANCED = {
    "isFinancedLiquidated": False,
    "billNumber": "FAC-100",
    "agencyColor": "gris plata",
    "financingAgency": "BBVA",
    "financingPurchaseDate": "2024-01-15",
    "financingTermMonths": 36,
    "financingRemainingAmount": 120000,
    "financingContractNumber": "CTR-001",
}
TIRES = [
    {"position": position, "brand": "Michelin", "mileageKm": 1000, "specification": "185/65 R15"}
    for position in ("FL", "FR", "RL", "RR")
]
TECHNICAL_BODY = {
    "tires": TIRES,
    "batteryModel": "LTH-45",
    "batterySerialNumber": "BAT-9",
    "batteryDate": "2026-06-01T00:00:00Z",
}


@pytest.fixture
def car(authorized_client):
    seed_car(authorized_client)
    car = authorized_client.car_repo.get_by_id("CAR-001")
    for field in (
        "is_financed_liquidated",
        "bill_number",
        "unit_billing_value",
        "agency_color",
        "battery_model",
        "battery_serial_number",
        "battery_date",
    ):
        setattr(car, field, None)
    car.tires = []
    car.insurance_policies = []
    return car


def add_analysis(
    client,
    declared_type: str,
    *,
    status: str = "analyzed",
    created_by: str = "testuser",
    car_id: str | None = "CAR-001",
    fields: dict | None = None,
    reason: str | None = None,
) -> str:
    analysis_id = uuid.uuid4()
    analyzed = status == "analyzed"
    client.document_analysis_repo.create(
        DocumentAnalysis(
            id=analysis_id,
            declared_type=declared_type,
            files=[
                {"key": f"tmp/analysis/{analysis_id}/0.pdf", "content_type": "image/jpeg", "size": 10, "etag": PROMOTION_ETAG},
            ],
            status=status,
            reason=reason,
            created_by=created_by,
            extracted_fields=(fields if fields is not None else FIELDS.get(declared_type)) if analyzed else None,
            result={"context": {"entity_type": "car", "entity_id": car_id}} if analyzed and car_id else None,
            attempts=1,
        ),
    )
    return str(analysis_id)


def link(client, doc_type: str, doc_id: int, url: str | None = None) -> Document:
    document = Document(id=doc_id, type=doc_type, url=url or f"car/CAR-001/{doc_type}-{doc_id}.pdf", category="unclassified")
    client.car_repo.car_documents.setdefault("CAR-001", []).append(document)
    return document


def liquidated_body(client, **overrides) -> dict:
    return {**LIQUIDATED, "analysisIds": [add_analysis(client, "invoice")], **overrides}


def financed_body(client, **overrides) -> dict:
    ids = [add_analysis(client, "invoice_letter"), add_analysis(client, "invoice", fields=INVOICE_WITHOUT_VALUE_FIELDS)]
    return {**FINANCED, "analysisIds": ids, **overrides}


def _linked_types(client) -> list[str]:
    return sorted(d.type for d in client.car_repo.get_car_documents("CAR-001"))


@pytest.mark.usefixtures("car")
class TestInvoiceSection:
    """PUT /management/cars/{car_id}/invoice."""

    def test_liquidated_car_with_its_invoice(self, authorized_client, promotion_storage):
        response = authorized_client.put(INVOICE, json=liquidated_body(authorized_client))

        assert response.status_code == 200
        data = response.json()
        assert data["isFinancedLiquidated"] is True
        assert data["billNumber"] == "FAC-100"
        assert data["unitBillingValue"] == 250000
        assert data["agencyColor"] == "Gris Plata"
        assert data["sections"]["invoice"] == "complete"
        assert _linked_types(authorized_client) == ["invoice"]
        promotion_storage["delete"].assert_called_once()

    def test_financed_car_with_letter_and_invoice_without_value(self, authorized_client):
        body = financed_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client, "credit_contract"))
        body["analysisIds"].append(add_analysis(authorized_client, "plates", status="uploaded", car_id=None))

        response = authorized_client.put(INVOICE, json=body)

        assert response.status_code == 200
        data = response.json()
        assert data["financingAgency"] == "BBVA"
        assert data["financingContractNumber"] == "CTR-001"
        assert data["unitBillingValue"] is None
        assert data["sections"]["invoice"] == "complete"
        assert _linked_types(authorized_client) == ["credit_contract", "invoice", "invoice_letter", "plates"]

    def test_saved_again_without_documents_keeps_the_linked_ones(self, authorized_client):
        authorized_client.put(INVOICE, json=liquidated_body(authorized_client))

        response = authorized_client.put(INVOICE, json={**LIQUIDATED, "billNumber": "FAC-101"})

        assert response.status_code == 200
        assert response.json()["billNumber"] == "FAC-101"
        assert _linked_types(authorized_client) == ["invoice"]

    def test_new_document_replaces_the_one_of_its_type(self, authorized_client):
        old = link(authorized_client, "invoice", 900)
        plates = link(authorized_client, "plates", 901)
        body = liquidated_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client, "plates", status="uploaded", car_id=None))

        with pytest.MonkeyPatch.context() as monkeypatch:
            moved = []
            monkeypatch.setattr("app.services.car.r2.soft_delete_documents_best_effort", moved.extend)
            response = authorized_client.put(INVOICE, json=body)

        assert response.status_code == 200
        assert authorized_client.car_repo.unlinked == [("CAR-001", old.id)]
        assert moved == [old.url]
        assert _linked_types(authorized_client) == ["invoice", "plates", "plates"]
        assert plates in authorized_client.car_repo.get_car_documents("CAR-001")

    def test_liquidating_keeps_the_financing_data(self, authorized_client):
        authorized_client.put(INVOICE, json=financed_body(authorized_client))

        response = authorized_client.put(INVOICE, json={**LIQUIDATED, "financingAgency": "Otro", "analysisIds": []})

        assert response.status_code == 200
        data = response.json()
        assert data["isFinancedLiquidated"] is True
        assert data["financingAgency"] == "BBVA"
        assert data["financingContractNumber"] == "CTR-001"
        assert data["sections"]["invoice"] == "complete"
        assert _linked_types(authorized_client) == ["invoice", "invoice_letter"]

    def test_financed_requires_the_financing_data(self, authorized_client):
        body = financed_body(authorized_client, financingTermMonths=None)

        response = authorized_client.put(INVOICE, json=body)

        assert response.status_code == 400
        assert "financing_term_months" in response.json()["detail"]

    @pytest.mark.parametrize(
        ("body_types", "missing"),
        [(["invoice"], "invoice_letter"), (["invoice_letter"], "invoice")],
    )
    def test_financed_requires_its_documents(self, authorized_client, body_types, missing):
        ids = [add_analysis(authorized_client, doc_type) for doc_type in body_types]

        response = authorized_client.put(INVOICE, json={**FINANCED, "analysisIds": ids})

        assert response.status_code == 400
        assert response.json()["code"] == "section_document_required"
        assert missing in response.json()["detail"]

    def test_liquidated_without_invoice(self, authorized_client):
        response = authorized_client.put(INVOICE, json=LIQUIDATED)

        assert response.json()["code"] == "section_document_required"

    def test_two_invoices(self, authorized_client):
        body = liquidated_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client, "invoice"))

        assert authorized_client.put(INVOICE, json=body).json()["code"] == "section_document_required"

    def test_financing_documents_are_not_allowed_for_a_liquidated_car(self, authorized_client):
        body = liquidated_body(authorized_client)
        body["analysisIds"].append(add_analysis(authorized_client, "invoice_letter"))

        response = authorized_client.put(INVOICE, json=body)

        assert response.status_code == 400
        assert response.json()["code"] == "document_type_not_allowed"

    @pytest.mark.parametrize("car_id", ["CAR-999", None], ids=["other car", "no entity"])
    def test_analysis_made_for_another_entity(self, authorized_client, car_id):
        body = {**LIQUIDATED, "analysisIds": [add_analysis(authorized_client, "invoice", car_id=car_id)]}

        response = authorized_client.put(INVOICE, json=body)

        assert response.status_code == 400
        assert response.json()["code"] == "analysis_entity_mismatch"

    def test_same_analysis_twice(self, authorized_client):
        invoice = add_analysis(authorized_client, "invoice")

        response = authorized_client.put(INVOICE, json={**LIQUIDATED, "analysisIds": [invoice, invoice]})

        assert response.json()["code"] == "analysis_duplicated"

    def test_unknown_car_is_checked_before_the_financing_data(self, authorized_client):
        response = authorized_client.put(f"{CARS}/CAR-999/invoice", json={**FINANCED, "financingAgency": None})

        assert response.status_code == 404

    @pytest.mark.parametrize("field", ["unitBillingValue", "financingRemainingAmount"])
    def test_amount_too_large(self, authorized_client, field):
        assert authorized_client.put(INVOICE, json={**FINANCED, field: 10_000_000_000}).status_code == 422

    def test_consumed_analysis(self, authorized_client):
        body = {**LIQUIDATED, "analysisIds": [add_analysis(authorized_client, "invoice", status="consumed")]}

        assert authorized_client.put(INVOICE, json=body).status_code == 409

    def test_failed_promotion_changes_nothing(self, authorized_client, promotion_storage):
        promotion_storage["copy"].side_effect = ClientError({"Error": {"Code": "PreconditionFailed"}}, "CopyObject")

        response = authorized_client.put(INVOICE, json=liquidated_body(authorized_client))

        assert response.status_code == 409
        assert _linked_types(authorized_client) == []

    def test_owner_types_the_invoice_after_a_failed_analysis(self, authorized_client):
        failed = add_analysis(authorized_client, "invoice", status="failed", reason="provider_unavailable")

        response = authorized_client.put(INVOICE, json={**LIQUIDATED, "manualAnalysisIds": [failed]})

        assert response.status_code == 200
        assert response.json()["sections"]["invoice"] == "complete"

    def test_archived_car(self, authorized_client, car):
        car.status = CarStatus.ARCHIVED

        response = authorized_client.put(INVOICE, json=liquidated_body(authorized_client))

        assert response.status_code == 400
        assert response.json()["code"] == "car_archived"

    def test_unknown_car(self, authorized_client):
        assert authorized_client.put(f"{CARS}/CAR-999/invoice", json=LIQUIDATED).status_code == 404

    def test_bill_number_is_required(self, authorized_client):
        body = {key: value for key, value in LIQUIDATED.items() if key != "billNumber"}

        assert authorized_client.put(INVOICE, json=body).status_code == 422

    def test_employee(self, employee_authorized_client):
        assert employee_authorized_client.put(INVOICE, json=LIQUIDATED).status_code == 403


@pytest.mark.usefixtures("car")
class TestInvoiceSectionAsAdmin:
    """An administrator only sends the values read from the documents or already stored."""

    def test_admin_with_the_read_values(self, admin_authorized_client):
        body = liquidated_body(admin_authorized_client)
        body["analysisIds"] = [add_analysis(admin_authorized_client, "invoice", created_by="adminuser")]

        response = admin_authorized_client.put(INVOICE, json={**body, "billNumber": "fac-100"})

        assert response.status_code == 200

    def test_admin_changing_a_read_value(self, admin_authorized_client):
        body = {**LIQUIDATED, "billNumber": "FAC-999"}
        body["analysisIds"] = [add_analysis(admin_authorized_client, "invoice", created_by="adminuser")]

        response = admin_authorized_client.put(INVOICE, json=body)

        assert response.status_code == 403
        assert "billNumber" in response.json()["detail"]

    def test_admin_leaving_the_read_total_empty(self, admin_authorized_client):
        body = {**LIQUIDATED, "unitBillingValue": None}
        body["analysisIds"] = [add_analysis(admin_authorized_client, "invoice", created_by="adminuser")]

        response = admin_authorized_client.put(INVOICE, json=body)

        assert response.status_code == 403
        assert "unitBillingValue" in response.json()["detail"]

    def test_admin_fills_the_term_without_credit_contract(self, admin_authorized_client):
        ids = [
            add_analysis(admin_authorized_client, "invoice_letter", created_by="adminuser"),
            add_analysis(admin_authorized_client, "invoice", created_by="adminuser", fields=INVOICE_WITHOUT_VALUE_FIELDS),
        ]

        response = admin_authorized_client.put(INVOICE, json={**FINANCED, "analysisIds": ids})

        assert response.status_code == 200
        assert response.json()["financingTermMonths"] == 36

    def test_admin_cannot_change_a_stored_value_without_a_new_document(self, admin_authorized_client, car):
        car.bill_number = "FAC-100"
        link(admin_authorized_client, "invoice", 900)

        response = admin_authorized_client.put(INVOICE, json={**LIQUIDATED, "billNumber": "FAC-200"})

        assert response.status_code == 403
        assert "billNumber" in response.json()["detail"]

    def test_admin_returns_a_car_liquidated_by_mistake_to_financed(self, admin_authorized_client, car):
        for field, value in {
            "is_financed_liquidated": True,
            "financing_agency": "BBVA",
            "financing_contract_number": "CTR-001",
            "bill_number": "FAC-100",
            "unit_billing_value": 250000,
            "agency_color": "Gris Plata",
        }.items():
            setattr(car, field, value)
        link(admin_authorized_client, "invoice", 900)
        link(admin_authorized_client, "invoice_letter", 901)

        accepted = admin_authorized_client.put(INVOICE, json={**FINANCED, "unitBillingValue": 250000})
        rejected = admin_authorized_client.put(INVOICE, json={**FINANCED, "financingAgency": "Banco Inventado"})

        assert accepted.status_code == 200
        assert rejected.status_code == 403
        assert "financingAgency" in rejected.json()["detail"]

    def test_admin_cannot_fill_a_value_a_linked_document_reads(self, admin_authorized_client, car):
        car.bill_number = "FAC-100"
        link(admin_authorized_client, "invoice", 900)
        link(admin_authorized_client, "invoice_letter", 901)

        response = admin_authorized_client.put(INVOICE, json={**FINANCED, "financingContractNumber": "CTR-777"})

        assert response.status_code == 403
        assert "financingAgency" in response.json()["detail"]
        assert "financingContractNumber" in response.json()["detail"]

    def test_admin_save_with_a_document_of_an_unknown_type(self, admin_authorized_client, car):
        car.bill_number, car.unit_billing_value, car.agency_color = "FAC-100", 250000, "Gris Plata"
        link(admin_authorized_client, "invoice", 900)
        link(admin_authorized_client, "legacy_type", 901)

        response = admin_authorized_client.put(INVOICE, json=LIQUIDATED)

        assert response.status_code == 200

    def test_admin_cannot_type_manual_data(self, admin_authorized_client):
        failed = add_analysis(admin_authorized_client, "invoice", status="failed", created_by="adminuser")

        response = admin_authorized_client.put(INVOICE, json={**LIQUIDATED, "manualAnalysisIds": [failed]})

        assert response.status_code == 403
        assert response.json()["code"] == "manual_entry_requires_owner"


@pytest.mark.usefixtures("car")
class TestTechnicalSection:
    """PUT /management/cars/{car_id}/technical."""

    def test_saves_the_tires_and_the_battery(self, authorized_client):
        response = authorized_client.put(TECHNICAL, json=TECHNICAL_BODY)

        assert response.status_code == 200
        data = response.json()
        assert [tire["position"] for tire in data["tires"]] == ["FL", "FR", "RL", "RR"]
        assert data["tires"][0] == {"position": "FL", "brand": "Michelin", "mileageKm": 1000, "specification": "185/65 R15"}
        assert data["batteryModel"] == "LTH-45"
        assert data["sections"]["technical"] == "complete"

    def test_saved_again_updates_the_same_tires(self, authorized_client, car):
        car.tires = [CarTire(id=i, car_id="CAR-001", position=p) for i, p in enumerate(("FL", "FR", "RL", "RR"), start=1)]
        tires = [{**tire, "brand": "Pirelli"} for tire in TIRES]

        response = authorized_client.put(TECHNICAL, json={**TECHNICAL_BODY, "tires": tires})

        assert response.status_code == 200
        assert [tire.id for tire in car.tires] == [1, 2, 3, 4]
        assert {tire.brand for tire in car.tires} == {"Pirelli"}

    def test_admin_can_save_it(self, admin_authorized_client):
        assert admin_authorized_client.put(TECHNICAL, json=TECHNICAL_BODY).status_code == 200

    @pytest.mark.parametrize(
        "tires",
        [TIRES[:3], [*TIRES[:3], TIRES[0]], [*TIRES[:3], {**TIRES[3], "position": "XX"}]],
        ids=["three tires", "repeated position", "unknown position"],
    )
    def test_requires_one_tire_per_position(self, authorized_client, tires):
        assert authorized_client.put(TECHNICAL, json={**TECHNICAL_BODY, "tires": tires}).status_code == 422

    def test_mileage_too_large(self, authorized_client):
        tires = [*TIRES[:3], {**TIRES[3], "mileageKm": 2_147_483_648}]

        assert authorized_client.put(TECHNICAL, json={**TECHNICAL_BODY, "tires": tires}).status_code == 422

    def test_requires_the_battery(self, authorized_client):
        body = {key: value for key, value in TECHNICAL_BODY.items() if key != "batteryModel"}

        assert authorized_client.put(TECHNICAL, json=body).status_code == 422

    def test_archived_car(self, authorized_client, car):
        car.status = CarStatus.ARCHIVED

        assert authorized_client.put(TECHNICAL, json=TECHNICAL_BODY).json()["code"] == "car_archived"

    def test_unknown_car(self, authorized_client):
        assert authorized_client.put(f"{CARS}/CAR-999/technical", json=TECHNICAL_BODY).status_code == 404


class TestRegistrationRequirements:
    """GET /management/cars/registration/requirements."""

    def test_lists_the_invoice_documents_by_status(self, authorized_client):
        response = authorized_client.get(f"{CARS}/registration/requirements")

        assert response.status_code == 200
        assert response.json() == {
            "required": {"liquidated": ["invoice"], "financed": ["invoice_letter", "invoice"]},
            "optional": {"liquidated": ["plates"], "financed": ["credit_contract", "amortization_table", "plates"]},
        }

    def test_employee(self, employee_authorized_client):
        assert employee_authorized_client.get(f"{CARS}/registration/requirements").status_code == 403
