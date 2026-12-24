import pytest

from app.documents.extraction.base import ExtractionResult
from app.documents.registry import get_doc_type_spec
from app.documents.validation import NON_BLOCKING_REASONS, validate_level1
from app.documents.validation.engine import FieldResult, Level1Result, key_fields_of
from app.enum.document import ExpirySource, FieldCheck, ValidationReason

CIRCULATION_CARD = {
    "document_type": "TARJETA DE CIRCULACION",
    "owner_type": "PERSON",
    "owner_name": "GABRIELA FLORES RUIZ",
    "owner_given_name": "GABRIELA",
    "owner_surnames": "FLORES RUIZ",
    "rfc": "GODE561231GR8",
    "plate": "SMU-123-A",
    "vin": "MR2BF8C30P0014382",
    "engine_number": "2NR1234567",
    "brand": "TOYOTA",
    "model_line": "YARIS",
    "year": "2023",
    "fuel": "GASOLINA",
    "use": "PARTICULAR",
    "issue_date": "15/03/2024",
    "validity": "CONDICIONADA",
    "registration_number": "1234567890",
    "issuing_office": "MONTERREY",
    "state": "NUEVO LEON",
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
    "postal_code": "91000",
    "expiry_year": "2033",
    "issue_year": "2023",
    "gender": "M",
    "id_number": "IDMEX1234567890",
}
INVOICE = {
    "document_type": "FACTURA",
    "invoice_number": "FA-10234",
    "folio_fiscal": "6f0e1a2b-3c4d-5e6f-7a8b-9c0d1e2f3a4b",
    "issue_date": "2024-02-10",
    "issuer_name": "AUTOS DEL NORTE SA DE CV",
    "issuer_rfc": "CLV0602102I4",
    "customer_name": "GABRIELA FLORES RUIZ",
    "customer_rfc": "GODE561231GR8",
    "brand": "TOYOTA",
    "model_year": "2023",
    "vin": "MR2BF8C30P0014382",
    "engine_number": "2NR1234567",
    "subtotal": "$387,931.03",
    "iva": "$62,068.97",
    "total": "$450,000.00",
}
INVOICE_LETTER = {
    "document_type": "CARTA FACTURA",
    "financier": "TOYOTA FINANCIAL SERVICES",
    "contract_number": "TFS-778812",
    "vin": "MR2BF8C30P0014382",
    "customer_name": "GABRIELA FLORES RUIZ",
    "letter_date": "10 de febrero de 2024",
    "amount": "450,000.00",
    "model_year": "2023",
    "validity": "30 DIAS",
}
INSURANCE_POLICY = {
    "document_type": "POLIZA DE SEGURO DE AUTOMOVILES",
    "insurer": "QUALITAS",
    "policy_number": "EM 44238637",
    "coverage_start": "01/03/2024",
    "coverage_end": "01/03/2025",
    "issue_date": "28/02/2024",
    "insured_name": "GABRIELA FLORES RUIZ",
    "rfc": "GODE561231GR8",
    "brand": "TOYOTA",
    "model_year": "2023",
    "vin": "MR2BF8C30P0014382",
    "engine_number": "2NR1234567",
    "net_premium": "10,000.00",
    "policy_fee": "600.00",
    "iva": "1,696.00",
    "total_premium": "12,296.00",
}
TAX_STATUS_CERTIFICATE = {
    "document_type": "CONSTANCIA DE SITUACION FISCAL",
    "rfc": "GODE561231GR8",
    "full_name": "GABRIELA FLORES RUIZ",
    "tax_regime": "SUELDOS Y SALARIOS",
    "postal_code": "64000",
    "issue_date": "05/01/2025",
}
CREDIT_CONTRACT = {
    "financier": "TOYOTA FINANCIAL SERVICES",
    "quote_date": "02/02/2024",
    "customer_name": "GABRIELA FLORES RUIZ",
    "vehicle_version": "YARIS CORE",
    "vehicle_year": "2023",
    "vehicle_price": "$450,000.00",
    "down_payment": "$90,000.00",
    "amount_financed": "$360,000.00",
    "loan_term_months": "48",
    "monthly_payment": "$9,850.00",
    "annual_rate": "12.9%",
    "cat_average": "18.5%",
    "first_receipt_amount": "$9,850.00",
    "offer_name": "PLAN 48",
}


