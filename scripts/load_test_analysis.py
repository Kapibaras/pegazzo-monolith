"""Load and latency test of the synchronous document analysis endpoint (PGZ-167).

Usage:
    LOAD_TEST_PASSWORD=... python -m scripts.load_test_analysis run --base-url https://staging.api.pegazzoauto.com \
        --username <owner> --samples <samples_dir>/load_samples.json --concurrency 1,5,10,20 --label day1 \
        --out results.jsonl [--rounds 1] [--repeat-check]
    python -m scripts.load_test_analysis report --results results.jsonl --logs staging.log --out report.md
    python load_test_analysis.py cleanup --results results.jsonl --created-by <owner>   # inside the API container

`load_samples.json` lives next to the sample files, outside the repository:

    {"samples": [{"name": "policy", "declared_type": "insurance_policy", "entity_type": "car",
                  "files": ["insurance_policy_01.pdf"]}]}

`run` starts each scenario with as many analyses at once as its concurrency (samples taken in turn) and appends one
JSON line per analysis: client times, final status, code and reason. With `--repeat-check`, every analysis that ended
in 200 or 422 is sent again, to show that the stored result comes back without a new provider call. Never run it
against production.

Use a new `--label` for every run: the report groups by label and concurrency, and computes the throughput per round.
`report` joins the results with the API log lines of the same period (`docker logs --since ... <staging container>`):
the `document_analysis` line gives the time per step and the outcome, each `document_extraction_call` line one
provider call (model time, provider status, cost). The `extraction` step includes the wait for a free provider slot
and the retries; the model time is the sum of the calls. Step times are wall-clock times.

`cleanup` deletes the analyses of the results created by `--created-by` that were not consumed, with their temporary
files. Copy the script and the results into `/app` of the API container and run it there (`scripts/` is not in the
image);
the hourly cleanup job removes them after 24 h anyway.
"""

import argparse
import asyncio
import json
import math
import mimetypes
import os
import sys
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from itertools import cycle
from pathlib import Path
from typing import Any

import httpx

ANALYSIS_PATH = "/pegazzo/management/documents/analysis"
LOGIN_PATH = "/pegazzo/internal/auth/login"
REQUEST_TIMEOUT_SECONDS = 300
LOG_MARKERS = ("document_analysis ", "document_extraction_call ")
STEPS = ("preconditions", "download", "quality", "extraction", "validation", "persist")


@dataclass
class Sample:
    name: str
    declared_type: str
    entity_type: str
    files: list[tuple[bytes, str]]


@dataclass
class Record:
    label: str
    concurrency: int
    round: int
    sample: str
    declared_type: str
    started: float
    analysis_id: str | None = None
    upload_ms: int | None = None
    analyze_ms: int | None = None
    status: int | None = None
    code: str | None = None
    reason: str | None = None
    error: str | None = None
    repeat_status: int | None = None
    repeat_ms: int | None = None


