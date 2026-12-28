import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from app.documents.extraction.base import ExtractionResult
from app.documents.extraction.retry import ExtractionRun
from app.documents.validation import FieldResult
from app.enum.document import ExpirySource, FieldCheck
from scripts.doc_regression import CaseResult, compare_fields, main, same_value, summarize

LICENSE = {
    "document_type": "LICENCIA DE CONDUCIR",
    "issuing_state": "NUEVO LEON",
    "license_number": "7310452",
    "full_name": "GLORIA HERNANDEZ GARCIA",
    "expiry_date": "15/01/2028",
}


def _run(fields: dict | None) -> ExtractionRun:
    result = None
    if fields is not None:
        result = ExtractionResult(
            detected_type="driver_license",
            issuing_state="NUEVO LEON",
            expiry_source=ExpirySource.PRINTED,
            fields=fields,
            unreadable_fields=[],
            model_version="test",
            input_tokens=10,
            output_tokens=5,
            estimated_cost=0.001,
            duration_ms=900,
            pages_sent=1,
        )
    return ExtractionRun(
        result=result,
        error=None if result else RuntimeError("down"),
        attempts=1,
        input_tokens=10,
        output_tokens=5,
        estimated_cost=0.001,
        duration_ms=900,
        calls=[],
    )


def main_sync(argv: list[str]) -> int:
    return asyncio.run(main(argv))


@pytest.fixture
def samples(tmp_path):
    (tmp_path / "license.pdf").write_bytes(b"%PDF-1.4")
    truth = {
        "cases": [
            {
                "name": "license",
                "declared_type": "driver_license",
                "entity_type": "driver",
                "files": ["license.pdf"],
                "expected": {"license_number": "7310452", "expiry_date": "2028-01-15", "issue_date": "2025-01-15"},
            },
        ],
    }
    (tmp_path / "ground_truth.json").write_text(json.dumps(truth), encoding="utf-8")
    return tmp_path


class TestComparison:
    """Values match after normalizing text and amounts."""

    @pytest.mark.parametrize(
        ("expected", "got"),
        [("Gloria Hernández", "GLORIA HERNANDEZ"), ("950", "950.00"), ("SMU-123-A", "SMU123A")],
    )
    def test_same_value(self, expected, got):
        assert same_value(expected, got)

    @pytest.mark.parametrize(("expected", "got"), [("7310452", "7310458"), ("950.00", "95000"), ("3.6", "36")])
    def test_different_value(self, expected, got):
        assert not same_value(expected, got)

    def test_compares_the_value_and_the_value_as_read(self):
        fields = {
            "expiry_date": FieldResult("2028-01-15", FieldCheck.PASS, raw_value="15/01/2028"),
            "license_number": FieldResult("731045Z", FieldCheck.FAIL),
        }

        assert compare_fields({"expiry_date": "15/01/2028", "license_number": "7310452", "rfc": "X"}, fields) == (
            ["expiry_date"],
            ["license_number", "rfc"],
        )

    def test_summary_per_type(self):
        results = [
            CaseResult("a", "ine", matched=["curp"], missed=["address"], checked=2, passed=2, cost=0.01, duration_ms=1000),
            CaseResult("b", "ine", matched=["curp"], checked=1, passed=0, acceptance_ok=False, duration_ms=3000),
        ]

        summary = summarize(results)["ine"]

        assert (summary["cases"], summary["matched"], summary["expected"]) == (2, 2, 3)
        assert (summary["checked"], summary["passed"], summary["acceptance_ok"]) == (3, 2, 1)
        assert summary["durations"] == [1000, 3000]


class TestMain:
    """Runs the cases through the pipeline and prints no extracted value."""

    def test_reports_the_case_without_values(self, samples, capsys):
        with patch("scripts.doc_regression.extract_with_retries", AsyncMock(return_value=_run(LICENSE))):
            code = main_sync([str(samples)])

        output = capsys.readouterr().out
        assert code == 0
        assert "license" in output
        assert "missed=issue_date" in output
        assert "2/3 (67%)" in output
        assert "7310452" not in output
        assert "GLORIA" not in output

    def test_unexpected_rejection_fails(self, samples, capsys):
        with patch(
            "scripts.doc_regression.extract_with_retries",
            AsyncMock(return_value=_run({**LICENSE, "license_number": None})),
        ):
            code = main_sync([str(samples)])

        assert code == 1
        assert "missing_key_fields" in capsys.readouterr().out

    def test_provider_error_fails(self, samples, capsys):
        with patch("scripts.doc_regression.extract_with_retries", AsyncMock(return_value=_run(None))):
            code = main_sync([str(samples)])

        assert code == 1
        assert "error=RuntimeError" in capsys.readouterr().out

    def test_filter_without_cases_passes(self, samples):
        with patch("scripts.doc_regression.extract_with_retries", AsyncMock()) as extract:
            code = main_sync([str(samples), "--type", "ine"])

        assert code == 0
        extract.assert_not_called()
