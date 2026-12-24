from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.documents.validation.engine import FieldResult
from app.documents.validation.protection import (
    FieldLock,
    protected_changes,
    registration_fields_requiring_owner,
    registration_locks,
    same_value,
)
from app.enum.auth import Role
from app.enum.document import FieldCheck, ValidationReason

CATALOG = [(1, "Quálitas"), (2, "AXA Seguros")]
NON_OWNERS = [Role.ADMIN, Role.EMPLOYEE, "auditor"]


def _passed(value: str) -> FieldResult:
    return FieldResult(value, FieldCheck.PASS)


def _card(**overrides: FieldResult) -> tuple[str, dict[str, FieldResult]]:
    fields = {
        "plate": _passed("XYZ1234"),
        "vin": _passed("1HGBH41JXMN109186"),
        "engine_number": _passed("ENG000001"),
        "brand": _passed("TOYOTA"),
        "model_line": _passed("COROLLA"),
        "year": _passed("2022"),
        "passengers": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        "owner_type": _passed("PERSON"),
        "owner_given_name": _passed("ANA"),
        "owner_surnames": _passed("PEREZ SOTO"),
        **overrides,
    }
    return "circulation_card", fields


_VIN_CHECK_DIGIT = FieldResult("1HGBH41JXMN109187", FieldCheck.FAIL, reason=ValidationReason.VIN_CHECK_DIGIT)
_MISSING = FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING)
_CONFLICT = FieldResult("XYZ1234", FieldCheck.CONFLICT, reference_value="XYZ1235")

REGISTRATION_CASES = [
    ("locked, same value", {}, {"plate": "xyz-1234"}, []),
    ("locked, other value", {}, {"plate": "XYZ9999"}, ["plate"]),
    ("locked, cleared", {}, {"plate": None}, ["plate"]),
    ("unverified, other value", {"brand": FieldResult("TOYOTA", FieldCheck.UNVERIFIED)}, {"make": "Nissan"}, []),
    ("vin check digit, other value", {"vin": _VIN_CHECK_DIGIT}, {"vin": "1HGBH41JXMN109186"}, []),
    ("blocking fail, empty", {"plate": _MISSING}, {"plate": None}, []),
    ("blocking fail, with value", {"plate": _MISSING}, {"plate": "XYZ1234"}, ["plate"]),
    ("conflict, with value", {"plate": _CONFLICT}, {"plate": "XYZ1234"}, ["plate"]),
    ("optional not present, filled", {}, {"passengers_number": 5}, []),
    ("not document-sourced", {}, {"odometer": 1500, "color": "Blanco"}, []),
    ("document-sourced, no analysis maps it", {}, {"bill_number": "F-100"}, ["bill_number"]),
    ("document-sourced, no analysis maps it, empty", {}, {"bill_number": ""}, []),
]


def _locks(*analyses):
    return registration_locks("car", analyses, CATALOG)


class TestSameValue:
    """Normalized comparison of submitted and stored or extracted values."""

    @pytest.mark.parametrize(
        ("first", "second"),
        [
            ("xyz-1234", "XYZ1234"),
            ("Pérez  Soto", "PEREZ SOTO"),
            ("Gris Plata", "gris plata"),
            (5, "5"),
            (Decimal("240000.00"), 240000.0),
            ("2022", 2022),
            (datetime(2027, 1, 31, 6, tzinfo=UTC), "2027-01-31"),
            (date(2027, 1, 31), datetime(2027, 1, 31, tzinfo=UTC)),
            (datetime(2027, 1, 31, 20, tzinfo=timezone(timedelta(hours=-6))), datetime(2027, 2, 1, 2, tzinfo=UTC)),
            ("2027-01-31T20:00:00-06:00", date(2027, 2, 1)),
            (None, ""),
            ("  ", None),
            ("-", None),
        ],
    )
    def test_equal(self, first, second):
        assert same_value(first, second)

    @pytest.mark.parametrize(
        ("first", "second"),
        [
            ("XYZ1234", "XYZ1235"),
            ("ANA", None),
            (None, "ANA"),
            (5, "6"),
            (5, "five"),
            (datetime(2027, 1, 31, tzinfo=UTC), "2027-02-01"),
            (date(2027, 1, 31), "not a date"),
            (date(2027, 1, 31), "2027-01-31garbage"),
            (5, "sNaN"),
            (Decimal("NaN"), "NaN"),
        ],
    )
    def test_different(self, first, second):
        assert not same_value(first, second)