def _extraction(fields: dict, declared_type: str, *, detected_type: str | None = None, unreadable=()) -> ExtractionResult:
    return ExtractionResult(
        detected_type=detected_type or declared_type,
        issuing_state=None,
        expiry_source=ExpirySource.NONE,
        fields=fields,
        unreadable_fields=list(unreadable),
        model_version="test",
        input_tokens=0,
        output_tokens=0,
        estimated_cost=0.0,
        duration_ms=0,
        pages_sent=1,
    )


class TestCompletedTypes:
    """One real-shaped extraction per completed type validates without failures."""

    @pytest.mark.parametrize(
        ("doc_type", "fields"),
        [
            ("circulation_card", CIRCULATION_CARD),
            ("ine", INE),
            ("invoice", INVOICE),
            ("invoice_letter", INVOICE_LETTER),
            ("insurance_policy", INSURANCE_POLICY),
            ("tax_status_certificate", TAX_STATUS_CERTIFICATE),
            ("credit_contract", CREDIT_CONTRACT),
        ],
    )
    def test_every_field_of_the_type_is_reported_and_nothing_fails(self, doc_type, fields):
        result = validate_level1(_extraction(fields, doc_type), doc_type)

        assert list(result.fields) == list(get_doc_type_spec(doc_type)["fields"])
        assert [name for name, field in result.fields.items() if field.check is FieldCheck.FAIL] == []
        assert result.reasons == []

    def test_circulation_card_values(self):
        fields = validate_level1(_extraction(CIRCULATION_CARD, "circulation_card"), "circulation_card").fields

        assert fields["plate"].to_dict() == {"value": "SMU123A", "check": "pass", "raw_value": "SMU-123-A"}
        assert fields["vin"].to_dict() == {"value": "MR2BF8C30P0014382", "check": "pass"}
        assert fields["issue_date"].to_dict() == {"value": "2024-03-15", "check": "pass", "raw_value": "15/03/2024"}
        assert fields["validity"].to_dict() == {"value": "CONDICIONADA", "check": "unverified", "reason": "non_date_value"}
        assert fields["brand"].to_dict() == {"value": "TOYOTA", "check": "unverified"}
        assert fields["card_number"].to_dict() == {"value": None, "check": "unverified", "reason": "not_present"}

    def test_invoice_amounts_are_normalized(self):
        fields = validate_level1(_extraction(INVOICE, "invoice"), "invoice").fields

        assert (fields["subtotal"].value, fields["iva"].value, fields["total"].value) == ("387931.03", "62068.97", "450000.00")
        assert fields["folio_fiscal"].value == "6F0E1A2B3C4D5E6F7A8B9C0D1E2F3A4B"


class TestMissingAndUnreadable:
    """F4: unreadable, missing and not present."""

    def test_unreadable_field_fails(self):
        fields = {**INE, "curp": None}

        result = validate_level1(_extraction(fields, "ine", unreadable=["curp"]), "ine")

        assert result.fields["curp"].to_dict() == {"value": None, "check": "fail", "reason": "unreadable"}

    @pytest.mark.parametrize("name", ["curp", "given_name", "clave_elector"])
    def test_absent_key_or_expected_field_is_missing_even_if_not_flagged(self, name):
        result = validate_level1(_extraction({**INE, name: None}, "ine"), "ine")

        assert result.fields[name].to_dict() == {"value": None, "check": "fail", "reason": "missing"}

    def test_absent_optional_field_is_not_present(self):
        result = validate_level1(_extraction({**INE, "postal_code": None}, "ine"), "ine")

        assert result.fields["postal_code"].to_dict() == {"value": None, "check": "unverified", "reason": "not_present"}

    def test_blank_value_counts_as_absent(self):
        result = validate_level1(_extraction({**INE, "curp": "   "}, "ine"), "ine")

        assert result.fields["curp"].reason is ValidationReason.MISSING

    def test_owner_name_parts_are_missing_only_for_a_person_owner(self):
        person = validate_level1(
            _extraction({**CIRCULATION_CARD, "owner_given_name": None}, "circulation_card"),
            "circulation_card",
        )
        company = validate_level1(
            _extraction({**CIRCULATION_CARD, "owner_type": "COMPANY", "owner_given_name": None}, "circulation_card"),
            "circulation_card",
        )

        assert person.fields["owner_given_name"].reason is ValidationReason.MISSING
        assert company.fields["owner_given_name"].reason is ValidationReason.NOT_PRESENT

    @pytest.mark.parametrize("printed", ["NA", "n/a", "S/P", "No aplica", "SIN  PLACAS"])
    def test_not_applicable_marker_counts_as_absent(self, printed):
        result = validate_level1(_extraction({**INSURANCE_POLICY, "plates": printed}, "insurance_policy"), "insurance_policy")

        assert result.fields["plates"].to_dict() == {"value": None, "check": "unverified", "reason": "not_present"}