def load_samples(manifest: Path) -> list[Sample]:
    """Read the sample manifest and the files it lists, relative to the manifest folder."""
    spec = json.loads(manifest.read_text(encoding="utf-8"))
    samples = []
    for item in spec["samples"]:
        files = []
        for name in item["files"]:
            path = manifest.parent / name
            files.append((path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream"))
        samples.append(Sample(item["name"], item["declared_type"], item["entity_type"], files))
    return samples


class ApiSession:
    """Owner session against the API: cookies plus the CSRF header, logged in again when the token expires."""

    def __init__(self, client: httpx.AsyncClient, username: str, password: str):
        self.client = client
        self.username = username
        self.password = password
        self.headers: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def login(self, stale: dict[str, str] | None = None) -> None:
        """Log in and keep the CSRF header of the new access token, once for all requests that saw *stale*."""
        async with self._lock:
            if stale is not None and self.headers != stale:
                return
            response = await self.client.post(LOGIN_PATH, json={"username": self.username, "password": self.password})
            response.raise_for_status()
            self.headers = {"X-CSRF-ACCESS": self.client.cookies["csrf_access_token"]}

    async def post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        """POST a JSON body, logging in again once on ``401``."""
        sent = self.headers
        response = await self.client.post(path, json=body, headers=sent)
        if response.status_code == httpx.codes.UNAUTHORIZED:
            await self.login(stale=sent)
            response = await self.client.post(path, json=body, headers=self.headers)
        return response


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


async def analyze_one(session: ApiSession, sample: Sample, record: Record, repeat_check: bool) -> Record:
    """Upload the files of *sample*, analyze them and fill *record*; a client error is recorded, not raised."""
    analyze_started = None
    try:
        started = time.monotonic()
        files = [{"content_type": mime, "size": len(data)} for data, mime in sample.files]
        response = await session.post(f"{ANALYSIS_PATH}/upload-url", {"declared_type": sample.declared_type, "files": files})
        response.raise_for_status()
        upload = response.json()
        record.analysis_id = upload["analysis_id"]
        for target, (data, mime) in zip(upload["uploads"], sample.files, strict=True):
            put = await session.client.put(target["url"], content=data, headers={"Content-Type": mime})
            put.raise_for_status()
        record.upload_ms = _elapsed_ms(started)
        body = {"analysis_id": record.analysis_id, "declared_type": sample.declared_type, "entity_type": sample.entity_type}
        analyze_started = time.monotonic()
        response = await session.post(ANALYSIS_PATH, body)
        record.analyze_ms = _elapsed_ms(analyze_started)
        record.status = response.status_code
        payload = response.json()
        record.code = payload.get("code")
        record.reason = payload.get("reason")
        if repeat_check and record.status in {httpx.codes.OK, httpx.codes.UNPROCESSABLE_ENTITY}:
            started = time.monotonic()
            again = await session.post(ANALYSIS_PATH, body)
            record.repeat_ms = _elapsed_ms(started)
            record.repeat_status = again.status_code
    except (httpx.HTTPError, ValueError, KeyError) as ex:
        record.error = type(ex).__name__
        if isinstance(ex, httpx.HTTPStatusError):
            record.error = f"{record.error} {ex.response.status_code}"
        if analyze_started is not None and record.analyze_ms is None:
            record.analyze_ms = _elapsed_ms(analyze_started)
    return record


async def run_scenarios(args: argparse.Namespace, samples: list[Sample], password: str) -> list[Record]:
    """Run every scenario and round, one batch of simultaneous analyses at a time."""
    records: list[Record] = []
    turn = cycle(samples)
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=REQUEST_TIMEOUT_SECONDS, limits=limits) as client:
        session = ApiSession(client, args.username, password)
        await session.login()
        for concurrency in args.concurrency:
            for round_number in range(1, args.rounds + 1):
                batch = []
                for _ in range(concurrency):
                    sample = next(turn)
                    record = Record(args.label, concurrency, round_number, sample.name, sample.declared_type, time.time())
                    batch.append(analyze_one(session, sample, record, args.repeat_check))
                done = await asyncio.gather(*batch)
                records.extend(done)
                statuses = sorted(str(record.status or record.error) for record in done)
                print(f"concurrency {concurrency} round {round_number}: {', '.join(statuses)}")
    return records


def percentile(values: list[float], share: float) -> float | None:
    """Nearest-rank percentile (*share* in 0-100) of *values*, ``None`` when empty."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(share / 100 * len(ordered)))
    return ordered[rank - 1]


def wilson_interval(failures: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95 % Wilson score interval of a failure rate."""
    if total == 0:
        return 0.0, 1.0
    rate = failures / total
    denominator = 1 + z * z / total
    center = (rate + z * z / (2 * total)) / denominator
    half = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, center - half), min(1.0, center + half)


def parse_log(lines: list[str]) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """Return the `document_analysis` and `document_extraction_call` entries per analysis id, in log order."""
    analyses: dict[str, list[dict]] = defaultdict(list)
    calls: dict[str, list[dict]] = defaultdict(list)
    for position, line in enumerate(lines):
        for marker, target in zip(LOG_MARKERS, (analyses, calls), strict=True):
            index = line.find(marker + "{")
            if index == -1:
                continue
            try:
                entry = json.loads(line[index + len(marker) :])
            except json.JSONDecodeError:
                continue
            entry["_position"] = position
            target[entry.get("analysis_id")].append(entry)
    return analyses, calls


