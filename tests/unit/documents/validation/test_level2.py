from datetime import datetime

import pytest

from app.documents.extraction.base import ExtractionResult
from app.documents.validation import FieldResult, Level1Result, validate_level1, validate_level2
from app.documents.validation.level2 import _too_old
from app.enum.document import ExpirySource, FieldCheck, RejectionReason, ValidationReason, ValidationWarningCode

UNVERIFIED = ValidationWarningCode.FIELD_UNVERIFIED

VIN = "MR2BF8C30P0014382"
CATALOG = [(1, "Quálitas"), (2, "AXA Seguros")]
CIRCULATION_CARD = {
    "document_type": "TARJETA DE CIRCULACION",
    "owner_type": "PERSON",
    "owner_name": "FLORES RUIZ GABRIELA",
    "owner_given_name": "GABRIELA",
    "owner_surnames": "FLORES RUIZ",
    "plate": "SMU-123-A",
    "vin": VIN,
    "engine_number": "2NR1234567",
    "brand": "TOYOTA",
    "model_line": "YARIS",
    "year": "2023",
    "fuel": "GASOLINA",
    "use": "PARTICULAR",
    "passengers": "5",
    "issue_date": "15/03/2024",
    "validity": "15/03/2027",
    "issuing_office": "MONTERREY",
    "state": "NUEVO LEON",
}
COMPANY_CARD = {
    **CIRCULATION_CARD,
    "owner_type": "COMPANY",
    "owner_name": "TRANSPORTES DEL NORTE SA DE CV",
    "owner_given_name": None,
    "owner_surnames": None,
    "rfc": "TNO060210AB2",
}
INVOICE_LETTER = {
    "document_type": "CARTA FACTURA",
    "financier": "TOYOTA FINANCIAL SERVICES",
    "contract_number": "TFS-778812",
    "vin": VIN,
    "customer_name": "GABRIELA FLORES RUIZ",
    "letter_date": "10/02/2024",
}
INSURANCE_POLICY = {
    "document_type": "POLIZA DE SEGURO DE AUTOMOVILES",
    "insurer": "QUALITAS COMPAÑIA DE SEGUROS, S.A. DE C.V.",
    "policy_number": "EM 44238637",
    "coverage_start": "01/03/2024",
    "coverage_end": "01/03/2025",
    "issue_date": "28/02/2024",
    "insured_name": "GABRIELA FLORES RUIZ",
    "rfc": "GODE561231GR8",
    "brand": "TOYOTA",
    "model_year": "2023",
    "vin": VIN,
    "engine_number": "2NR1234567",
    "plates": "SMU123A",
    "total_premium": "12,296.00",
}
INE = {
    "document_type": "CREDENCIAL PARA VOTAR",
    "full_name": "HERNANDEZ GARCIA GLORIA",
    "first_surname": "HERNANDEZ",
    "second_surname": "GARCIA",
    "given_name": "GLORIA",
    "curp": "HEGG560427MVZRRL04",
    "clave_elector": "HRGRGL56042730M800",
    "date_of_birth": "27/04/1956",
    "address": "C. JUAREZ 12",
    "expiry_year": "2033",
    "gender": "M",
}

TAX_STATUS_CERTIFICATE = {
    "document_type": "CONSTANCIA DE SITUACION FISCAL",
    "rfc": "HEGG560427AB3",
    "curp": "HEGG560427MVZRRL04",
    "full_name": "GLORIA HERNANDEZ GARCIA",
    "tax_regime": "SUELDOS Y SALARIOS",
    "postal_code": "91000",
    "issue_date": "05/01/2025",
}


def _extraction(fields: dict, detected_type: str, *, expiry_source=ExpirySource.PRINTED, unreadable=()) -> ExtractionResult:
    return ExtractionResult(
        detected_type=detected_type,
        issuing_state=None,
        expiry_source=expiry_source,
        fields=fields,
        unreadable_fields=list(unreadable),
        model_version="test",
        input_tokens=0,
        output_tokens=0,
        estimated_cost=0.0,
        duration_ms=0,
        pages_sent=1,
    )


def _validate(fields: dict, declared_type: str, entity_type: str, *, detected_type: str | None = None, **kwargs):
    extraction = _extraction(fields, detected_type or declared_type)
    return validate_level2(
        validate_level1(extraction, declared_type),
        extraction,
        declared_type,
        entity_type=entity_type,
        **kwargs,
    )


