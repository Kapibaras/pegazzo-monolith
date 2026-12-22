import pytest

from app.documents.validation.engine import FieldResult
from app.documents.validation.mapping import (
    ai_sourced_form_fields,
    build_prefill,
    form_mapping,
    is_prefillable,
    match_insurer,
)
from app.enum.document import FieldCheck, ValidationReason, ValidationWarningCode

CATALOG = [(1, "Quálitas"), (2, "AXA Seguros"), (3, "GNP Seguros"), (4, "Chubb Seguros México")]

PERSON_INE = {
    "given_name": FieldResult("GLORIA", FieldCheck.UNVERIFIED),
    "first_surname": FieldResult("HERNANDEZ", FieldCheck.UNVERIFIED),
    "second_surname": FieldResult("GARCIA", FieldCheck.UNVERIFIED),
    "curp": FieldResult("HEGG560427MVZRRL04", FieldCheck.PASS),
    "date_of_birth": FieldResult("1956-04-27", FieldCheck.PASS),
    "address": FieldResult("C. JUAREZ 12", FieldCheck.UNVERIFIED),
}


def _passed(value: str) -> FieldResult:
    return FieldResult(value, FieldCheck.PASS)


def _prefill(declared_type: str, entity_type: str, values: dict[str, FieldResult], catalog=CATALOG):
    return build_prefill(form_mapping(declared_type, entity_type, values), values, catalog)


class TestPrefillRule:
    """Which field results are prefilled."""

    @pytest.mark.parametrize(
        "result",
        [
            FieldResult("ABC123", FieldCheck.PASS),
            FieldResult("CLV0602102I4", FieldCheck.CORRECTED, raw_value="CLV060210214"),
            FieldResult("TOYOTA", FieldCheck.UNVERIFIED),
            FieldResult("MR2BF8C30P0014362", FieldCheck.FAIL, reason=ValidationReason.VIN_CHECK_DIGIT),
        ],
    )
    def test_prefilled(self, result):
        assert is_prefillable(result)

    @pytest.mark.parametrize(
        "result",
        [
            FieldResult("19", FieldCheck.FAIL, reason=ValidationReason.FORMAT),
            FieldResult("MR2BF8C30P0014382", FieldCheck.CONFLICT, reference_value="3N1CN7AE9RK408877"),
            FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING),
            FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.UNREADABLE),
            FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        ],
    )
    def test_not_prefilled(self, result):
        assert not is_prefillable(result)