class TestRegistrationLocks:
    """Lock of every mapped form field from the per-field results of the analyses."""

    def test_trusted_field_is_locked_to_its_value(self):
        assert _locks(_card())["plate"] == (FieldLock.LOCKED, "XYZ1234")

    def test_corrected_field_is_locked(self):
        corrected = FieldResult("XYZ1234", FieldCheck.CORRECTED, raw_value="XYZI234")
        assert _locks(_card(plate=corrected))["plate"] == (FieldLock.LOCKED, "XYZ1234")

    def test_unverified_field_with_a_value_is_editable(self):
        assert _locks(_card(brand=FieldResult("TOYOTA", FieldCheck.UNVERIFIED)))["make"] == (FieldLock.EDITABLE, None)

    def test_vin_with_a_wrong_check_digit_is_editable(self):
        vin = FieldResult("1HGBH41JXMN109187", FieldCheck.FAIL, reason=ValidationReason.VIN_CHECK_DIGIT)
        assert _locks(_card(vin=vin))["vin"] == (FieldLock.EDITABLE, None)

    def test_optional_field_not_present_is_editable(self):
        assert _locks(_card())["passengers_number"] == (FieldLock.EDITABLE, None)

    @pytest.mark.parametrize(
        "result",
        [
            FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING),
            FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.UNREADABLE),
            FieldResult("XYZ", FieldCheck.FAIL, reason=ValidationReason.FORMAT),
            FieldResult("XYZ1234", FieldCheck.CONFLICT, reference_value="XYZ1235"),
        ],
    )
    def test_blocking_fail_and_conflict_are_blocked(self, result):
        assert _locks(_card(plate=result))["plate"] == (FieldLock.BLOCKED, None)

    def test_field_from_several_sources_is_locked_when_every_read_part_is_trusted(self):
        fields = {
            "given_name": _passed("ANA"),
            "first_surname": _passed("PEREZ"),
            "second_surname": FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
        }
        locks = registration_locks("driver", [("ine", fields)], CATALOG)
        assert locks["surnames"] == (FieldLock.LOCKED, "PEREZ")

    def test_field_from_several_sources_is_editable_when_a_read_part_is_unverified(self):
        fields = {
            "given_name": _passed("ANA"),
            "first_surname": _passed("PEREZ"),
            "second_surname": FieldResult("SOTO", FieldCheck.UNVERIFIED),
        }
        locks = registration_locks("driver", [("ine", fields)], CATALOG)
        assert locks["surnames"] == (FieldLock.EDITABLE, None)

    def test_insurer_is_locked_to_the_catalog_id(self):
        policy = ("insurance_policy", {"insurer": _passed("QUALITAS COMPANIA DE SEGUROS")})
        assert _locks(policy)["insurance_provider_id"] == (FieldLock.LOCKED, 1)

    def test_insurer_not_in_the_catalog_is_editable(self):
        policy = ("insurance_policy", {"insurer": _passed("SEGUROS DESCONOCIDOS")})
        assert _locks(policy)["insurance_provider_id"] == (FieldLock.EDITABLE, None)

    def test_same_trusted_value_from_two_documents_is_locked(self):
        letter = ("invoice_letter", {"financier": _passed("FINANCIERA UNO")})
        contract = ("credit_contract", {"financier": _passed("Financiera Uno")})
        assert _locks(letter, contract)["financing_agency"] == (FieldLock.LOCKED, "FINANCIERA UNO")

    def test_different_trusted_values_from_two_documents_are_blocked(self):
        letter = ("invoice_letter", {"financier": _passed("FINANCIERA UNO")})
        contract = ("credit_contract", {"financier": _passed("FINANCIERA DOS")})
        assert _locks(letter, contract)["financing_agency"] == (FieldLock.BLOCKED, None)

    def test_trusted_value_wins_over_a_document_that_blocks_the_field(self):
        letter = ("invoice_letter", {"financier": _passed("FINANCIERA UNO")})
        contract = ("credit_contract", {"financier": FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING)})
        assert _locks(letter, contract)["financing_agency"] == (FieldLock.LOCKED, "FINANCIERA UNO")

    def test_title_words_transform_is_applied_to_the_locked_value(self):
        invoice = ("invoice", {"color": _passed("GRIS   PLATA")})
        assert _locks(invoice)["agency_color"] == (FieldLock.LOCKED, "Gris Plata")

    def test_ambiguous_insurer_is_editable(self):
        policy = ("insurance_policy", {"insurer": _passed("QUALITAS AXA")})
        assert _locks(policy)["insurance_provider_id"] == (FieldLock.EDITABLE, None)

    def test_different_insurers_from_two_policies_are_blocked(self):
        first = ("insurance_policy", {"insurer": _passed("QUALITAS")})
        second = ("insurance_policy", {"insurer": _passed("AXA SEGUROS")})
        assert _locks(first, second)["insurance_provider_id"] == (FieldLock.BLOCKED, None)

    def test_source_field_missing_from_the_results_is_blocked(self):
        name, fields = _card()
        del fields["plate"]
        assert _locks((name, fields))["plate"] == (FieldLock.BLOCKED, None)

    def test_surnames_without_the_first_surname_are_blocked(self):
        fields = {
            "given_name": _passed("ANA"),
            "first_surname": FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING),
            "second_surname": _passed("SOTO"),
        }
        locks = registration_locks("driver", [("ine", fields)], CATALOG)
        assert locks["surnames"] == (FieldLock.BLOCKED, None)

    def test_a_blocking_document_wins_over_an_editable_one(self):
        letter = ("invoice_letter", {"financier": FieldResult("FINANCIERA UNO", FieldCheck.UNVERIFIED)})
        contract = ("credit_contract", {"financier": FieldResult(None, FieldCheck.FAIL, reason=ValidationReason.MISSING)})
        assert _locks(letter, contract)["financing_agency"] == (FieldLock.BLOCKED, None)