def _codes(result) -> list[tuple]:
    return [(w.code, w.field, w.reason) for w in result.warnings if w.code is not UNVERIFIED]


def _unverified(result) -> list[str]:
    return [w.field for w in result.warnings if w.code is UNVERIFIED]


def _dicts(result) -> list[dict]:
    return [w.to_dict() for w in result.warnings if w.code is not UNVERIFIED]


def _card_sibling() -> dict[str, Level1Result]:
    return {"circulation_card": validate_level1(_extraction(CIRCULATION_CARD, "circulation_card"), "circulation_card")}


class TestCirculationCard:
    """A complete card fills the vehicle form."""

    def test_full_vehicle_prefill(self):
        result = _validate(CIRCULATION_CARD, "circulation_card", "car")

        assert result.acceptable
        assert result.prefill == {
            "plate": "SMU123A",
            "vin": VIN,
            "engine_serial_number": "2NR1234567",
            "make": "TOYOTA",
            "model": "YARIS",
            "year": "2023",
            "passengers_number": "5",
            "legal_owner_type": "PERSON",
            "legal_owner_name": "GABRIELA",
            "legal_owner_surnames": "FLORES RUIZ",
        }
        assert result.expiry_date == "2027-03-15"
        assert _codes(result) == []

    def test_vin_check_digit_is_acceptable_prefilled_and_warned(self):
        result = _validate({**CIRCULATION_CARD, "vin": "MR2BF8C30P0014362"}, "circulation_card", "car")

        assert result.acceptable
        assert result.prefill["vin"] == "MR2BF8C30P0014362"
        assert _codes(result) == [(ValidationWarningCode.FIELD_FAILED, "vin", ValidationReason.VIN_CHECK_DIGIT)]

    def test_failed_field_outside_the_form_is_not_warned(self):
        result = _validate({**CIRCULATION_CARD, "registration_number": "19"}, "circulation_card", "car")

        assert result.acceptable
        assert result.fields["registration_number"].check is FieldCheck.FAIL
        assert _codes(result) == []

    def test_prefilled_fields_without_a_rule_are_warned(self):
        result = _validate(CIRCULATION_CARD, "circulation_card", "car")

        assert _unverified(result) == [
            "engine_number",
            "brand",
            "model_line",
            "passengers",
            "owner_given_name",
            "owner_surnames",
        ]
        assert result.warnings[0].to_dict() == {
            "code": "field_unverified",
            "field": "engine_number",
            "form_fields": ["engine_serial_number"],
        }

    def test_only_form_fields_are_warned_as_unverified(self):
        result = _validate(INE, "ine", "driver")

        assert _unverified(result) == ["given_name", "first_surname", "second_surname"]

    def test_validity_word_has_no_expiry_date(self):
        assert _validate({**CIRCULATION_CARD, "validity": "CONDICIONADA"}, "circulation_card", "car").expiry_date is None


class TestCirculationCardOwnerType:
    """Key fields, RFC consistency and prefill of the card owner by owner type."""

    def test_company_card_is_accepted_with_the_legal_name_and_no_surnames(self):
        result = _validate(COMPANY_CARD, "circulation_card", "car")

        assert result.acceptable
        assert result.prefill["legal_owner_type"] == "COMPANY"
        assert result.prefill["legal_owner_name"] == "TRANSPORTES DEL NORTE SA DE CV"
        assert "legal_owner_surnames" not in result.prefill
        assert _codes(result) == []

    def test_company_card_without_legal_name_is_rejected(self):
        result = _validate({**COMPANY_CARD, "owner_name": None}, "circulation_card", "car")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
        assert result.rejected_fields == ["owner_name"]

    def test_card_without_owner_type_is_rejected(self):
        result = _validate({**CIRCULATION_CARD, "owner_type": None}, "circulation_card", "car")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
        assert result.rejected_fields == ["owner_type"]

    def test_card_stored_before_the_owner_type_is_still_accepted(self):
        extraction = _extraction(CIRCULATION_CARD, "circulation_card")
        level1 = validate_level1(extraction, "circulation_card")
        old_shape = Level1Result(
            fields={name: result for name, result in level1.fields.items() if name != "owner_type"},
            reasons=level1.reasons,
        )

        result = validate_level2(old_shape, extraction, "circulation_card", entity_type="car")

        assert result.acceptable
        assert "legal_owner_type" not in result.prefill

    def test_unknown_owner_type_fails_the_card(self):
        result = _validate({**CIRCULATION_CARD, "owner_type": "TRUST"}, "circulation_card", "car")

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["owner_type"]

    @pytest.mark.parametrize(
        ("card", "rfc"),
        [(CIRCULATION_CARD, "TNO060210AB2"), (COMPANY_CARD, "FORG850315AB7")],
    )
    def test_rfc_that_contradicts_the_owner_type_rejects_the_card(self, card, rfc):
        result = _validate({**card, "rfc": rfc}, "circulation_card", "car")

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["owner_type"]

    def test_person_owner_with_a_digit_in_the_name_is_warned(self):
        result = _validate({**CIRCULATION_CARD, "owner_given_name": "GABR1ELA"}, "circulation_card", "car")

        assert result.acceptable is False
        assert result.rejected_fields == ["owner_given_name"]


