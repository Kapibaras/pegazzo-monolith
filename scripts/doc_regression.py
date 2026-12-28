"""Measure the document extraction over a local sample set (PGZ-166).

Usage:
    python -m scripts.doc_regression <samples_dir> [--type driver_license] [--case name]

`<samples_dir>` holds the sample files and `ground_truth.json` (both outside the repository):

    {
      "insurer_catalog": [[1, "Quálitas"]],
      "cases": [
        {
          "name": "license_nl",
          "declared_type": "driver_license",
          "entity_type": "driver",
          "files": ["driver_license/driver_license_01.pdf"],
          "expected": {"license_number": "7310452", "expiry_date": "2028-01-15"},
          "acceptable": true
        }
      ]
    }

Each case runs the quality gate, the extraction with retries, level 1 and level 2, as the analysis endpoint does.
Only field names, counts, cost and duration are printed, never the values. The exit code is 1 when a case is
accepted or rejected differently from its `acceptable` / `rejection_reason`.
"""

import argparse
import asyncio
import json
import mimetypes
import re
import statistics
import sys
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.documents.extraction import ExtractionFile, get_document_extractor
from app.documents.extraction.retry import extract_with_retries
from app.documents.quality import get_quality_gate
from app.documents.validation import validate_level1, validate_level2
from app.enum.document import FieldCheck

PASSING_CHECKS = frozenset({FieldCheck.PASS, FieldCheck.CORRECTED})


class ClosedBreaker:
    """Breaker that never pauses the provider calls of the script."""

    async def is_open(self) -> bool:
        """Return that provider calls go on."""
        return False

    async def trip(self, _reason: str) -> None:
        """Ignore provider failures."""


@dataclass
class CaseResult:
    """Outcome of one sample: matching and missed fields, checks, acceptance, cost and duration."""

    name: str
    declared_type: str
    matched: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    checked: int = 0
    passed: int = 0
    acceptance_ok: bool = True
    outcome: str = ""
    cost: float = 0.0
    duration_ms: int = 0
    error: str | None = None


def normalize(value: Any) -> str:
    """Upper-case alphanumeric form of a value, without accents, to compare it with the ground truth."""
    text = unicodedata.normalize("NFKD", str(value if value is not None else ""))
    text = "".join(char for char in text if not unicodedata.combining(char)).upper()
    return re.sub(r"[^A-Z0-9]", "", text)


def same_value(expected: Any, got: Any) -> bool:
    """Return whether *got* matches *expected*: the same amount when both are numbers, else the same normalized text."""
    try:
        return abs(float(str(expected).replace(",", "")) - float(str(got).replace(",", ""))) < 0.01
    except (TypeError, ValueError):
        return normalize(expected) == normalize(got)


