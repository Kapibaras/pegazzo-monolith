import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest

from app.documents.extraction.base import ExtractionFile, ExtractionResult
from app.documents.extraction.errors import (
    CallOutcome,
    ExtractionError,
    ProviderErrorClass,
    ProviderUnavailableError,
)
from app.documents.extraction.pages import prepare_files
from app.documents.extraction.retry import extract_with_retries, provider_semaphore
from app.enum.document import ExpirySource

RESULT = ExtractionResult(
    detected_type="ine",
    issuing_state=None,
    expiry_source=ExpirySource.PRINTED,
    fields={},
    unreadable_fields=[],
    model_version="gemini-test",
    input_tokens=2000,
    output_tokens=500,
    estimated_cost=0.0034,
    duration_ms=9000,
    pages_sent=1,
)
FILES = [ExtractionFile(b"img", "image/jpeg")]


class Clock:
    """Fake monotonic clock; sleeping advances it."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class ScriptedExtractor:
    """Extractor that spends the scripted seconds and returns or raises the scripted outcome."""

    def __init__(self, clock, steps):
        self.clock = clock
        self.steps = list(steps)
        self.options = []

    async def extract(self, _files, _declared_type, options=None):
        self.options.append(options)
        seconds, outcome = self.steps.pop(0)
        self.clock.now += seconds
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _unavailable(code=503, retry_after=None, tokens=0):
    error = ProviderUnavailableError(f"Provider unavailable ({code})", status_code=code, retry_after=retry_after)
    error.input_tokens = tokens
    return error


def _run(clock, steps, *, budget=55, timeout=30, semaphore=None, breaker=None):
    extractor = ScriptedExtractor(clock, steps)

    async def go():
        return await extract_with_retries(
            extractor,
            FILES,
            "ine",
            analysis_id="a1",
            budget_seconds=budget,
            timeout_seconds=timeout,
            semaphore=semaphore or asyncio.Semaphore(4),
            breaker=breaker,
            clock=clock,
            sleep=clock.sleep,
        )

    return asyncio.run(go()), extractor


class TestPreparation:
    """Files are prepared once for every attempt, inside the budget."""

    def test_files_are_prepared_once_for_every_attempt(self):
        with patch("app.documents.extraction.retry.prepare_files", side_effect=prepare_files) as prepare:
            run, extractor = _run(Clock(), [(1, _unavailable()), (1, _unavailable()), (10, RESULT)])

        assert run.result is RESULT
        prepare.assert_called_once()
        assert len({id(o.prepared) for o in extractor.options}) == 1
        assert extractor.options[0].prepared[0].data == FILES[0].data

    def test_unreadable_files_are_rejected_without_calling_the_provider(self):
        unreadable = ExtractionError("The PDF cannot be read")

        with patch("app.documents.extraction.retry.prepare_files", side_effect=unreadable):
            run, extractor = _run(Clock(), [])

        assert run.error is unreadable
        assert run.attempts == 0
        assert extractor.options == []


class TestBreaker:
    """Failures that affect every analysis pause provider calls for everyone."""

    @pytest.mark.parametrize("error_class", [ProviderErrorClass.QUOTA_OR_BILLING, ProviderErrorClass.CONFIGURATION])
    def test_service_failure_opens_the_breaker(self, breaker, error_class):
        failure = ExtractionError("down", status_code=429, error_class=error_class)

        run, _ = _run(Clock(), [(1, failure)], breaker=breaker)

        assert run.error is failure
        assert breaker.reasons == [f"{error_class}: 429"]

    def test_document_failures_do_not_open_it(self, breaker):
        blocked = ExtractionError("blocked", error_class=ProviderErrorClass.CONTENT_BLOCKED)

        _run(Clock(), [(1, _unavailable()), (1, blocked)], breaker=breaker)

        assert breaker.opened is False

    def test_open_breaker_skips_the_provider(self, breaker):
        breaker.opened = True

        run, extractor = _run(Clock(), [], breaker=breaker)

        assert run.error.error_class is ProviderErrorClass.CIRCUIT_OPEN
        assert run.attempts == 0
        assert run.calls == []
        assert extractor.options == []


class TestProviderCalls:
    """Every provider call is recorded with how it ended and what it cost."""

    def test_each_attempt_is_recorded(self):
        timeout = ProviderUnavailableError("Provider timeout", call_outcome=CallOutcome.TIMEOUT)

        run, _ = _run(Clock(), [(30, timeout), (2, _unavailable(tokens=100)), (10, RESULT)], budget=60)

        first, second, third = run.calls
        assert [c["attempt"] for c in run.calls] == [1, 2, 3]
        assert first["outcome"] == "timeout"
        assert (first["input_tokens"], first["output_tokens"], first["estimated_cost"]) == (None, None, None)
        assert first["duration_ms"] == 30_000
        assert second["outcome"] == "transient"
        assert second["http_status"] == 503
        assert second["input_tokens"] == 100
        assert third["outcome"] == "ok"
        assert (third["input_tokens"], third["output_tokens"]) == (2000, 500)
        assert third["model_version"] == "gemini-test"

    def test_a_final_error_is_recorded_with_its_class(self):
        blocked = ExtractionError("blocked", error_class=ProviderErrorClass.CONTENT_BLOCKED, provider_reason="SPII")

        run, _ = _run(Clock(), [(5, blocked)])

        [call] = run.calls
        assert call["outcome"] == "content_blocked"
        assert call["provider_reason"] == "SPII"
        assert call["input_tokens"] == 0

    def test_no_call_no_record(self):
        semaphore = asyncio.Semaphore(0)

        run, _ = _run(Clock(), [], budget=10.01, semaphore=semaphore)

        assert run.calls == []


class TestSuccess:
    """Results and totals."""

    def test_first_attempt(self):
        run, extractor = _run(Clock(), [(10, RESULT)])

        assert run.result is RESULT
        assert run.error is None
        assert run.attempts == 1
        assert (run.input_tokens, run.output_tokens, run.estimated_cost) == (2000, 500, 0.0034)
        assert run.duration_ms == 10_000
        assert extractor.options[0].timeout_seconds == 30
        assert extractor.options[0].analysis_id == "a1"

    def test_fast_failure_then_success(self):
        clock = Clock()

        run, extractor = _run(clock, [(1, _unavailable()), (10, RESULT)])

        assert run.result is RESULT
        assert run.attempts == 2
        assert clock.sleeps == [1.0]
        assert [o.attempt for o in extractor.options] == [1, 2]

    def test_slow_504_then_success_recovered(self):
        clock = Clock()

        run, extractor = _run(clock, [(29.7, _unavailable(504)), (10, RESULT)])

        assert run.result is RESULT
        assert extractor.options[1].timeout_seconds == pytest.approx(55 - 30.7)
        assert run.duration_ms == 40_700


class TestBudget:
    """The budget caps the total wait, whatever happens."""

    def test_two_slow_failures_stop_before_a_third_attempt(self):
        clock = Clock()

        run, extractor = _run(clock, [(29.7, _unavailable(504)), (24.0, _unavailable(504))])

        assert run.result is None
        assert isinstance(run.error, ProviderUnavailableError)
        assert run.attempts == 2
        assert len(extractor.options) == 2
        assert clock.now <= 55

    def test_three_fast_failures_use_every_attempt(self):
        clock = Clock()

        run, _ = _run(clock, [(1, _unavailable()), (1, _unavailable()), (1, _unavailable())])

        assert run.attempts == 3
        assert clock.sleeps == [1.0, 2.0]
        assert run.error.status_code == 503

    def test_no_attempt_starts_below_the_minimum(self):
        clock = Clock()

        run, extractor = _run(clock, [(46, _unavailable(504))], budget=55)

        assert run.attempts == 1
        assert len(extractor.options) == 1

    def test_attempt_timeout_shrinks_with_the_remaining_budget(self):
        clock = Clock()

        _, extractor = _run(clock, [(20, _unavailable(504)), (5, RESULT)], budget=40)

        assert extractor.options[1].timeout_seconds == pytest.approx(19)

    def test_budget_below_the_minimum_never_calls(self):
        run, extractor = _run(Clock(), [], budget=5, timeout=5)

        assert run.attempts == 0
        assert extractor.options == []
        assert isinstance(run.error, ProviderUnavailableError)


class TestRetryAfter:
    """The provider's retry delay is honored when it fits."""

    def test_retry_after_honored(self):
        clock = Clock()

        run, _ = _run(clock, [(1, _unavailable(429, retry_after=8)), (5, RESULT)])

        assert clock.sleeps == [8]
        assert run.result is RESULT

    def test_retry_after_that_does_not_fit_stops(self):
        clock = Clock()

        run, extractor = _run(clock, [(1, _unavailable(429, retry_after=50))])

        assert clock.sleeps == []
        assert run.attempts == 1
        assert len(extractor.options) == 1