def classify(record: dict, first: dict | None) -> str:
    """Return the final result of one analysis: ok, rejected, circuit_open, unavailable or error."""
    if record.get("status") == httpx.codes.OK:
        return "ok"
    if record.get("status") == httpx.codes.UNPROCESSABLE_ENTITY:
        return "rejected"
    if record.get("status") == httpx.codes.SERVICE_UNAVAILABLE:
        return "circuit_open" if first and first.get("error_class") == "circuit_open" else "unavailable"
    return "error"


def repeat_proven(first: dict | None, entries: list[dict], calls: list[dict]) -> bool:
    """Return whether the repeated call was answered from storage with no provider call after the first answer."""
    if first is None:
        return False
    stored = [entry for entry in entries if entry["_position"] > first["_position"] and entry.get("outcome") == "stored"]
    late_calls = [call for call in calls if call["_position"] > first["_position"]]
    return bool(stored) and not late_calls


def summarize(records: list[dict], analyses: dict[str, list[dict]], calls: dict[str, list[dict]]) -> list[dict]:
    """Aggregate the records per label and concurrency, joined with their log lines."""
    groups: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for record in records:
        groups[(record["label"], record["concurrency"])].append(record)
    summaries = []
    for (label, concurrency), items in sorted(groups.items()):
        results: dict[str, int] = defaultdict(int)
        steps: dict[str, list[int]] = defaultdict(list)
        model_ms, provider_codes, costs = [], defaultdict(int), []
        retried = repeat_checked = repeat_ok = 0
        for record in items:
            entries = analyses.get(record.get("analysis_id"), [])
            first = next((entry for entry in entries if entry.get("outcome") != "stored"), None)
            own_calls = [
                call
                for call in calls.get(record.get("analysis_id"), [])
                if first is None or call["_position"] < first["_position"]
            ]
            results[classify(record, first)] += 1
            for name, value in (first or {}).get("steps_ms", {}).items():
                steps[name].append(value)
            if own_calls:
                model_ms.append(sum(call.get("duration_ms", 0) for call in own_calls))
                costs.append(sum(call.get("estimated_cost", 0.0) for call in own_calls))
                retried += len(own_calls) > 1
            for call in own_calls:
                if call.get("outcome") != "ok":
                    provider_codes[str(call.get("status_code") or call.get("error_class"))] += 1
            if record.get("repeat_status") is not None:
                repeat_checked += 1
                repeat_ok += repeat_proven(first, entries, calls.get(record.get("analysis_id"), []))
        total = len(items)
        failures = sum(results.get(key, 0) for key in ("unavailable", "circuit_open", "error"))
        rounds: dict[int, list[dict]] = defaultdict(list)
        for record in items:
            rounds[record["round"]].append(record)
        wall = sum(_round_seconds(batch) for batch in rounds.values())
        analyze = [record["analyze_ms"] for record in items if record.get("analyze_ms") is not None]
        summaries.append(
            {
                "label": label,
                "concurrency": concurrency,
                "total": total,
                "results": dict(results),
                "error_rate": failures / total,
                "error_interval": wilson_interval(failures, total),
                "analyze_p50": percentile(analyze, 50),
                "analyze_p95": percentile(analyze, 95),
                "steps_p50": {name: percentile(steps[name], 50) for name in STEPS if steps[name]},
                "steps_p95": {name: percentile(steps[name], 95) for name in STEPS if steps[name]},
                "model_p50": percentile(model_ms, 50),
                "model_p95": percentile(model_ms, 95),
                "retried": retried,
                "provider_errors": dict(provider_codes),
                "cost_per_document": sum(costs) / len(costs) if costs else None,
                "throughput_per_minute": total / wall * 60 if wall > 0 else None,
                "repeat_checked": repeat_checked,
                "repeat_proven": repeat_ok,
            },
        )
    return summaries


def _round_seconds(batch: list[dict]) -> float:
    ends = [record["started"] + ((record.get("upload_ms") or 0) + (record.get("analyze_ms") or 0)) / 1000 for record in batch]
    return max(ends) - min(record["started"] for record in batch)