class TestCarMappings:
    """Vehicle form fields filled by each car document."""

    def test_circulation_card(self):
        values = {
            "plate": _passed("SMU123A"),
            "vin": _passed("MR2BF8C30P0014382"),
            "engine_number": FieldResult("2NR1234567", FieldCheck.UNVERIFIED),
            "brand": FieldResult("TOYOTA", FieldCheck.UNVERIFIED),
            "model_line": FieldResult("YARIS", FieldCheck.UNVERIFIED),
            "year": _passed("2023"),
            "passengers": FieldResult("5", FieldCheck.UNVERIFIED),
            "owner_type": _passed("PERSON"),
            "owner_given_name": FieldResult("GABRIELA", FieldCheck.UNVERIFIED),
            "owner_surnames": FieldResult("FLORES RUIZ", FieldCheck.UNVERIFIED),
            "validity": FieldResult("2027-03-15", FieldCheck.PASS),
        }

        assert _prefill("circulation_card", "car", values) == (
            {
                "plate": "SMU123A",
                "vin": "MR2BF8C30P0014382",
                "engine_serial_number": "2NR1234567",
                "make": "TOYOTA",
                "model": "YARIS",
                "year": "2023",
                "passengers_number": "5",
                "legal_owner_type": "PERSON",
                "legal_owner_name": "GABRIELA",
                "legal_owner_surnames": "FLORES RUIZ",
            },
            [],
        )

    def test_company_owner_fills_the_legal_name_and_no_surnames(self):
        values = {
            "owner_type": _passed("COMPANY"),
            "owner_name": FieldResult("TRANSPORTES DEL NORTE SA DE CV", FieldCheck.UNVERIFIED),
            "owner_given_name": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
            "owner_surnames": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        }

        assert _prefill("circulation_card", "car", values) == (
            {"legal_owner_type": "COMPANY", "legal_owner_name": "TRANSPORTES DEL NORTE SA DE CV"},
            [],
        )

    def test_owner_fields_are_not_mapped_without_a_trusted_owner_type(self):
        values = {
            "owner_type": FieldResult("OTHER", FieldCheck.FAIL, reason=ValidationReason.FORMAT),
            "owner_name": FieldResult("FLORES RUIZ GABRIELA", FieldCheck.UNVERIFIED),
            "owner_given_name": FieldResult("GABRIELA", FieldCheck.UNVERIFIED),
            "owner_surnames": FieldResult("FLORES RUIZ", FieldCheck.UNVERIFIED),
        }

        assert (
            form_mapping("circulation_card", "car", values)
            .keys()
            .isdisjoint(
                {"legal_owner_name", "legal_owner_surnames"},
            )
        )
        assert _prefill("circulation_card", "car", values) == ({}, [])

    def test_owner_not_split_by_the_model_is_not_prefilled(self):
        values = {
            "owner_type": _passed("PERSON"),
            "owner_name": FieldResult("FLORES RUIZ GABRIELA", FieldCheck.UNVERIFIED),
            "owner_given_name": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
            "owner_surnames": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        }

        prefill, _ = _prefill("circulation_card", "car", values)

        assert "legal_owner_name" not in prefill
        assert "legal_owner_surnames" not in prefill

    def test_failed_field_stays_empty(self):
        values = {
            "plate": FieldResult("SMU123A", FieldCheck.PASS),
            "year": FieldResult("2033", FieldCheck.FAIL, reason=ValidationReason.OUT_OF_RANGE),
        }

        assert _prefill("circulation_card", "car", values) == ({"plate": "SMU123A"}, [])

    def test_invoice(self):
        values = {
            "invoice_number": FieldResult("FA-10234", FieldCheck.UNVERIFIED),
            "total": _passed("450000.00"),
            "color": FieldResult("gris   plata", FieldCheck.UNVERIFIED),
        }

        assert _prefill("invoice", "car", values) == (
            {"bill_number": "FA-10234", "unit_billing_value": "450000.00", "agency_color": "Gris Plata"},
            [],
        )

    def test_invoice_without_value(self):
        values = {
            "invoice_number": FieldResult("FA-10234", FieldCheck.UNVERIFIED),
            "total": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        }

        assert _prefill("invoice", "car", values) == ({"bill_number": "FA-10234"}, [])

    def test_invoice_letter(self):
        values = {
            "financier": FieldResult("TOYOTA FINANCIAL SERVICES", FieldCheck.UNVERIFIED),
            "contract_number": FieldResult("TFS-778812", FieldCheck.UNVERIFIED),
        }

        assert _prefill("invoice_letter", "car", values) == (
            {"financing_agency": "TOYOTA FINANCIAL SERVICES", "financing_contract_number": "TFS-778812"},
            [],
        )

    def test_insurance_policy(self):
        values = {
            "insurer": FieldResult("QUALITAS COMPAÑIA DE SEGUROS, S.A. DE C.V.", FieldCheck.UNVERIFIED),
            "policy_number": _passed("EM 44238637"),
            "coverage_start": _passed("2024-03-01"),
            "coverage_end": _passed("2025-03-01"),
        }

        assert _prefill("insurance_policy", "car", values) == (
            {
                "insurance_provider_id": 1,
                "policy_number": "EM 44238637",
                "start_date": "2024-03-01",
                "expiration_date": "2025-03-01",
            },
            [],
        )

    def test_insurer_not_in_catalog_is_not_prefilled(self):
        values = {"insurer": FieldResult("SEGUROS ATLAS", FieldCheck.UNVERIFIED), "policy_number": _passed("A-1")}

        assert _prefill("insurance_policy", "car", values) == (
            {"policy_number": "A-1"},
            [(ValidationWarningCode.INSURER_NOT_IN_CATALOG, "insurer")],
        )

    def test_credit_contract(self):
        values = {
            "financier": FieldResult("TOYOTA FINANCIAL SERVICES", FieldCheck.UNVERIFIED),
            "loan_term_months": _passed("48"),
            "quote_date": _passed("2024-02-02"),
        }

        assert _prefill("credit_contract", "car", values) == (
            {"financing_agency": "TOYOTA FINANCIAL SERVICES", "financing_term_months": "48"},
            [],
        )


