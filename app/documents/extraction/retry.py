import asyncio
import time
import weakref
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.config import AI
from app.config.constants import ExtractionConfig
from app.documents.extraction.base import DocumentExtractor, ExtractionFile, ExtractionOptions, ExtractionResult
from app.documents.extraction.errors import ExtractionError, ProviderUnavailableError
from app.documents.extraction.gemini import estimate_cost
from app.documents.extraction.pages import prepare_files

_semaphores: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


@dataclass(frozen=True)
class ExtractionRun:
    """Outcome of one analysis run: the result or the last error, with totals over every attempt."""

    result: ExtractionResult | None
    error: Exception | None
    attempts: int
    input_tokens: int
    output_tokens: int
    estimated_cost: float
    duration_ms: int


def provider_semaphore() -> asyncio.Semaphore:
    """Return the semaphore that limits concurrent provider calls on the running event loop."""
    loop = asyncio.get_running_loop()
    semaphore = _semaphores.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(AI.MAX_CONCURRENT_CALLS)
        _semaphores[loop] = semaphore
    return semaphore


async def extract_with_retries(
    extractor: DocumentExtractor,
    files: list[ExtractionFile],
    declared_type: str,
    *,
    analysis_id: str,
    budget_seconds: float | None = None,
    timeout_seconds: float | None = None,
    semaphore: asyncio.Semaphore | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> ExtractionRun:
    """Extract one analysis, retrying transient provider errors within the budget; never raises provider errors.

    Each attempt waits at most ``min(timeout, remaining budget)``; no attempt starts with less than the provider
    minimum deadline left. Waiting for a free provider slot counts toward the budget.
    """
    budget = budget_seconds or AI.RETRY_BUDGET_SECONDS
    timeout = timeout_seconds or AI.GEMINI_TIMEOUT_SECONDS
    semaphore = semaphore or provider_semaphore()
    minimum = ExtractionConfig.MIN_ATTEMPT_SECONDS
    started = clock()
    attempts = 0
    input_tokens = output_tokens = 0
    cost = 0.0
    error: Exception | None = None

    def remaining() -> float:
        return budget - (clock() - started)

    def finish(result: ExtractionResult | None, last_error: Exception | None) -> ExtractionRun:
        return ExtractionRun(
            result=result,
            error=last_error,
            attempts=attempts,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost=round(cost, 6),
            duration_ms=int((clock() - started) * 1000),
        )

    try:
        prepared = tuple(await asyncio.to_thread(prepare_files, files, declared_type))
    except ExtractionError as ex:
        return finish(None, ex)

    while attempts < ExtractionConfig.MAX_ATTEMPTS and remaining() >= minimum:
        try:
            await asyncio.wait_for(semaphore.acquire(), timeout=remaining() - minimum)
        except TimeoutError:
            error = error or ProviderUnavailableError("Too many analyses in progress")
            break
        attempts += 1
        options = ExtractionOptions(
            analysis_id=analysis_id,
            attempt=attempts,
            timeout_seconds=min(timeout, remaining()),
            prepared=prepared,
        )
        try:
            result = await extractor.extract(files, declared_type, options)
        except ProviderUnavailableError as ex:
            error = ex
        except ExtractionError as ex:
            input_tokens += ex.input_tokens
            output_tokens += ex.output_tokens
            cost += estimate_cost(ex.input_tokens, ex.output_tokens)
            return finish(None, ex)
        else:
            input_tokens += result.input_tokens
            output_tokens += result.output_tokens
            cost += result.estimated_cost
            return finish(result, None)
        finally:
            semaphore.release()

        input_tokens += error.input_tokens
        output_tokens += error.output_tokens
        cost += estimate_cost(error.input_tokens, error.output_tokens)
        waits = ExtractionConfig.RETRY_WAITS
        wait = error.retry_after if error.retry_after is not None else waits[min(attempts - 1, len(waits) - 1)]
        if attempts >= ExtractionConfig.MAX_ATTEMPTS or wait > remaining() - minimum:
            break
        await sleep(wait)

    return finish(None, error or ProviderUnavailableError("No time left to call the provider"))