class TestCirculationCardOwnerIds:
    """RFC and CURP of the owner are separate optional fields."""

    def test_curp_printed_next_to_the_rfc_is_validated_and_not_prefilled(self):
        fields = {**CIRCULATION_CARD, "rfc": "HEGG560427AB3", "curp": "HEGG560427MVZRRL04"}

        result = _validate(fields, "circulation_card", "car")

        assert result.acceptable
        assert result.fields["curp"].check is FieldCheck.PASS
        assert result.fields["rfc"].check is FieldCheck.PASS
        assert "HEGG560427MVZRRL04" not in result.prefill.values()

    def test_curp_read_into_the_rfc_fails_the_rfc_without_rejecting_the_card(self):
        result = _validate({**CIRCULATION_CARD, "rfc": "HEGG560427MVZRRL04"}, "circulation_card", "car")

        assert result.acceptable
        assert result.fields["rfc"].reason is ValidationReason.LENGTH
        assert _codes(result) == []

    def test_wrong_curp_fails_only_its_field(self):
        result = _validate({**CIRCULATION_CARD, "curp": "HEGG560427"}, "circulation_card", "car")

        assert result.acceptable
        assert result.fields["curp"].reason is ValidationReason.LENGTH


class TestRejections:
    """Documents that are not acceptable get the 422 reason and no prefill."""

    def test_type_mismatch(self):
        result = _validate(INE, "circulation_card", "car", detected_type="ine")

        assert not result.acceptable
        assert result.rejection_reason is RejectionReason.WRONG_DOCUMENT
        assert result.prefill == {}
        assert _codes(result) == []

    def test_missing_key_field(self):
        result = _validate({**CIRCULATION_CARD, "plate": None}, "circulation_card", "car")

        assert not result.acceptable
        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
        assert result.rejected_fields == ["plate"]
        assert result.prefill == {}
        assert _codes(result) == []

    @pytest.mark.parametrize("name", ["engine_number", "owner_given_name", "owner_surnames"])
    def test_card_without_engine_number_or_owner_is_rejected(self, name):
        result = _validate({**CIRCULATION_CARD, name: None}, "circulation_card", "car")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
        assert result.rejected_fields == [name]

    def test_failed_key_field(self):
        result = _validate({**CIRCULATION_CARD, "year": "2033"}, "circulation_card", "car")

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["year"]
        assert _codes(result) == []