class TestFieldResults:
    """Correction, failures and non-blocking flags."""

    def test_corrected_value_keeps_what_the_model_read(self):
        result = validate_level1(
            _extraction({**TAX_STATUS_CERTIFICATE, "rfc": "CLV060210214"}, "tax_status_certificate"),
            "tax_status_certificate",
        )

        assert result.fields["rfc"].to_dict() == {"value": "CLV0602102I4", "check": "corrected", "raw_value": "CLV060210214"}

    def test_value_without_a_compacting_rule_is_upper_cased(self):
        fields = {**CIRCULATION_CARD, "brand": "Toyota", "engine_number": "2nr  1234567"}

        result = validate_level1(_extraction(fields, "circulation_card"), "circulation_card").fields

        assert result["brand"].to_dict() == {"value": "TOYOTA", "check": "unverified", "raw_value": "Toyota"}
        assert result["engine_number"].to_dict() == {"value": "2NR 1234567", "check": "unverified", "raw_value": "2nr  1234567"}

    def test_full_width_digits_are_folded_before_the_rules(self):
        fields = {**INE, "curp": "HEGG56\uff10\uff14\uff12\uff17MVZRRL04", "issue_year": "\uff12\uff10\uff12\uff13"}

        result = validate_level1(_extraction(fields, "ine"), "ine").fields

        assert (result["curp"].check, result["curp"].value) == (FieldCheck.PASS, "HEGG560427MVZRRL04")
        assert (result["issue_year"].check, result["issue_year"].value) == (FieldCheck.PASS, "2023")

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("curp", "HEGG56\u0660\u0664\u0662\u0667MVZRRL04"),
            ("postal_code", "\u0669\u0661\u0660\u0660\u0660"),
            ("id_number", "IDMEX\u0661234567890"),
        ],
    )
    def test_non_ascii_digits_fail_without_crashing(self, name, value):
        result = validate_level1(_extraction({**INE, name: value}, "ine"), "ine")

        assert (result.fields[name].check, result.fields[name].reason) == (FieldCheck.FAIL, ValidationReason.FORMAT)

    def test_failing_field(self):
        result = validate_level1(_extraction({**INE, "curp": "HEGG560427MVZRRL05"}, "ine"), "ine")

        assert result.fields["curp"].to_dict() == {"value": "HEGG560427MVZRRL05", "check": "fail", "reason": "check_digit"}

    def test_vin_check_digit_is_a_non_blocking_reason(self):
        result = validate_level1(
            _extraction({**CIRCULATION_CARD, "vin": "MR2BF8C30P0014362"}, "circulation_card"),
            "circulation_card",
        )

        assert result.fields["vin"].reason is ValidationReason.VIN_CHECK_DIGIT
        assert result.fields["vin"].reason in NON_BLOCKING_REASONS
        assert ValidationReason.CHECK_DIGIT not in NON_BLOCKING_REASONS


