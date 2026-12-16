import pytest

from app.documents.extraction.base import ExtractionResult
from app.documents.registry import get_doc_type_spec
from app.documents.validation.acceptance import evaluate_acceptance, expiry_date
from app.documents.validation.engine import FieldResult, Level1Result
from app.enum.document import ExpirySource, FieldCheck, RejectionReason, ValidationReason

KEY_FIELDS = ["plate", "vin", "year"]


def _level1(reasons=(), **overrides: FieldResult) -> Level1Result:
    fields = {
        "plate": FieldResult("SMU123A", FieldCheck.PASS),
        "vin": FieldResult("MR2BF8C30P0014382", FieldCheck.PASS),
        "year": FieldResult("2023", FieldCheck.PASS),
        "fuel": FieldResult("GASOLINA", FieldCheck.UNVERIFIED),
    }
    return Level1Result({**fields, **overrides}, list(reasons))


def _extraction(expiry_source: ExpirySource = ExpirySource.PRINTED) -> ExtractionResult:
    return ExtractionResult(
        detected_type="circulation_card",
        issuing_state=None,
        expiry_source=expiry_source,
        fields={},
        unreadable_fields=[],
        model_version="test",
        input_tokens=0,
        output_tokens=0,
        estimated_cost=0.0,
        duration_ms=0,
        pages_sent=1,
    )


class TestAcceptanceRule:
    """Which documents are acceptable."""

    def test_valid_document(self):
        assert evaluate_acceptance(_level1(), KEY_FIELDS) == (None, [])

    def test_type_mismatch(self):
        assert evaluate_acceptance(_level1([ValidationReason.TYPE_MISMATCH]), KEY_FIELDS) == (
            RejectionReason.WRONG_DOCUMENT,
            [],
        )

    @pytest.mark.parametrize("reason", [ValidationReason.MISSING, ValidationReason.UNREADABLE])
    def test_missing_or_unreadable_key_field(self, reason):
        level1 = _level1(plate=FieldResult(None, FieldCheck.FAIL, reason=reason))

        assert evaluate_acceptance(level1, KEY_FIELDS) == (RejectionReason.MISSING_KEY_FIELDS, ["plate"])

    def test_failed_key_field(self):
        level1 = _level1(year=FieldResult("2033", FieldCheck.FAIL, reason=ValidationReason.OUT_OF_RANGE))

        assert evaluate_acceptance(level1, KEY_FIELDS) == (RejectionReason.VALIDATION_FAILED, ["year"])

    def test_missing_wins_and_every_offending_field_is_listed(self):
        level1 = _level1(
            plate=FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING),
            year=FieldResult("2033", FieldCheck.FAIL, reason=ValidationReason.OUT_OF_RANGE),
        )

        assert evaluate_acceptance(level1, KEY_FIELDS) == (RejectionReason.MISSING_KEY_FIELDS, ["plate", "year"])

    def test_vin_check_digit_is_acceptable(self):
        level1 = _level1(vin=FieldResult("MR2BF8C30P0014362", FieldCheck.FAIL, reason=ValidationReason.VIN_CHECK_DIGIT))

        assert evaluate_acceptance(level1, KEY_FIELDS) == (None, [])

    def test_corrected_key_field_is_acceptable(self):
        level1 = _level1(plate=FieldResult("SMU123A", FieldCheck.CORRECTED, raw_value="SMU12EA"))

        assert evaluate_acceptance(level1, KEY_FIELDS) == (None, [])

    def test_non_key_failures_do_not_reject(self):
        level1 = _level1(fuel=FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING))

        assert evaluate_acceptance(level1, KEY_FIELDS) == (None, [])

    def test_inconsistent_key_field_rejects(self):
        assert evaluate_acceptance(_level1(), KEY_FIELDS, ["year"]) == (RejectionReason.VALIDATION_FAILED, ["year"])

    def test_inconsistent_field_is_listed_once(self):
        level1 = _level1(year=FieldResult("2033", FieldCheck.FAIL, reason=ValidationReason.OUT_OF_RANGE))

        assert evaluate_acceptance(level1, KEY_FIELDS, ["year", "plate"]) == (
            RejectionReason.VALIDATION_FAILED,
            ["year", "plate"],
        )

    def test_consistency_reasons_do_not_reject(self):
        assert evaluate_acceptance(_level1([ValidationReason.DATES_OUT_OF_ORDER]), KEY_FIELDS) == (None, [])


class TestExpiryDate:
    """Expiry of `has_expiry` types."""

    CARD = get_doc_type_spec("circulation_card")

    @pytest.mark.parametrize(
        ("validity", "expected"),
        [
            (FieldResult("2027-03-15", FieldCheck.PASS, raw_value="15/03/2027"), "2027-03-15"),
            (FieldResult("CONDICIONADA", FieldCheck.UNVERIFIED, reason=ValidationReason.NON_DATE_VALUE), None),
            (FieldResult("PERMANENTE", FieldCheck.UNVERIFIED, reason=ValidationReason.NON_DATE_VALUE), None),
            (FieldResult("31/02/2025", FieldCheck.FAIL, reason=ValidationReason.FORMAT), None),
            (FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT), None),
        ],
    )
    def test_from_the_expiry_field(self, validity, expected):
        assert expiry_date(self.CARD, _level1(validity=validity), _extraction()) == expected

    def test_none_when_the_model_reports_no_expiry(self):
        level1 = _level1(validity=FieldResult("2027-03-15", FieldCheck.PASS))

        assert expiry_date(self.CARD, level1, _extraction(ExpirySource.NONE)) is None

    def test_ine_expiry_year_is_the_last_day_of_the_year(self):
        level1 = Level1Result({"expiry_year": FieldResult("2033", FieldCheck.PASS)}, [])

        assert expiry_date(get_doc_type_spec("ine"), level1, _extraction()) == "2033-12-31"

    @pytest.mark.parametrize("name", ["invoice", "credit_contract"])
    def test_types_without_expiry_field(self, name):
        level1 = Level1Result({"issue_date": FieldResult("2024-02-10", FieldCheck.PASS)}, [])

        assert expiry_date(get_doc_type_spec(name), level1, _extraction()) is None