class TestPolicyCrossChecks:
    """A policy against the circulation card of the same registration."""

    def test_slight_vin_difference_takes_the_card_value_without_warning(self):
        result = _validate(
            {**INSURANCE_POLICY, "vin": "MR2BF8C30P00A4382"},
            "insurance_policy",
            "car",
            siblings=_card_sibling(),
            insurer_catalog=CATALOG,
        )

        assert result.acceptable
        assert result.fields["vin"].to_dict() == {"value": VIN, "check": "corrected", "raw_value": "MR2BF8C30P00A4382"}
        assert _codes(result) == []

    def test_clear_vin_difference_rejects_the_policy(self):
        result = _validate(
            {**INSURANCE_POLICY, "vin": "3N1AB7AP5KY123456"},
            "insurance_policy",
            "car",
            siblings=_card_sibling(),
            insurer_catalog=CATALOG,
        )

        assert result.rejection_reason is RejectionReason.CROSS_CHECK_CONFLICT
        assert result.rejected_fields == ["vin"]
        assert result.fields["vin"].reference_value == VIN
        assert result.prefill == {}
        assert result.warnings == []

    def test_vin_of_a_saved_car_wins(self):
        result = _validate(
            INSURANCE_POLICY,
            "insurance_policy",
            "car",
            entity={"vin": "3N1AB7AP5KY123456"},
            insurer_catalog=CATALOG,
        )

        assert result.rejection_reason is RejectionReason.CROSS_CHECK_CONFLICT

    def test_insurer_matched_in_the_catalog(self):
        result = _validate(INSURANCE_POLICY, "insurance_policy", "car", siblings=_card_sibling(), insurer_catalog=CATALOG)

        assert result.prefill == {
            "insurance_provider_id": 1,
            "policy_number": "EM 44238637",
            "start_date": "2024-03-01",
            "expiration_date": "2025-03-01",
        }
        assert result.expiry_date == "2025-03-01"
        assert _codes(result) == []

    def test_not_applicable_plates_are_not_compared(self):
        result = _validate(
            {**INSURANCE_POLICY, "plates": "NA"},
            "insurance_policy",
            "car",
            siblings=_card_sibling(),
            insurer_catalog=CATALOG,
        )

        assert result.fields["plates"].check is FieldCheck.UNVERIFIED
        assert _codes(result) == []

    def test_insurer_not_in_catalog(self):
        result = _validate({**INSURANCE_POLICY, "insurer": "HDI SEGUROS"}, "insurance_policy", "car", insurer_catalog=CATALOG)

        assert result.acceptable
        assert "insurance_provider_id" not in result.prefill
        assert _codes(result) == [(ValidationWarningCode.INSURER_NOT_IN_CATALOG, "insurer", None)]


class TestIneAndLicence:
    """Name of the INE against a licence-like sibling and the driver."""

    def _licence(self, full_name: str) -> dict[str, Level1Result]:
        return {"driver_license": Level1Result({"full_name": FieldResult(full_name, FieldCheck.UNVERIFIED)}, [])}

    def test_same_name_in_another_order(self):
        result = _validate(INE, "ine", "driver", siblings=self._licence("Gloria Hernández García"))

        assert result.acceptable
        assert result.prefill == {
            "name": "GLORIA",
            "surnames": "HERNANDEZ GARCIA",
            "identification_number": "HEGG560427MVZRRL04",
        }
        assert result.expiry_date == "2033-12-31"
        assert _codes(result) == []

    def test_given_name_with_a_digit_rejects_the_ine(self):
        result = _validate({**INE, "given_name": "GL0RIA"}, "ine", "driver")

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["given_name"]

    def test_second_surname_with_a_digit_is_warned_and_not_prefilled(self):
        result = _validate({**INE, "second_surname": "GARC1A"}, "ine", "driver")

        assert result.acceptable
        assert "surnames" not in result.prefill
        assert [(w.code, w.field, w.reason, w.form_fields) for w in result.warnings if w.code is not UNVERIFIED] == [
            (ValidationWarningCode.FIELD_FAILED, "second_surname", ValidationReason.FORMAT, ("surnames",)),
        ]

    def test_curp_that_does_not_match_the_name_initials_is_only_warned(self):
        result = _validate({**INE, "given_name": "ANA"}, "ine", "driver")

        assert result.acceptable
        assert result.fields["curp"].check is FieldCheck.PASS
        assert result.prefill["identification_number"] == "HEGG560427MVZRRL04"
        assert [w.to_dict() for w in result.warnings if w.code is not UNVERIFIED] == [
            {"code": "name_initials_mismatch", "field": "curp", "form_fields": ["identification_number"]},
        ]

    def test_birth_after_the_issue_year_does_not_reject_the_ine(self):
        result = _validate({**INE, "issue_year": "1950"}, "ine", "driver")

        assert result.acceptable
        assert result.fields["date_of_birth"].check is FieldCheck.PASS
        assert result.fields["issue_year"].check is FieldCheck.PASS

    def test_different_name_rejects_the_ine(self):
        result = _validate(INE, "ine", "driver", siblings=self._licence("GABRIELA FLORES RUIZ"))

        assert result.rejection_reason is RejectionReason.CROSS_CHECK_CONFLICT
        assert result.rejected_fields == ["full_name"]
        assert result.fields["full_name"].reference_value == "GABRIELA FLORES RUIZ"

    def test_close_name_of_the_existing_driver_is_accepted_without_warning(self):
        result = _validate(INE, "ine", "driver", entity={"name": "Gloria", "surnames": "Hernandes Garcia"})

        assert result.acceptable
        assert result.fields["full_name"].check is FieldCheck.CORRECTED
        assert _codes(result) == []

    @pytest.mark.parametrize("entity_type", ["driver", "associate"])
    def test_birth_date_contradicting_the_curp_rejects_the_ine(self, entity_type):
        result = _validate({**INE, "date_of_birth": "27/04/1957"}, "ine", entity_type)

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["curp"]
        assert result.prefill == {}
        assert result.warnings == []

    def test_sex_contradicting_the_curp_rejects_the_ine(self):
        result = _validate({**INE, "gender": "H"}, "ine", "driver")

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["curp"]

    def test_inconsistency_between_non_key_fields_does_not_reject(self):
        result = _validate({**INE, "clave_elector": "HRGRGL57042730M800"}, "ine", "associate")

        assert result.acceptable
        assert result.prefill["birth_date"] == "1956-04-27"

    def test_missing_split_name_rejects_the_ine(self):
        result = _validate({**INE, "given_name": None}, "ine", "driver")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
        assert result.rejected_fields == ["given_name"]


