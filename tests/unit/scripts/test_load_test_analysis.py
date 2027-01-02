import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from scripts.load_test_analysis import (
    ApiSession,
    Record,
    Sample,
    analyze_one,
    cleanup,
    load_samples,
    main,
    parse_log,
    percentile,
    render,
    repeat_proven,
    run_scenarios,
    summarize,
    wilson_interval,
)

ID_OK = "00000000-0000-0000-0000-000000000001"
ID_RETRY = "00000000-0000-0000-0000-000000000002"
ID_BREAKER = "00000000-0000-0000-0000-000000000003"
ID_UNAVAILABLE = "00000000-0000-0000-0000-000000000004"


def _analysis_line(analysis_id, outcome="analyzed", status=200, **extra):
    entry = {
        "analysis_id": analysis_id,
        "steps_ms": {"quality": 40, "extraction": 5000},
        "outcome": outcome,
        "status_code": status,
        **extra,
    }
    return f"2027-01-02 10:00:00 - app - INFO - document_analysis {json.dumps(entry)}"


def _call_line(analysis_id, outcome="ok", duration=4000, cost=0.005, status_code=None):
    entry = {
        "analysis_id": analysis_id,
        "outcome": outcome,
        "duration_ms": duration,
        "estimated_cost": cost,
        "status_code": status_code,
    }
    return f"2027-01-02 10:00:00 - app - INFO - document_extraction_call {json.dumps(entry)}"


def _record(analysis_id, status, **extra):
    return {
        "label": "day1",
        "concurrency": 5,
        "round": 1,
        "sample": "policy",
        "declared_type": "insurance_policy",
        "started": 1000.0,
        "analysis_id": analysis_id,
        "upload_ms": 500,
        "analyze_ms": 6000,
        "status": status,
        **extra,
    }


class TestMath:
    """Percentiles and the Wilson interval."""

    def test_percentile_nearest_rank(self):
        values = list(range(1, 101))

        assert percentile(values, 50) == 50
        assert percentile(values, 95) == 95
        assert percentile([7], 95) == 7
        assert percentile([], 50) is None

    def test_wilson_interval_known_values(self):
        low, high = wilson_interval(0, 100)

        assert low == 0.0
        assert high == pytest.approx(0.037, abs=0.001)
        assert wilson_interval(5, 100) == pytest.approx((0.0215, 0.1118), abs=0.001)
        assert wilson_interval(0, 0) == (0.0, 1.0)


class TestReport:
    """The log join: steps, model time, retries, breaker, cost and the repeated call."""

    def test_parse_log_keeps_order_and_skips_other_lines(self):
        lines = ["random line", _call_line(ID_OK), _analysis_line(ID_OK), "document_analysis {broken"]

        analyses, calls = parse_log(lines)

        assert analyses[ID_OK][0]["_position"] == 2
        assert calls[ID_OK][0]["_position"] == 1
        assert len(analyses) == 1

    def test_summary_joins_records_and_log(self):
        lines = [
            _call_line(ID_OK, duration=4000, cost=0.005),
            _analysis_line(ID_OK),
            _call_line(ID_RETRY, outcome="provider_unavailable", duration=1000, cost=0.0, status_code=429),
            _call_line(ID_RETRY, duration=3000, cost=0.006),
            _analysis_line(ID_RETRY),
            _analysis_line(ID_BREAKER, outcome="failed", status=503, error_class="circuit_open"),
            _analysis_line(ID_UNAVAILABLE, outcome="failed", status=503, error_class="transient"),
            _analysis_line(ID_OK, outcome="stored"),
        ]
        records = [
            _record(ID_OK, 200, repeat_status=200),
            _record(ID_RETRY, 200),
            _record(ID_BREAKER, 503),
            _record(ID_UNAVAILABLE, 503),
            _record(None, None, error="ConnectError"),
        ]

        [summary] = summarize(records, *parse_log(lines))

        assert summary["results"] == {"ok": 2, "circuit_open": 1, "unavailable": 1, "error": 1}
        assert summary["error_rate"] == 0.6
        assert summary["retried"] == 1
        assert summary["provider_errors"] == {"429": 1}
        assert summary["model_p50"] == 4000
        assert summary["cost_per_document"] == pytest.approx(0.0055)
        assert summary["steps_p50"]["extraction"] == 5000
        assert (summary["repeat_checked"], summary["repeat_proven"]) == (1, 1)
        assert "| day1 | 5 | 5 | 2 / 0 / 1 / 1 / 1 |" in render([summary])

    def test_repeat_is_not_proven_when_the_provider_was_called_again(self):
        lines = [_call_line(ID_OK), _analysis_line(ID_OK), _call_line(ID_OK), _analysis_line(ID_OK, outcome="stored")]
        analyses, calls = parse_log(lines)

        assert repeat_proven(analyses[ID_OK][0], analyses[ID_OK], calls[ID_OK]) is False
        assert repeat_proven(None, [], []) is False