class TestNotRetried:
    """Non-transient errors end the run at once."""

    @pytest.mark.parametrize(
        "error_class",
        [ProviderErrorClass.INPUT, ProviderErrorClass.CONFIGURATION, ProviderErrorClass.QUOTA_OR_BILLING],
    )
    def test_extraction_error(self, error_class):
        error = ExtractionError("no", error_class=error_class)

        run, extractor = _run(Clock(), [(1, error)])

        assert run.error is error
        assert run.attempts == 1
        assert len(extractor.options) == 1


class TestCosts:
    """Tokens and cost add up over every attempt that reported usage."""

    def test_sum_over_attempts(self):
        failed = _unavailable(tokens=1000)
        failed.output_tokens = 100
        second = replace(RESULT, input_tokens=2000, output_tokens=500, estimated_cost=0.0034)

        run, _ = _run(Clock(), [(1, failed), (5, second)])

        assert run.input_tokens == 3000
        assert run.output_tokens == 600
        assert run.estimated_cost > 0.0034

    def test_usage_of_a_final_extraction_error(self):
        error = ExtractionError("truncated", error_class=ProviderErrorClass.OUTPUT_LIMIT)
        error.input_tokens, error.output_tokens = 1000, 8192

        run, _ = _run(Clock(), [(5, error)])

        assert (run.input_tokens, run.output_tokens) == (1000, 8192)
        assert run.estimated_cost > 0


class TestConcurrency:
    """The provider slot wait counts toward the budget."""

    def test_saturated_process_gives_up_within_the_budget(self):
        async def go():
            semaphore = asyncio.Semaphore(1)
            await semaphore.acquire()
            extractor = ScriptedExtractor(Clock(), [])
            return await extract_with_retries(
                extractor,
                FILES,
                "ine",
                analysis_id="a1",
                budget_seconds=10.05,
                timeout_seconds=10,
                semaphore=semaphore,
            ), extractor

        run, extractor = asyncio.run(go())

        assert run.attempts == 0
        assert "Too many analyses" in str(run.error)
        assert extractor.options == []

    def test_one_semaphore_per_event_loop(self):
        async def get():
            return provider_semaphore(), provider_semaphore()

        first, same = asyncio.run(get())
        other, _ = asyncio.run(get())

        assert first is same
        assert first is not other