class TestInvoiceLetter:
    """Letter of a financed car against the circulation card."""

    def test_without_financier_is_acceptable(self):
        result = _validate({**INVOICE_LETTER, "financier": None}, "invoice_letter", "car", siblings=_card_sibling())

        assert result.acceptable
        assert result.prefill == {"financing_contract_number": "TFS-778812"}

    def test_vin_is_cross_checked(self):
        result = _validate({**INVOICE_LETTER, "vin": "3N1AB7AP5KY123456"}, "invoice_letter", "car", siblings=_card_sibling())

        assert result.rejection_reason is RejectionReason.CROSS_CHECK_CONFLICT


class TestPolicyDates:
    """Coverage dates are key fields of the policy."""

    def test_reversed_coverage_dates_reject_the_policy(self):
        policy = {**INSURANCE_POLICY, "coverage_start": "01/03/2025", "coverage_end": "01/03/2024"}

        result = _validate(policy, "insurance_policy", "car", insurer_catalog=CATALOG)

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["coverage_start", "coverage_end"]


class TestInvoice:
    """Billing value of an invoice whose amounts do not add up."""

    def test_total_that_does_not_add_up_is_not_prefilled(self):
        invoice = {
            "document_type": "FACTURA",
            "invoice_number": "A31012",
            "vin": VIN,
            "subtotal": "293017.24",
            "iva": "46882.76",
            "total": "389900.00",
        }

        result = _validate(invoice, "invoice", "car")

        assert result.fields["total"].reason is ValidationReason.AMOUNTS_MISMATCH
        assert result.prefill == {"bill_number": "A31012"}


class TestTaxStatusCertificate:
    """CSF of an associate against the INE."""

    def test_curp_and_birth_date_against_the_ine(self):
        siblings = {"ine": validate_level1(_extraction({**INE, "date_of_birth": "27/04/1957"}, "ine"), "ine")}

        result = _validate(TAX_STATUS_CERTIFICATE, "tax_status_certificate", "associate", siblings=siblings)

        assert result.rejection_reason is RejectionReason.CROSS_CHECK_CONFLICT
        assert result.rejected_fields == ["curp", "rfc"]
        assert result.fields["curp"].reference_value == "1957-04-27"
        assert result.fields["rfc"].reference_value == "1957-04-27"

    def test_rfc_and_curp_with_the_same_birth_date_as_the_ine_are_accepted(self):
        siblings = {"ine": validate_level1(_extraction(INE, "ine"), "ine")}

        result = _validate(TAX_STATUS_CERTIFICATE, "tax_status_certificate", "associate", siblings=siblings)

        assert result.acceptable is True

    def test_rfc_with_another_birth_date_than_the_curp_is_rejected(self):
        result = _validate(
            {**TAX_STATUS_CERTIFICATE, "rfc": "HEGG650427AB2"},
            "tax_status_certificate",
            "associate",
        )

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["rfc"]

    def test_twelve_character_rfc_is_not_compared_with_the_birth_date(self):
        siblings = {"ine": validate_level1(_extraction(INE, "ine"), "ine")}
        legal_entity = {
            **TAX_STATUS_CERTIFICATE,
            "rfc": "CLV0602102I4",
            "curp": "",
            "full_name": "AUTOS DEL NORTE, S.A. DE C.V.",
        }

        result = _validate(legal_entity, "tax_status_certificate", "associate", siblings=siblings)

        assert result.acceptable is True
        assert result.fields["rfc"].check is FieldCheck.PASS

    def test_full_name_with_a_digit_rejects_the_certificate(self):
        result = _validate(
            {**TAX_STATUS_CERTIFICATE, "full_name": "GRUPO 4 RUEDAS SA DE CV"},
            "tax_status_certificate",
            "associate",
        )

        assert result.rejection_reason is RejectionReason.VALIDATION_FAILED
        assert result.rejected_fields == ["full_name"]

    def test_legal_entity_rfc_is_not_compared_with_the_birth_date(self):
        siblings = {"ine": validate_level1(_extraction(INE, "ine"), "ine")}
        legal_entity = {**TAX_STATUS_CERTIFICATE, "rfc": "XAXX010101000", "curp": ""}

        result = _validate(legal_entity, "tax_status_certificate", "associate", siblings=siblings)

        assert result.acceptable is True