class TestRun:
    """The client flow against a fake API."""

    def _transport(self, analyze_status=200, fail_login_once=False):
        state = {"analyze": 0, "logins": 0, "expired": fail_login_once}

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith("/login"):
                state["logins"] += 1
                return httpx.Response(200, json={}, headers={"set-cookie": "csrf_access_token=csrf; Path=/"})
            if path.endswith("/upload-url"):
                if state["expired"]:
                    state["expired"] = False
                    return httpx.Response(401, json={})
                assert request.headers["X-CSRF-ACCESS"] == "csrf"
                return httpx.Response(200, json={"analysis_id": ID_OK, "uploads": [{"url": "https://r2.test/put"}]})
            if path == "/put":
                return httpx.Response(200)
            state["analyze"] += 1
            return httpx.Response(analyze_status, json={"code": "analysis_rejected", "reason": "blurry"})

        return httpx.MockTransport(handler), state

    def _analyze(self, transport, repeat_check=True):
        async def go():
            async with httpx.AsyncClient(base_url="https://api.test", transport=transport) as client:
                session = ApiSession(client, "owner", "secret")
                await session.login()
                record = Record("day1", 1, 1, "policy", "insurance_policy", 0.0)
                return await analyze_one(
                    session,
                    Sample("policy", "insurance_policy", "car", [(b"%PDF", "application/pdf")]),
                    record,
                    repeat_check,
                )

        return asyncio.run(go())

    def test_rejected_analysis_is_recorded_and_repeated(self):
        transport, state = self._transport(analyze_status=422)

        record = self._analyze(transport)

        assert (record.analysis_id, record.status, record.reason) == (ID_OK, 422, "blurry")
        assert record.repeat_status == 422
        assert state["analyze"] == 2

    def test_failed_analysis_is_not_repeated(self):
        transport, state = self._transport(analyze_status=503)

        record = self._analyze(transport)

        assert record.status == 503
        assert record.repeat_status is None
        assert state["analyze"] == 1

    def test_expired_token_logs_in_again(self):
        transport, state = self._transport(fail_login_once=True)

        record = self._analyze(transport, repeat_check=False)

        assert record.status == 200
        assert state["logins"] == 2

    def test_non_json_gateway_error_keeps_its_status(self):
        def handler(request):
            if request.url.path.endswith("/login"):
                return httpx.Response(200, headers={"set-cookie": "csrf_access_token=csrf; Path=/"})
            if request.url.path.endswith("/upload-url"):
                return httpx.Response(200, json={"analysis_id": ID_OK, "uploads": [{"url": "https://r2.test/put"}]})
            if request.url.path == "/put":
                return httpx.Response(200)
            return httpx.Response(502, text="Bad Gateway")

        record = self._analyze(httpx.MockTransport(handler))

        assert record.status == 502
        assert record.error == "JSONDecodeError"
        assert record.analyze_ms is not None

    def test_timeout_keeps_the_waiting_time(self):
        def handler(request):
            if request.url.path.endswith("/login"):
                return httpx.Response(200, headers={"set-cookie": "csrf_access_token=csrf; Path=/"})
            if request.url.path.endswith("/upload-url"):
                return httpx.Response(200, json={"analysis_id": ID_OK, "uploads": [{"url": "https://r2.test/put"}]})
            if request.url.path == "/put":
                return httpx.Response(200)
            raise httpx.ReadTimeout("slow")

        record = self._analyze(httpx.MockTransport(handler))

        assert record.error == "ReadTimeout"
        assert record.status is None
        assert record.analyze_ms is not None

    def test_upload_error_keeps_its_status_in_the_error(self):
        def handler(request):
            if request.url.path.endswith("/login"):
                return httpx.Response(200, headers={"set-cookie": "csrf_access_token=csrf; Path=/"})
            return httpx.Response(400, json={"code": "file_too_large"})

        record = self._analyze(httpx.MockTransport(handler))

        assert record.error == "HTTPStatusError 400"
        assert (record.status, record.analyze_ms) == (None, None)

    def test_concurrent_401s_log_in_once(self):
        state = {"logins": 0}

        def handler(request):
            if request.url.path.endswith("/login"):
                state["logins"] += 1
                token = f"csrf{state['logins']}"
                return httpx.Response(200, headers={"set-cookie": f"csrf_access_token={token}; Path=/"})
            if request.headers.get("X-CSRF-ACCESS") != f"csrf{state['logins']}" or state["logins"] == 1:
                return httpx.Response(401, json={})
            return httpx.Response(200, json={})

        async def go():
            async with httpx.AsyncClient(base_url="https://api.test", transport=httpx.MockTransport(handler)) as client:
                session = ApiSession(client, "owner", "secret")
                await session.login()
                return await asyncio.gather(*[session.post("/x", {}) for _ in range(10)])

        responses = asyncio.run(go())

        assert [response.status_code for response in responses] == [200] * 10
        assert state["logins"] == 2

    def test_client_error_is_recorded(self):
        def handler(request):
            if request.url.path.endswith("/login"):
                return httpx.Response(200, headers={"set-cookie": "csrf_access_token=csrf; Path=/"})
            raise httpx.ConnectError("down")

        record = self._analyze(httpx.MockTransport(handler))

        assert record.error == "ConnectError"
        assert record.status is None

    def test_scenarios_run_each_batch_at_once(self, capsys):
        transport, state = self._transport()
        args = SimpleNamespace(
            base_url="https://api.test",
            username="owner",
            concurrency=[1, 3],
            rounds=2,
            label="day1",
            repeat_check=False,
        )
        samples = [Sample("a", "invoice", "car", [(b"x", "image/jpeg")]), Sample("b", "ine", "driver", [(b"y", "image/jpeg")])]
        real_client = httpx.AsyncClient

        with patch("scripts.load_test_analysis.httpx.AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs)):
            records = asyncio.run(run_scenarios(args, samples, "secret"))

        assert [record.concurrency for record in records] == [1, 1, 3, 3, 3, 3, 3, 3]
        assert [record.sample for record in records[:3]] == ["a", "b", "a"]
        assert state["analyze"] == 8
        assert "concurrency 3 round 2: 200, 200, 200" in capsys.readouterr().out


class TestCommands:
    """Samples manifest, the command line and cleanup."""

    def test_load_samples_reads_files_next_to_the_manifest(self, tmp_path):
        (tmp_path / "policy.pdf").write_bytes(b"%PDF")
        manifest = tmp_path / "load_samples.json"
        manifest.write_text(
            json.dumps(
                {
                    "samples": [
                        {"name": "p", "declared_type": "insurance_policy", "entity_type": "car", "files": ["policy.pdf"]},
                    ],
                },
            ),
        )

        [sample] = load_samples(manifest)

        assert sample.files == [(b"%PDF", "application/pdf")]

    def test_run_requires_the_password(self, tmp_path, monkeypatch, capsys):
        monkeypatch.delenv("LOAD_TEST_PASSWORD", raising=False)

        code = main(
            [
                "run",
                "--base-url",
                "https://api.test",
                "--username",
                "owner",
                "--samples",
                str(tmp_path / "m.json"),
                "--out",
                str(tmp_path / "r.jsonl"),
            ],
        )

        assert code == 2
        assert "LOAD_TEST_PASSWORD" in capsys.readouterr().err

    def test_run_appends_the_records(self, tmp_path, monkeypatch):
        monkeypatch.setenv("LOAD_TEST_PASSWORD", "secret")
        out = tmp_path / "r.jsonl"
        out.write_text(json.dumps(_record(ID_OK, 200)) + "\n")
        record = Record("day1", 1, 1, "policy", "insurance_policy", 0.0, analysis_id=ID_RETRY, status=200)

        async def fake_run(*_args):
            return [record]

        with (
            patch("scripts.load_test_analysis.load_samples", return_value=[]),
            patch("scripts.load_test_analysis.run_scenarios", fake_run),
        ):
            main(
                [
                    "run",
                    "--base-url",
                    "https://api.test",
                    "--username",
                    "owner",
                    "--samples",
                    "m.json",
                    "--out",
                    str(out),
                    "--concurrency",
                    "1,5",
                ],
            )

        assert [json.loads(line)["analysis_id"] for line in out.read_text().splitlines()] == [ID_OK, ID_RETRY]

    def test_report_command_writes_markdown(self, tmp_path):
        results = tmp_path / "r.jsonl"
        results.write_text(json.dumps(_record(ID_OK, 200)) + "\n")
        logs = tmp_path / "staging.log"
        logs.write_text("\n".join([_call_line(ID_OK), _analysis_line(ID_OK)]))
        out = tmp_path / "report.md"

        main(["report", "--results", str(results), "--logs", str(logs), "--out", str(out)])

        assert "| day1 | 5 | 1 | 1 / 0 / 0 / 0 / 0 |" in out.read_text()

    def test_cleanup_deletes_only_own_not_consumed_analyses(self):
        own = SimpleNamespace(id="a", created_by="loadtest", status="analyzed", files=[{"key": "tmp/analysis/a/0.pdf"}])
        other = SimpleNamespace(id="b", created_by="someone", status="analyzed", files=[{"key": "tmp/analysis/b/0.pdf"}])
        consumed = SimpleNamespace(id="c", created_by="loadtest", status="consumed", files=[{"key": "x"}])
        repository = MagicMock()
        repository.get_many.return_value = [own, other, consumed]
        repository.delete_many.return_value = 1
        records = [_record(ID_OK, 200), _record(None, None)]

        with (
            patch("app.repositories.document_analysis.DocumentAnalysisRepository", return_value=repository),
            patch("app.database.session.SessionLocal"),
            patch("app.storage.r2.delete_documents_best_effort", return_value=1) as delete_files,
        ):
            assert cleanup(records, "loadtest") == (1, 1)

        repository.delete_many.assert_called_once_with(["a"])
        delete_files.assert_called_once_with(["tmp/analysis/a/0.pdf"])
