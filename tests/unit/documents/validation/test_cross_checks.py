import pytest

from app.documents.validation.cross_checks import (
    Match,
    compare_codes,
    compare_curp_birth_date,
    compare_names,
    compare_rfc_birth_date,
    levenshtein,
    run_cross_checks,
)
from app.documents.validation.engine import FieldResult, Level1Result
from app.enum.document import FieldCheck, ValidationReason

VIN = "MR2BF8C30P0014382"
POLICY_CHECKS = [
    {"field": "vin", "compare": "code", "siblings": {"circulation_card": "vin"}, "entity": "vin"},
    {"field": "plates", "compare": "code", "siblings": {"circulation_card": "plate"}, "entity": "plate"},
]
POLICY_KEY_FIELDS = ["insurer", "policy_number", "coverage_start", "coverage_end", "vin"]


def _card(**values: str) -> dict[str, Level1Result]:
    return {"circulation_card": Level1Result({name: FieldResult(value, FieldCheck.PASS) for name, value in values.items()}, [])}


def _policy(vin: str = VIN, plates: str = "SMU123A") -> dict[str, FieldResult]:
    return {"vin": FieldResult(vin, FieldCheck.PASS), "plates": FieldResult(plates, FieldCheck.UNVERIFIED)}


class TestCompareCodes:
    """Tolerance on compact identifiers."""

    def test_same_after_compacting(self):
        assert compare_codes("smu-123-a", "SMU123A") is Match.SAME

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("MR2BF8C30P0014362", Match.CLOSE), ("MR2BF8C30P0024362", Match.DIFFERENT), ("MR2BF8C30P0099999", Match.DIFFERENT)],
    )
    def test_long_field_by_matching_ratio(self, value, expected):
        assert compare_codes(value, VIN) is expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("SMU124A", Match.SHORT_CLOSE), ("SMU12A", Match.SHORT_CLOSE), ("SMX124A", Match.DIFFERENT)],
    )
    def test_short_field_by_edit_distance(self, value, expected):
        assert compare_codes(value, "SMU123A") is expected

    @pytest.mark.parametrize(
        ("first", "second", "expected"),
        [("", "", 0), ("ABC", "ABD", 1), ("ABC", "AC", 1), ("KITTEN", "SITTING", 3)],
    )
    def test_levenshtein(self, first, second, expected):
        assert levenshtein(first, second) == expected


class TestCompareNames:
    """Names ignoring accents, order and abbreviations."""

    @pytest.mark.parametrize(
        ("value", "reference"),
        [
            ("HERNANDEZ GARCIA GLORIA", "Gloria Hernández García"),
            ("MA. JOSE PEÑA LOPEZ", "MARIA JOSE PEÑA LOPEZ"),
        ],
    )
    def test_same(self, value, reference):
        assert compare_names(value, reference) is Match.SAME

    @pytest.mark.parametrize(
        ("value", "reference"),
        [
            ("JUAN C. PEREZ LOPEZ", "JUAN CARLOS PEREZ LOPEZ"),
            ("GLORIA HERNANDES GARCIA", "GLORIA HERNANDEZ GARCIA"),
        ],
    )
    def test_close(self, value, reference):
        assert compare_names(value, reference) is Match.CLOSE

    @pytest.mark.parametrize(
        ("value", "reference"),
        [
            ("GLORIA HERNANDEZ GARCIA", "GABRIELA FLORES RUIZ"),
            ("JUAN PEREZ", "JUAN PEREZ LOPEZ CARLOS"),
            ("JUAN X. PEREZ LOPEZ", "JUAN CARLOS PEREZ LOPEZ"),
        ],
    )
    def test_different(self, value, reference):
        assert compare_names(value, reference) is Match.DIFFERENT


class TestCompareCurpBirthDate:
    """Birth date encoded in a CURP."""

    @pytest.mark.parametrize(
        ("curp", "birth_date", "expected"),
        [
            ("HEGG560427MVZRRL04", "1956-04-27", Match.SAME),
            ("HEGG560427MVZRRL04", "1957-04-27", Match.DIFFERENT),
            ("HEGG560427", "1956-04-27", Match.DIFFERENT),
        ],
    )
    def test_compare(self, curp, birth_date, expected):
        assert compare_curp_birth_date(curp, birth_date) is expected