def _fmt(value: float | None, digits: int = 0) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def render(summaries: list[dict]) -> str:
    """Render the summaries as a markdown report."""
    lines = [
        "# Document analysis load test",
        "",
        (
            "| Label | Concurrency | N | ok / 422 / 503 / breaker / client error | Error rate (95 % CI) | Analyze p50 / p95 ms "
            "| Model p50 / p95 ms | Retried | Provider errors | Cost per analyzed doc (USD) | Analyses/min | Repeat stored |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for item in summaries:
        results = item["results"]
        counts = " / ".join(str(results.get(key, 0)) for key in ("ok", "rejected", "unavailable", "circuit_open", "error"))
        low, high = item["error_interval"]
        lines.append(
            f"| {item['label']} | {item['concurrency']} | {item['total']} | {counts} "
            f"| {item['error_rate']:.1%} ({low:.1%}-{high:.1%}) | {_fmt(item['analyze_p50'])} / {_fmt(item['analyze_p95'])} "
            f"| {_fmt(item['model_p50'])} / {_fmt(item['model_p95'])} | {item['retried']} "
            f"| {json.dumps(item['provider_errors']) if item['provider_errors'] else '-'} "
            f"| {_fmt(item['cost_per_document'], 4)} | {_fmt(item['throughput_per_minute'], 1)} "
            f"| {item['repeat_proven']}/{item['repeat_checked']} |",
        )
    lines += ["", "## Steps (p50 / p95 ms)", "", "| Label | Concurrency | " + " | ".join(STEPS) + " |"]
    lines.append("|---|---|" + "---|" * len(STEPS))
    for item in summaries:
        cells = [f"{_fmt(item['steps_p50'].get(name))} / {_fmt(item['steps_p95'].get(name))}" for name in STEPS]
        lines.append(f"| {item['label']} | {item['concurrency']} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def read_jsonl(paths: list[Path]) -> list[dict]:
    """Read the records of one or more results files."""
    return [json.loads(line) for path in paths for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def cleanup(records: list[dict], created_by: str) -> tuple[int, int]:
    """Delete the not consumed analyses of *records* created by *created_by* and their temporary files."""
    from uuid import UUID

    from app.database.session import SessionLocal
    from app.enum.document import AnalysisStatus
    from app.repositories.document_analysis import DocumentAnalysisRepository
    from app.storage import r2

    ids = [UUID(record["analysis_id"]) for record in records if record.get("analysis_id")]
    db = SessionLocal()
    try:
        repository = DocumentAnalysisRepository(db)
        analyses = [
            analysis
            for analysis in repository.get_many(ids)
            if analysis.created_by == created_by and analysis.status != AnalysisStatus.CONSUMED.value
        ]
        keys = [file["key"] for analysis in analyses for file in analysis.files or []]
        deleted = repository.delete_many([analysis.id for analysis in analyses])
    finally:
        db.close()
    return deleted, r2.delete_documents_best_effort(keys)


def main(argv: list[str] | None = None) -> int:
    """Parse the command line and run the chosen command."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--base-url", required=True)
    run.add_argument("--username", required=True)
    run.add_argument("--samples", type=Path, required=True)
    run.add_argument("--concurrency", type=lambda text: [int(part) for part in text.split(",")], default=[1])
    run.add_argument("--rounds", type=int, default=1)
    run.add_argument("--label", default="run")
    run.add_argument("--repeat-check", action="store_true")
    run.add_argument("--out", type=Path, required=True)
    report = commands.add_parser("report")
    report.add_argument("--results", type=Path, nargs="+", required=True)
    report.add_argument("--logs", type=Path, nargs="+", required=True)
    report.add_argument("--out", type=Path, required=True)
    clean = commands.add_parser("cleanup")
    clean.add_argument("--results", type=Path, nargs="+", required=True)
    clean.add_argument("--created-by", required=True)
    args = parser.parse_args(argv)

    if args.command == "run":
        password = os.environ.get("LOAD_TEST_PASSWORD")
        if not password:
            print("Set LOAD_TEST_PASSWORD", file=sys.stderr)
            return 2
        records = asyncio.run(run_scenarios(args, load_samples(args.samples), password))
        with args.out.open("a", encoding="utf-8") as out:
            out.writelines(json.dumps(asdict(record)) + "\n" for record in records)
        print(f"{len(records)} analyses written to {args.out}")
    elif args.command == "report":
        lines = [line for path in args.logs for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
        analyses, calls = parse_log(lines)
        args.out.write_text(render(summarize(read_jsonl(args.results), analyses, calls)), encoding="utf-8")
        print(f"Report written to {args.out}")
    else:
        deleted, files = cleanup(read_jsonl(args.results), args.created_by)
        print(f"{deleted} analyses and {files} temporary files deleted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