class TestPersonMappings:
    """Driver and associate form fields filled by the INE and the CSF."""

    def test_ine_for_a_driver(self):
        assert _prefill("ine", "driver", PERSON_INE) == (
            {"name": "GLORIA", "surnames": "HERNANDEZ GARCIA", "identification_number": "HEGG560427MVZRRL04"},
            [],
        )

    def test_ine_for_an_associate_never_fills_the_address(self):
        assert _prefill("ine", "associate", PERSON_INE) == (
            {"name": "GLORIA", "surnames": "HERNANDEZ GARCIA", "curp": "HEGG560427MVZRRL04", "birth_date": "1956-04-27"},
            [],
        )

    def test_surnames_without_second_surname(self):
        values = {**PERSON_INE, "second_surname": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT)}

        assert _prefill("ine", "driver", values)[0]["surnames"] == "HERNANDEZ"

    def test_surnames_are_skipped_when_the_first_surname_failed(self):
        values = {**PERSON_INE, "first_surname": FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.UNREADABLE)}

        assert "surnames" not in _prefill("ine", "driver", values)[0]

    def test_surnames_are_skipped_when_the_second_surname_failed(self):
        values = {**PERSON_INE, "second_surname": FieldResult("G4RCIA", FieldCheck.FAIL, reason=ValidationReason.FORMAT)}

        assert "surnames" not in _prefill("ine", "driver", values)[0]

    def test_surnames_are_skipped_when_the_second_surname_is_unreadable(self):
        values = {**PERSON_INE, "second_surname": FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.UNREADABLE)}

        assert "surnames" not in _prefill("ine", "driver", values)[0]

    def test_tax_status_certificate_only_fills_the_rfc_of_an_associate(self):
        values = {
            "rfc": _passed("GODE561231GR8"),
            "curp": _passed("HEGG560427MVZRRL04"),
            "full_name": FieldResult("GABRIELA FLORES RUIZ", FieldCheck.UNVERIFIED),
        }

        assert _prefill("tax_status_certificate", "associate", values) == ({"rfc": "GODE561231GR8"}, [])

    @pytest.mark.parametrize(
        ("declared_type", "entity_type"),
        [("driver_license", "driver"), ("proof_of_address", "driver"), ("amortization_table", "car"), ("ine", "car")],
    )
    def test_types_without_mapping(self, declared_type, entity_type):
        assert form_mapping(declared_type, entity_type, {}) == {}


class TestInsurerCatalog:
    """Insurer name to catalog id."""

    @pytest.mark.parametrize(
        ("printed", "expected"),
        [
            ("Quálitas", 1),
            ("AXA", 2),
            ("QUALITAS COMPAÑIA DE SEGUROS, S.A. DE C.V.", 1),
            ("AXA SEGUROS, S.A. DE C.V.", 2),
            ("Chubb Seguros Mexico S.A.", 4),
        ],
    )
    def test_match(self, printed, expected):
        assert match_insurer(printed, CATALOG) == (expected, None)

    def test_not_in_catalog(self):
        assert match_insurer("HDI SEGUROS", CATALOG) == (None, ValidationWarningCode.INSURER_NOT_IN_CATALOG)

    def test_ambiguous(self):
        catalog = [(1, "Banorte Seguros"), (2, "Generali")]

        assert match_insurer("SEGUROS BANORTE GENERALI", catalog) == (None, ValidationWarningCode.INSURER_AMBIGUOUS)

    def test_exact_name_wins_over_a_shorter_one(self):
        catalog = [(1, "GNP"), (2, "GNP Vida")]

        assert match_insurer("GNP VIDA", catalog) == (2, None)


class TestAiSourcedFormFields:
    """Form fields filled by documents, protected by PGZ-184."""

    def test_car(self):
        assert ai_sourced_form_fields("car") == {
            "plate",
            "vin",
            "engine_serial_number",
            "make",
            "model",
            "year",
            "passengers_number",
            "legal_owner_type",
            "legal_owner_name",
            "legal_owner_surnames",
            "bill_number",
            "unit_billing_value",
            "agency_color",
            "financing_agency",
            "financing_contract_number",
            "financing_term_months",
            "insurance_provider_id",
            "policy_number",
            "start_date",
            "expiration_date",
        }

    def test_driver(self):
        assert ai_sourced_form_fields("driver") == {"name", "surnames", "identification_number"}

    def test_associate(self):
        assert ai_sourced_form_fields("associate") == {"name", "surnames", "rfc", "curp", "birth_date"}

    def test_entity_without_documents(self):
        assert ai_sourced_form_fields("garage") == frozenset()
