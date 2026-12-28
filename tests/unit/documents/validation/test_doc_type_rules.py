import inspect

import pytest

from app.documents.registry import get_all_specs, get_doc_type_spec
from app.documents.validation.consistency import CHECKS
from app.documents.validation.cross_checks import COMPARISONS
from app.documents.validation.mapping import TRANSFORMS, mapping_sources
from app.documents.validation.rules import get_validator

SPECS = get_all_specs()


@pytest.mark.parametrize("name", sorted(SPECS))
class TestValidationBlock:
    """Every doc type declares a valid level-1 validation block."""

    def test_block_shape(self, name):
        spec = SPECS[name]

        assert "validators" not in spec
        assert set(spec["validation"]) - {"name_initials", "key_fields_when", "max_age"} == {
            "key_fields",
            "rules",
            "consistency",
            "cross_checks",
        }

    def test_key_fields_and_rules_reference_fields_of_the_type(self, name):
        validation, fields = SPECS[name]["validation"], set(SPECS[name].get("fields", {}))

        assert set(validation["key_fields"]) <= fields
        assert set(validation["rules"]) <= fields
        when = validation.get("key_fields_when")
        if when:
            assert when["field"] in validation["key_fields"]
            for conditional in when["values"].values():
                assert set(conditional) <= fields

    def test_rules_name_known_validators(self, name):
        for validators in SPECS[name]["validation"]["rules"].values():
            assert validators
            for validator in validators:
                assert callable(get_validator(validator))

    def test_consistency_checks_are_known_and_get_their_fields(self, name):
        fields = set(SPECS[name].get("fields", {}))
        for entry in SPECS[name]["validation"]["consistency"]:
            check, _ = CHECKS[entry["check"]]

            assert set(entry["fields"]) <= fields
            assert len(entry["fields"]) == len(inspect.signature(check).parameters)
            assert entry.get("distrust", entry["fields"][0]) in entry["fields"]

    def test_cross_checks_compare_fields_with_other_types_or_the_entity(self, name):
        fields = set(SPECS[name].get("fields", {}))
        for entry in SPECS[name]["validation"]["cross_checks"]:
            assert entry["field"] in fields
            assert entry["compare"] in COMPARISONS
            assert entry.get("siblings") or entry.get("entity")
            for doc_type in entry.get("siblings", {}):
                assert doc_type in SPECS

    def test_max_age_reads_a_date_field_of_the_type(self, name):
        validation = SPECS[name]["validation"]
        max_age = validation.get("max_age")
        if max_age:
            assert set(max_age) == {"field", "days"}
            assert validation["rules"][max_age["field"]] == ["date"]
            assert max_age["days"] > 0

    def test_name_initials_read_fields_of_the_type(self, name):
        fields = set(SPECS[name].get("fields", {}))
        for entry in SPECS[name]["validation"].get("name_initials", []):
            assert (
                {"code", "first_surname", "given_name"}
                <= set(entry)
                <= {"code", "first_surname", "second_surname", "given_name"}
            )
            assert set(entry.values()) <= fields

    def test_form_mapping_reads_fields_of_the_type_for_allowed_entities(self, name):
        spec = SPECS[name]
        fields = set(spec.get("fields", {}))
        for entity_type, mapping in spec["form_mapping"].items():
            assert entity_type in spec["allowed_entity_types"]
            for source in mapping.values():
                if isinstance(source, dict) and "by" in source:
                    assert source["by"] in fields
                    options = [option for key, option in source.items() if key != "by"]
                else:
                    options = [source]
                for option in options:
                    sources, transform = mapping_sources(option)

                    assert set(sources) <= fields
                    assert transform is None or transform in TRANSFORMS


def test_every_form_field_has_one_owner_document():
    owners: dict[tuple[str, str], list[str]] = {}
    for name, spec in SPECS.items():
        for entity_type, mapping in spec["form_mapping"].items():
            for form_field in mapping:
                owners.setdefault((entity_type, form_field), []).append(name)

    shared = {field: names for field, names in owners.items() if len(names) > 1}

    assert shared == {
        ("car", "financing_agency"): ["amortization_table", "credit_contract", "invoice_letter"],
        ("car", "financing_term_months"): ["amortization_table", "credit_contract"],
    }


@pytest.mark.parametrize(
    ("name", "key_fields"),
    [
        (
            "circulation_card",
            ["plate", "vin", "engine_number", "brand", "model_line", "year", "owner_type"],
        ),
        ("ine", ["curp", "given_name", "first_surname", "expiry_year"]),
        ("invoice", ["vin", "invoice_number"]),
        ("invoice_letter", ["contract_number", "vin"]),
        ("insurance_policy", ["insurer", "policy_number", "coverage_start", "coverage_end", "vin"]),
        ("tax_status_certificate", ["rfc", "full_name"]),
        ("credit_contract", []),
        ("driver_license", ["license_number", "full_name"]),
        ("proof_of_address", ["address", "issue_date"]),
        ("amortization_table", ["number_of_payments"]),
    ],
)
def test_key_fields(name, key_fields):
    assert get_doc_type_spec(name)["validation"]["key_fields"] == key_fields
