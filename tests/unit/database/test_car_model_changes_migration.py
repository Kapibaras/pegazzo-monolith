import importlib.util
from pathlib import Path

import pytest

_MIGRATION_PATH = Path(__file__).parents[3] / "alembic" / "versions" / "f2c6a9d4e8b1_car_model_changes_pgz_178.py"


@pytest.fixture(scope="module")
def migration():
    spec = importlib.util.spec_from_file_location("car_model_changes_pgz_178", _MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestTransmissionCode:
    """Legacy free-text transmissions mapped to TM / TA / TA_CVT."""

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("Automatic", "TA"),
            ("automatic", "TA"),
            (" Automático ", "TA"),
            ("automatica", "TA"),
            ("AUTOMÁTICA", "TA"),
            ("auto", "TA"),
            ("TA", "TA"),
            ("AT", "TA"),
            ("Manual", "TM"),
            ("Estándar", "TM"),
            ("estandar", "TM"),
            ("Standard", "TM"),
            ("TM", "TM"),
            ("MT", "TM"),
            ("CVT", "TA_CVT"),
            ("cvt", "TA_CVT"),
        ],
    )
    def test_known_values(self, migration, value, expected):
        assert migration.transmission_code(value) == expected

    @pytest.mark.parametrize("value", ["Semi-automatic", "", "DSG", None])
    def test_unknown_values_have_no_code(self, migration, value):
        assert migration.transmission_code(value) is None


class TestUnknownTransmissions:
    """Values that block the upgrade until they are normalized."""

    def test_lists_only_unknown_values_in_original_form(self, migration):
        values = ["Automatic", "Semi-automatic", "Manual", "DSG", "cvt"]

        assert migration.unknown_transmissions(values) == ["Semi-automatic", "DSG"]

    def test_all_known_values_return_empty(self, migration):
        assert migration.unknown_transmissions(["Automatic", "Manual", "AT", "CVT"]) == []


def test_revision_hangs_from_previous_head(migration):
    assert migration.down_revision == "e7a3c9d1f5b2"