class TestRegistrationFieldsRequiringOwner:
    """What a non-owner may send when registering, per field lock."""

    @pytest.mark.parametrize("role", NON_OWNERS)
    @pytest.mark.parametrize(
        ("case", "overrides", "submitted", "expected"),
        REGISTRATION_CASES,
        ids=[case[0] for case in REGISTRATION_CASES],
    )
    def test_non_owner(self, role, case, overrides, submitted, expected):
        offending = registration_fields_requiring_owner(role, "car", submitted, [_card(**overrides)], CATALOG)
        assert offending == expected, case

    @pytest.mark.parametrize(
        ("case", "overrides", "submitted", "expected"),
        REGISTRATION_CASES,
        ids=[case[0] for case in REGISTRATION_CASES],
    )
    def test_owner_may_send_any_value(self, case, overrides, submitted, expected):
        assert registration_fields_requiring_owner(Role.OWNER, "car", submitted, [_card(**overrides)], CATALOG) == [], (
            case,
            expected,
        )

    def test_lists_every_offending_field(self):
        submitted = {"plate": "XYZ9999", "vin": "2HGBH41JXMN109187", "odometer": 10}
        offending = registration_fields_requiring_owner(Role.ADMIN, "car", submitted, [_card()], CATALOG)
        assert offending == ["plate", "vin"]


class TestProtectedChanges:
    """Edit rule: a non-owner may not change a document-sourced field of a saved entity."""

    STORED = SimpleNamespace(plate="XYZ-1234", passengers_number=5, legal_owner_name="Ana", odometer=10)

    @pytest.mark.parametrize("role", NON_OWNERS)
    def test_changed_value_is_reported(self, role):
        changes = {"plate": "XYZ9999", "passengers_number": 7, "odometer": 20}
        assert protected_changes(role, "car", changes, self.STORED)[0] == ["plate", "passengers_number"]

    @pytest.mark.parametrize("role", NON_OWNERS)
    def test_same_normalized_value_is_accepted_and_keeps_the_stored_format(self, role):
        changes = {"plate": "xyz1234", "passengers_number": 5, "legal_owner_name": "ANA", "odometer": 20}
        assert protected_changes(role, "car", changes, self.STORED) == ([], {"odometer": 20})

    @pytest.mark.parametrize("role", NON_OWNERS)
    def test_clearing_a_value_is_a_change(self, role):
        assert protected_changes(role, "car", {"legal_owner_name": None}, self.STORED)[0] == ["legal_owner_name"]

    def test_owner_may_change_any_field(self):
        changes = {"plate": "XYZ9999", "legal_owner_name": "ANA"}
        assert protected_changes(Role.OWNER, "car", changes, self.STORED) == ([], changes)

    def test_unknown_entity_type_protects_nothing(self):
        assert protected_changes(Role.ADMIN, "garage", {"plate": "XYZ9999"}, self.STORED) == ([], {"plate": "XYZ9999"})

    def test_a_newly_mapped_field_is_protected_without_code_changes(self):
        specs = {"new_type": {"form_mapping": {"car": {"odometer": "odometer_reading"}}}}
        with patch("app.documents.validation.mapping.get_all_specs", return_value=specs):
            assert protected_changes(Role.ADMIN, "car", {"odometer": 20}, self.STORED)[0] == ["odometer"]
