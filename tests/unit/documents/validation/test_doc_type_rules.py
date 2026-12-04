import inspect

import pytest

from app.documents.registry import get_all_specs, get_doc_type_spec
from app.documents.validation.consistency import CHECKS
from app.documents.validation.rules import get_validator

SPECS = get_all_specs()


@pytest.mark.parametrize("name", sorted(SPECS))
class TestValidationBlock:
    """Every doc type declares a valid level-1 validation block."""

    def test_block_shape(self, name):
        spec = SPECS[name]

        assert "validators" not in spec
        assert set(spec["validation"]) == {"key_fields", "rules", "consistency"}

    def test_key_fields_and_rules_reference_fields_of_the_type(self, name):
        validation, fields = SPECS[name]["validation"], set(SPECS[name].get("fields", {}))

        assert set(validation["key_fields"]) <= fields
        assert set(validation["rules"]) <= fields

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


@pytest.mark.parametrize(
    ("name", "key_fields"),
    [
        ("circulation_card", ["plate", "vin", "brand", "model_line", "year"]),
        ("ine", ["curp", "full_name", "expiry_year"]),
        ("invoice", ["vin", "invoice_number"]),
        ("invoice_letter", ["financier", "contract_number", "vin"]),
        ("insurance_policy", ["insurer", "policy_number", "coverage_start", "coverage_end", "vin"]),
        ("tax_status_certificate", ["rfc", "full_name"]),
        ("credit_contract", []),
        ("driver_license", []),
        ("proof_of_address", []),
        ("amortization_table", []),
    ],
)
def test_key_fields(name, key_fields):
    assert get_doc_type_spec(name)["validation"]["key_fields"] == key_fields