def compare_fields(expected: dict[str, Any], fields: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Split the expected fields into matched and missed, comparing with the level-1 value (or the raw value)."""
    matched, missed = [], []
    for name, value in expected.items():
        result = fields.get(name)
        candidates = [] if result is None else [result.value, result.raw_value]
        (matched if any(same_value(value, candidate) for candidate in candidates) else missed).append(name)
    return matched, missed


def summarize(results: list[CaseResult]) -> dict[str, dict[str, Any]]:
    """Aggregate the case results per document type."""
    summary: dict[str, dict[str, Any]] = {}
    for result in results:
        entry = summary.setdefault(
            result.declared_type,
            {
                "cases": 0,
                "matched": 0,
                "expected": 0,
                "checked": 0,
                "passed": 0,
                "acceptance_ok": 0,
                "cost": 0.0,
                "durations": [],
            },
        )
        entry["cases"] += 1
        entry["matched"] += len(result.matched)
        entry["expected"] += len(result.matched) + len(result.missed)
        entry["checked"] += result.checked
        entry["passed"] += result.passed
        entry["acceptance_ok"] += int(result.acceptance_ok)
        entry["cost"] += result.cost
        entry["durations"].append(result.duration_ms)
    return summary


def _ratio(part: int, total: int) -> str:
    return f"{part}/{total} ({part / total:.0%})" if total else "-"


def _outcome(validation) -> str:
    return "accepted" if validation.acceptable else validation.rejection_reason.value


async def run_case(case: dict[str, Any], base: Path, catalog: list[tuple[int, str]]) -> CaseResult:
    """Run one sample through the analysis pipeline and compare it with its ground truth."""
    declared_type = case["declared_type"]
    result = CaseResult(case["name"], declared_type)
    gate = get_quality_gate()
    files = []
    for name in case["files"]:
        path = base / name
        mime_type = mimetypes.guess_type(path.name)[0] or "application/pdf"
        quality = gate.check(path.read_bytes(), mime_type, declared_type)
        if quality.reasons:
            result.outcome = quality.reasons[0]
            result.acceptance_ok = case.get("rejection_reason") == result.outcome
            return result
        files.append(ExtractionFile(quality.data, mime_type))
    run = await extract_with_retries(
        get_document_extractor(),
        files,
        declared_type,
        analysis_id=str(uuid.uuid4()),
        breaker=ClosedBreaker(),
    )
    result.cost, result.duration_ms = run.estimated_cost, run.duration_ms
    if run.result is None:
        result.error = type(run.error).__name__
        result.acceptance_ok = False
        return result
    level1 = validate_level1(run.result, declared_type)
    validation = validate_level2(
        level1,
        run.result,
        declared_type,
        entity_type=case["entity_type"],
        insurer_catalog=catalog,
    )
    result.matched, result.missed = compare_fields(case.get("expected", {}), validation.fields)
    ruled = [item for item in validation.fields.values() if item.value is not None and item.check is not FieldCheck.UNVERIFIED]
    result.checked = len(ruled)
    result.passed = sum(item.check in PASSING_CHECKS for item in ruled)
    result.outcome = _outcome(validation)
    if case.get("acceptable", True):
        result.acceptance_ok = validation.acceptable
    else:
        result.acceptance_ok = not validation.acceptable and result.outcome == case.get("rejection_reason", result.outcome)
    return result


def print_report(results: list[CaseResult]) -> None:
    """Print one line per case and the summary per type, without any extracted value."""
    for result in results:
        status = "ok" if result.acceptance_ok else "UNEXPECTED"
        missed = f" missed={','.join(result.missed)}" if result.missed else ""
        error = f" error={result.error}" if result.error else ""
        print(f"{result.name:<32} {result.declared_type:<24} {result.outcome:<22} {status:<10}{missed}{error}")
    print()
    print(
        f"{'type':<24} {'cases':>5} {'field accuracy':>18} {'rule pass rate':>18} {'acceptance':>12} {'cost USD':>9} {'median s':>9}",
    )
    for doc_type, entry in sorted(summarize(results).items()):
        median = statistics.median(entry["durations"]) / 1000 if entry["durations"] else 0
        print(
            f"{doc_type:<24} {entry['cases']:>5} {_ratio(entry['matched'], entry['expected']):>18} "
            f"{_ratio(entry['passed'], entry['checked']):>18} {_ratio(entry['acceptance_ok'], entry['cases']):>12} "
            f"{entry['cost']:>9.4f} {median:>9.1f}",
        )


async def main(argv: list[str]) -> int:
    """Run the selected cases of the sample set and print the report."""
    parser = argparse.ArgumentParser(description="Measure the document extraction over a local sample set.")
    parser.add_argument("samples_dir", type=Path)
    parser.add_argument("--type", dest="doc_type")
    parser.add_argument("--case")
    args = parser.parse_args(argv)
    truth = json.loads((args.samples_dir / "ground_truth.json").read_text(encoding="utf-8"))
    catalog = [tuple(item) for item in truth.get("insurer_catalog", [])]
    cases = [
        case
        for case in truth["cases"]
        if (not args.doc_type or case["declared_type"] == args.doc_type) and (not args.case or case["name"] == args.case)
    ]
    results = [await run_case(case, args.samples_dir, catalog) for case in cases]
    print_report(results)
    return 0 if all(result.acceptance_ok for result in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