class TestContract:
    """Serializable output for the analysis endpoint."""

    def test_to_dict(self):
        result = _validate(
            {**COMPANY_CARD, "vin": "MR2BF8C30P0014362", "rfc": "CLV060210214"},
            "circulation_card",
            "car",
        )

        data = result.to_dict()
        failed = [warning for warning in data["warnings"] if warning["code"] != "field_unverified"]

        assert set(data) == {
            "fields",
            "prefill",
            "warnings",
            "expiry_date",
            "acceptable",
            "rejection_reason",
            "rejected_fields",
        }
        assert data["fields"]["rfc"] == {"value": "CLV0602102I4", "check": "corrected", "raw_value": "CLV060210214"}
        assert failed == [
            {"code": "field_failed", "field": "vin", "form_fields": ["vin"], "reason": "vin_check_digit"},
        ]
        assert data["acceptable"] is True
        assert data["rejection_reason"] is None
        assert data["rejected_fields"] == []

    def test_to_dict_of_a_cross_check_rejection(self):
        data = _validate(
            {**INVOICE_LETTER, "vin": "3N1AB7AP5KY123456"},
            "invoice_letter",
            "car",
            siblings=_card_sibling(),
        ).to_dict()

        assert data["rejection_reason"] == "cross_check_conflict"
        assert data["rejected_fields"] == ["vin"]
        assert data["fields"]["vin"]["reference_value"] == VIN

    def test_warning_names_the_form_fields_it_fills(self):
        result = _validate({**INE, "date_of_birth": "31/02/1956"}, "ine", "associate")

        assert _dicts(result) == [
            {"code": "field_failed", "field": "date_of_birth", "form_fields": ["birth_date"], "reason": "format"},
        ]

    def test_to_dict_of_a_rejection(self):
        data = _validate(INE, "circulation_card", "car", detected_type="ine").to_dict()

        assert data["acceptable"] is False
        assert data["rejection_reason"] == "wrong_document"
        assert data["prefill"] == {}


DRIVER_LICENSE = {
    "document_type": "LICENCIA DE CONDUCIR",
    "issuing_state": "NUEVO LEON",
    "license_number": "7310452",
    "license_type": "C",
    "full_name": "GLORIA HERNANDEZ GARCIA",
    "curp": "HEGG560427MVZRRL04",
    "birth_date": "27/04/1956",
    "issue_date": "15/01/2025",
    "expiry_date": "15/01/2028",
}
PROOF_OF_ADDRESS = {
    "document_type": "RECIBO DE AGUA",
    "issuer": "AGUA Y DRENAJE DE MONTERREY",
    "holder_name": "GLORIA HERNANDEZ GARCIA",
    "address": "C. JUAREZ 12, CENTRO, MONTERREY NL",
    "postal_code": "64000",
    "issue_date": "10/07/2026",
    "total_amount": "950.00",
}
AMORTIZATION_TABLE = {
    "document_type": "TABLA DE AMORTIZACION",
    "financier": "BANCO EJEMPLO",
    "payment_frequency": "MONTHLY",
    "number_of_payments": "36",
}