class TestCompareRfcBirthDate:
    """Birth date encoded in a person RFC; legal entity and generic RFCs encode none."""

    @pytest.mark.parametrize(
        ("rfc", "birth_date", "expected"),
        [
            ("HEGG560427AB1", "1956-04-27", Match.SAME),
            ("HEGG560427AB1", "1956-04-28", Match.DIFFERENT),
            ("ABC560427AB1", "1999-01-01", Match.NOT_COMPARABLE),
            ("XAXX010101000", "1956-04-27", Match.NOT_COMPARABLE),
            ("XEXX010101000", "1956-04-27", Match.NOT_COMPARABLE),
        ],
    )
    def test_compare(self, rfc, birth_date, expected):
        assert compare_rfc_birth_date(rfc, birth_date) is expected


class TestRunCrossChecks:
    """Conflicts and normalized values between a document, its siblings and the entity."""

    def test_same_values_produce_nothing(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(),
            POLICY_KEY_FIELDS,
            _card(vin=VIN, plate="SMU-123-A"),
            None,
        )

        assert fields == _policy()
        assert conflicts == []

    def test_slight_difference_takes_the_reference_value(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(vin="MR2BF8C30P0014362"),
            POLICY_KEY_FIELDS,
            _card(vin=VIN),
            None,
        )

        assert fields["vin"].to_dict() == {"value": VIN, "check": "corrected", "raw_value": "MR2BF8C30P0014362"}
        assert conflicts == []

    def test_normalized_value_keeps_the_original_reading(self):
        own = FieldResult(
            "MR2BF8C30P0014362",
            FieldCheck.FAIL,
            raw_value="MR2-BF8C30P0014362",
            reason=ValidationReason.VIN_CHECK_DIGIT,
        )

        fields, _ = run_cross_checks(POLICY_CHECKS, {**_policy(), "vin": own}, POLICY_KEY_FIELDS, _card(vin=VIN), None)

        assert fields["vin"].to_dict() == {"value": VIN, "check": "corrected", "raw_value": "MR2-BF8C30P0014362"}

    def test_clear_difference_is_a_conflict_with_the_reference(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(vin="3N1AB7AP5KY123456"),
            POLICY_KEY_FIELDS,
            _card(vin=VIN),
            None,
        )

        assert fields["vin"].to_dict() == {"value": "3N1AB7AP5KY123456", "check": "conflict", "reference_value": VIN}
        assert conflicts == ["vin"]

    def test_short_field_within_one_edit_is_close_when_another_key_field_matches(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(plates="SMU124A"),
            POLICY_KEY_FIELDS,
            _card(vin=VIN, plate="SMU123A"),
            None,
        )

        assert (fields["plates"].check, fields["plates"].value) == (FieldCheck.CORRECTED, "SMU123A")
        assert conflicts == []

    def test_short_field_within_one_edit_is_a_conflict_without_another_exact_key_field(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(plates="SMU124A"),
            POLICY_KEY_FIELDS,
            _card(plate="SMU123A"),
            None,
        )

        assert fields["plates"].check is FieldCheck.CONFLICT
        assert conflicts == ["plates"]

    def test_the_short_field_itself_does_not_count_as_the_other_exact_key_field(self):
        checks = [{"field": "plate", "compare": "code", "siblings": {"circulation_card": "plate"}, "entity": "plate"}]
        values = {"plate": FieldResult("SMU123A", FieldCheck.PASS)}

        fields, _ = run_cross_checks(checks, values, ["plate"], _card(plate="SMU124A"), {"plate": "SMU123A"})

        assert fields["plate"].check is FieldCheck.CONFLICT

    def test_first_conflicting_reference_is_kept(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(vin="3N1AB7AP5KY123456"),
            POLICY_KEY_FIELDS,
            _card(vin=VIN),
            {"vin": "1HGCM82633A004352"},
        )

        assert fields["vin"].reference_value == "1HGCM82633A004352"
        assert conflicts == ["vin"]

    def test_a_conflict_wins_over_a_close_reference(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(vin="MR2BF8C30P0014362"),
            POLICY_KEY_FIELDS,
            _card(vin=VIN),
            {"vin": "3N1AB7AP5KY123456"},
        )

        assert (fields["vin"].check, fields["vin"].value) == (FieldCheck.CONFLICT, "MR2BF8C30P0014362")
        assert conflicts == ["vin"]

    def test_entity_is_compared_too(self):
        fields, conflicts = run_cross_checks(
            POLICY_CHECKS,
            _policy(),
            POLICY_KEY_FIELDS,
            {},
            {"vin": "3N1AB7AP5KY123456", "plate": None},
        )

        assert fields["vin"].reference_value == "3N1AB7AP5KY123456"
        assert conflicts == ["vin"]

    def test_entity_reference_joins_several_form_fields(self):
        checks = [{"field": "full_name", "compare": "name", "entity": ["name", "surnames"]}]
        values = {"full_name": FieldResult("HERNANDEZ GARCIA GLORIA", FieldCheck.UNVERIFIED)}

        fields, conflicts = run_cross_checks(checks, values, [], {}, {"name": "Gloria", "surnames": "Hernández García"})

        assert fields == values
        assert conflicts == []

    @pytest.mark.parametrize(
        "own",
        [
            FieldResult(None, FieldCheck.UNVERIFIED, reason=ValidationReason.NOT_PRESENT),
            FieldResult("X", FieldCheck.FAIL, reason=ValidationReason.FORMAT),
        ],
    )
    def test_absent_or_failed_field_is_not_compared(self, own):
        fields, conflicts = run_cross_checks(POLICY_CHECKS, {**_policy(), "vin": own}, POLICY_KEY_FIELDS, _card(vin=VIN), None)

        assert fields["vin"] is own
        assert conflicts == []

    def test_non_blocking_failure_is_compared(self):
        own = FieldResult("3N1AB7AP5KY123456", FieldCheck.FAIL, reason=ValidationReason.VIN_CHECK_DIGIT)

        fields, _ = run_cross_checks(POLICY_CHECKS, {**_policy(), "vin": own}, POLICY_KEY_FIELDS, _card(vin=VIN), None)

        assert fields["vin"].check is FieldCheck.CONFLICT
        assert fields["vin"].reason is ValidationReason.VIN_CHECK_DIGIT

    def test_failed_sibling_value_is_not_a_reference(self):
        siblings = {
            "circulation_card": Level1Result({"vin": FieldResult("X", FieldCheck.FAIL, reason=ValidationReason.FORMAT)}, []),
        }

        assert run_cross_checks(POLICY_CHECKS, _policy(), POLICY_KEY_FIELDS, siblings, None)[1] == []

    def test_rfc_with_another_birth_date_than_the_ine_is_a_conflict(self):
        checks = [{"field": "rfc", "compare": "rfc_birth_date", "siblings": {"ine": "date_of_birth"}, "entity": "birth_date"}]
        siblings = {"ine": Level1Result({"date_of_birth": FieldResult("1957-04-27", FieldCheck.PASS)}, [])}
        values = {"rfc": FieldResult("HEGG560427AB1", FieldCheck.PASS)}

        fields, conflicts = run_cross_checks(checks, values, ["rfc"], siblings, {"birth_date": "1956-04-27"})

        assert conflicts == ["rfc"]
        assert fields["rfc"].check is FieldCheck.CONFLICT
        assert fields["rfc"].reference_value == "1957-04-27"

    def test_not_comparable_outcome_is_ignored(self):
        checks = [{"field": "rfc", "compare": "rfc_birth_date", "entity": "birth_date"}]
        values = {"rfc": FieldResult("XAXX010101000", FieldCheck.PASS)}

        fields, conflicts = run_cross_checks(checks, values, ["rfc"], {}, {"birth_date": "1956-04-27"})

        assert fields == values
        assert conflicts == []

    def test_not_comparable_outcome_does_not_count_as_an_exact_key_field(self):
        checks = [
            {"field": "rfc", "compare": "rfc_birth_date", "entity": "birth_date"},
            {"field": "folio", "compare": "code", "entity": "folio"},
        ]
        values = {"rfc": FieldResult("ABC560427AB1", FieldCheck.PASS), "folio": FieldResult("AB12", FieldCheck.PASS)}

        _, conflicts = run_cross_checks(checks, values, ["rfc", "folio"], {}, {"birth_date": "1956-04-27", "folio": "AB13"})

        assert conflicts == ["folio"]