class TestDocumentReasons:
    """Type mismatch and internal consistency."""

    def test_type_mismatch(self):
        result = validate_level1(_extraction(INE, "ine", detected_type="driver_license"), "ine")

        assert result.reasons == [ValidationReason.TYPE_MISMATCH]

    def test_unknown_detected_type_is_a_mismatch(self):
        result = validate_level1(_extraction(INE, "ine", detected_type="unknown"), "ine")

        assert result.reasons == [ValidationReason.TYPE_MISMATCH]

    def test_amounts_mismatch(self):
        result = validate_level1(_extraction({**INVOICE, "total": "$405,000.00"}, "invoice"), "invoice")

        assert result.reasons == [ValidationReason.AMOUNTS_MISMATCH]

    def test_curp_against_birth_date_and_sex(self):
        result = validate_level1(_extraction({**INE, "date_of_birth": "27/04/1965", "gender": "H"}, "ine"), "ine")

        assert result.reasons == [ValidationReason.INCONSISTENT_BIRTH_DATE, ValidationReason.INCONSISTENT_SEX]

    def test_coverage_dates_out_of_order(self):
        fields = {**INSURANCE_POLICY, "coverage_start": "01/03/2025", "coverage_end": "01/03/2024"}

        result = validate_level1(_extraction(fields, "insurance_policy"), "insurance_policy")

        assert result.reasons == [ValidationReason.DATES_OUT_OF_ORDER]

    def test_expiry_before_issue(self):
        result = validate_level1(_extraction({**INE, "expiry_year": "2013"}, "ine"), "ine")

        assert result.reasons == [ValidationReason.DATES_OUT_OF_ORDER]

    def test_name_with_a_digit_fails_with_format(self):
        result = validate_level1(_extraction({**INE, "given_name": "GL0RIA"}, "ine"), "ine")

        assert result.fields["given_name"] == FieldResult("GL0RIA", FieldCheck.FAIL, reason=ValidationReason.FORMAT)

    def test_well_formed_name_stays_unverified(self):
        result = validate_level1(_extraction({**INE, "given_name": "Gloria"}, "ine"), "ine")

        assert result.fields["given_name"] == FieldResult("GLORIA", FieldCheck.UNVERIFIED, raw_value="Gloria")

    def test_ine_issued_before_the_birth_year(self):
        result = validate_level1(_extraction({**INE, "issue_year": "1956"}, "ine"), "ine")

        assert result.reasons == [ValidationReason.DATES_OUT_OF_ORDER]

    def test_consistency_skips_failed_fields(self):
        result = validate_level1(_extraction({**INVOICE, "total": "SIN VALOR"}, "invoice"), "invoice")

        assert result.fields["total"].check is FieldCheck.FAIL
        assert result.reasons == []

    def test_type_mismatch_comes_first(self):
        result = validate_level1(
            _extraction({**INVOICE, "total": "$1.00"}, "invoice", detected_type="invoice_letter"),
            "invoice",
        )

        assert result.reasons == [ValidationReason.TYPE_MISMATCH, ValidationReason.AMOUNTS_MISMATCH]


class TestContract:
    """Serialized output consumed by PGZ-171 and PGZ-124."""

    def test_to_dict(self):
        result = validate_level1(
            _extraction({**TAX_STATUS_CERTIFICATE, "rfc": "CLV060210214"}, "tax_status_certificate", detected_type="ine"),
            "tax_status_certificate",
        )

        data = result.to_dict()

        assert data["reasons"] == ["type_mismatch"]
        assert data["fields"]["rfc"] == {"value": "CLV0602102I4", "check": "corrected", "raw_value": "CLV060210214"}
        assert data["fields"]["curp"] == {"value": None, "check": "unverified", "reason": "not_present"}

    def test_type_without_definition(self):
        result = validate_level1(_extraction({}, "contract"), "contract")

        assert result.fields == {}
        assert result.reasons == []


class TestSerialization:
    """Level-1 results survive a round trip through their stored form."""

    def test_round_trip(self):
        result = Level1Result(
            fields={
                "curp": FieldResult("PELJ800101HNLRPN09", FieldCheck.CORRECTED, raw_value="PELJ8OO101HNLRPN09"),
                "vin": FieldResult("X", FieldCheck.FAIL, reason=ValidationReason.VIN_CHECK_DIGIT),
                "plate": FieldResult("ABC1234", FieldCheck.CONFLICT, reference_value="ABC1235"),
            },
            reasons=[ValidationReason.TYPE_MISMATCH],
        )

        assert Level1Result.from_dict(result.to_dict()) == result

    def test_empty_dict(self):
        assert Level1Result.from_dict({}) == Level1Result(fields={}, reasons=[])


OWNER_VALIDATION = {
    "key_fields": ["plate", "owner_type"],
    "key_fields_when": {"field": "owner_type", "values": {"PERSON": ["given_name"], "COMPANY": ["legal_name"]}},
}


class TestConditionalKeyFields:
    """Key fields that depend on the trusted value of another field."""

    @pytest.mark.parametrize(
        ("selector", "expected"),
        [
            (FieldResult("PERSON", FieldCheck.PASS), ["plate", "owner_type", "given_name"]),
            (FieldResult("COMPANY", FieldCheck.PASS), ["plate", "owner_type", "legal_name"]),
            (FieldResult("TRUST", FieldCheck.FAIL, reason=ValidationReason.FORMAT), ["plate", "owner_type"]),
        ],
        ids=["person", "company", "untrusted"],
    )
    def test_key_fields_follow_the_selector(self, selector, expected):
        assert key_fields_of(OWNER_VALIDATION, {"owner_type": selector}) == expected

    def test_without_selector_value_only_the_fixed_key_fields(self):
        assert key_fields_of(OWNER_VALIDATION, {}) == ["plate", "owner_type"]

    def test_type_without_conditional_key_fields(self):
        assert key_fields_of({"key_fields": ["vin"]}, {}) == ["vin"]