class TestDriverLicense:
    """A license is accepted with its number and name; its expiry comes from the expiry date."""

    def test_accepted_with_its_expiry(self):
        result = _validate(DRIVER_LICENSE, "driver_license", "driver")

        assert result.acceptable
        assert result.expiry_date == "2028-01-15"
        assert result.prefill == {}

    def test_permanent_license_has_no_expiry(self):
        result = _validate({**DRIVER_LICENSE, "expiry_date": "PERMANENTE"}, "driver_license", "driver")

        assert result.acceptable
        assert result.expiry_date is None

    def test_without_number_is_rejected(self):
        result = _validate({**DRIVER_LICENSE, "license_number": None}, "driver_license", "driver")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
        assert result.rejected_fields == ["license_number"]

    def test_name_different_from_the_ine_is_rejected(self):
        ine = {"ine": validate_level1(_extraction(INE, "ine"), "ine")}

        result = _validate({**DRIVER_LICENSE, "full_name": "GABRIELA FLORES RUIZ"}, "driver_license", "driver", siblings=ine)

        assert result.rejection_reason is RejectionReason.CROSS_CHECK_CONFLICT
        assert result.rejected_fields == ["full_name"]


class TestProofOfAddress:
    """A bill older than its maximum age is accepted with a warning."""

    @pytest.fixture(autouse=True)
    def today(self, monkeypatch):
        class Today(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 9, 1, tzinfo=tz)

        monkeypatch.setattr("app.documents.validation.level2.datetime", Today)

    def test_recent_bill_has_no_warning(self):
        result = _validate(PROOF_OF_ADDRESS, "proof_of_address", "driver")

        assert result.acceptable
        assert _dicts(result) == []

    def test_old_bill_is_accepted_with_a_warning(self):
        result = _validate({**PROOF_OF_ADDRESS, "issue_date": "01/05/2026"}, "proof_of_address", "driver")

        assert result.acceptable
        assert _dicts(result) == [{"code": "document_too_old", "field": "issue_date", "form_fields": []}]

    @pytest.mark.parametrize(("issue_date", "warned"), [("2026-06-03", False), ("2026-06-02", True)])
    def test_warning_starts_after_the_maximum_age(self, issue_date, warned):
        fields = {"issue_date": FieldResult(issue_date, FieldCheck.PASS)}

        assert bool(_too_old({"field": "issue_date", "days": 90}, fields)) is warned

    @pytest.mark.parametrize(
        "fields",
        [
            {},
            {"issue_date": FieldResult("2020-01-01", FieldCheck.UNVERIFIED)},
            {"issue_date": FieldResult("2020-01-01", FieldCheck.FAIL)},
            {"issue_date": FieldResult("ENERO 2020", FieldCheck.PASS)},
        ],
    )
    def test_untrusted_or_missing_date_has_no_age_warning(self, fields):
        assert _too_old({"field": "issue_date", "days": 90}, fields) == []

    def test_bill_without_a_printed_title_does_not_fail_the_document_type(self):
        result = _validate({**PROOF_OF_ADDRESS, "document_type": None}, "proof_of_address", "driver")

        assert result.acceptable
        assert result.fields["document_type"].check is FieldCheck.UNVERIFIED

    def test_without_address_is_rejected(self):
        result = _validate({**PROOF_OF_ADDRESS, "address": None}, "proof_of_address", "driver")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS


class TestAmortizationTable:
    """The table fills the financier and the term of the car financing."""

    def test_prefills_the_financier_and_the_term(self):
        result = _validate(AMORTIZATION_TABLE, "amortization_table", "car")

        assert result.acceptable
        assert result.prefill == {"financing_agency": "BANCO EJEMPLO", "financing_term_months": "36"}

    @pytest.mark.parametrize("frequency", ["BIWEEKLY", "WEEKLY", "OTHER", None])
    def test_term_is_not_prefilled_unless_the_payments_are_monthly(self, frequency):
        result = _validate({**AMORTIZATION_TABLE, "payment_frequency": frequency}, "amortization_table", "car")

        assert result.acceptable
        assert result.prefill == {"financing_agency": "BANCO EJEMPLO"}

    def test_without_number_of_payments_is_rejected(self):
        result = _validate({**AMORTIZATION_TABLE, "number_of_payments": None}, "amortization_table", "car")

        assert result.rejection_reason is RejectionReason.MISSING_KEY_FIELDS
