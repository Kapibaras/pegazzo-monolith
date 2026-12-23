import asyncio
import json
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import cache
from typing import Any

import httpx
import pydantic
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import AI
from app.config.constants import ExtractionConfig
from app.documents.extraction.base import ExtractionFile, ExtractionOptions, ExtractionResult
from app.documents.extraction.classifier import classify_api_error, is_content_block
from app.documents.extraction.errors import CallOutcome, ExtractionError, ProviderErrorClass, ProviderUnavailableError
from app.documents.extraction.pages import prepare_files
from app.documents.extraction.prompt import UNKNOWN_TYPE, build_prompt, extraction_spec, taxonomy
from app.enum.document import ExpirySource
from app.utils.logging_config import logger

INVALID_RESPONSE_ERRORS = (
    json.JSONDecodeError,
    genai_errors.UnknownApiResponseError,
    pydantic.ValidationError,
    httpx.DecodingError,
)
COMMON_KEYS = ("detected_type", "issuing_state", "expiry_source", "fields", "unreadable_fields")


@dataclass(frozen=True)
class ParsedOutput:
    """Model output after validation against the declared type."""

    detected_type: str
    issuing_state: str | None
    expiry_source: ExpirySource
    fields: dict[str, str | None]
    unreadable_fields: list[str]


def estimate_cost(input_tokens: int, output_tokens: int, today: date | None = None) -> float:
    """Return the estimated USD cost of one call with the configured per-token prices."""
    today = today or datetime.now(UTC).date()
    for until, input_price, output_price in ExtractionConfig.GEMINI_PRICES:
        if until is None or today <= date.fromisoformat(until):
            return round(input_tokens / 1_000_000 * input_price + output_tokens / 1_000_000 * output_price, 6)
    return 0.0


def build_response_schema(declared_type: str) -> types.Schema:
    """Response schema: common keys plus every field of the declared type as a nullable string."""
    spec = extraction_spec(declared_type)
    names = list(spec["fields"])
    fields = types.Schema(
        type=types.Type.OBJECT,
        properties={name: types.Schema(type=types.Type.STRING, nullable=True) for name in names},
        required=names,
        property_ordering=names,
    )
    return types.Schema(
        type=types.Type.OBJECT,
        properties={
            "detected_type": types.Schema(type=types.Type.STRING, enum=taxonomy()),
            "issuing_state": types.Schema(type=types.Type.STRING, nullable=True),
            "expiry_source": types.Schema(type=types.Type.STRING, enum=[e.value for e in ExpirySource]),
            "fields": fields,
            "unreadable_fields": types.Schema(
                type=types.Type.ARRAY,
                items=types.Schema(type=types.Type.STRING, enum=names),
            ),
        },
        required=[*COMMON_KEYS],
        property_ordering=[*COMMON_KEYS],
    )


def _clean(value: Any) -> str | None:
    if value is None or isinstance(value, dict | list):
        return None
    text = str(value).strip()
    return text or None


def parse_output(text: str, declared_type: str) -> ParsedOutput:
    """Parse and validate the model output against the declared type."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as ex:
        msg = "The provider returned invalid JSON"
        raise ProviderUnavailableError(msg, call_outcome=CallOutcome.MALFORMED_OUTPUT) from ex
    if not isinstance(data, dict):
        msg = "The provider did not return a JSON object"
        raise ProviderUnavailableError(msg, call_outcome=CallOutcome.MALFORMED_OUTPUT)

    raw_fields = data.get("fields")
    raw_fields = raw_fields if isinstance(raw_fields, dict) else {}
    names = extraction_spec(declared_type)["fields"]
    fields = {name: _clean(raw_fields.get(name)) for name in names}
    raw_unreadable = data.get("unreadable_fields")
    raw_unreadable = raw_unreadable if isinstance(raw_unreadable, list) else []
    unreadable = list(dict.fromkeys(name for name in raw_unreadable if name in names))
    for name in unreadable:
        fields[name] = None

    detected = _clean(data.get("detected_type"))
    detected = detected if detected in taxonomy() else UNKNOWN_TYPE
    source = _clean(data.get("expiry_source"))
    expiry_source = ExpirySource(source) if source in {e.value for e in ExpirySource} else ExpirySource.NONE
    return ParsedOutput(
        detected_type=detected,
        issuing_state=_clean(data.get("issuing_state")),
        expiry_source=expiry_source,
        fields=fields,
        unreadable_fields=unreadable,
    )


def _map_api_error(ex: genai_errors.APIError) -> Exception:
    code = ex.code
    info = classify_api_error(code, ex.status, ex.message, ex.details)
    if info.error_class is ProviderErrorClass.TRANSIENT:
        return ProviderUnavailableError(
            f"Provider unavailable ({code})",
            status_code=code,
            retry_after=info.retry_after,
            provider_status=info.status,
            provider_reason=info.reason,
        )
    return ExtractionError(
        f"Provider rejected the request ({code})",
        status_code=code,
        error_class=info.error_class,
        provider_status=info.status,
        provider_reason=info.reason,
    )


class GeminiExtractor:
    """Gemini implementation of DocumentExtractor."""

    def __init__(self, client: Any = None, model: str | None = None, timeout_seconds: float | None = None):
        self._client = client
        self.model = model or AI.GEMINI_MODEL
        self.timeout_seconds = timeout_seconds or AI.GEMINI_TIMEOUT_SECONDS

    @property
    def client(self) -> Any:
        """Return the SDK client, creating it with the configured key and timeout on first use."""
        if self._client is None:
            if not AI.GOOGLE_API_KEY:
                msg = "GOOGLE_API_KEY is not configured"
                raise ExtractionError(msg, error_class=ProviderErrorClass.CONFIGURATION)
            self._client = genai.Client(
                api_key=AI.GOOGLE_API_KEY,
                http_options=types.HttpOptions(timeout=int(self.timeout_seconds * 1000)),
            )
        return self._client

    def _config(self, declared_type: str, options: ExtractionOptions) -> types.GenerateContentConfig:
        thinking_level = options.thinking_level or AI.GEMINI_THINKING_LEVEL
        extra: dict[str, Any] = {"thinking_config": types.ThinkingConfig(thinking_level=thinking_level.upper())}
        if options.media_resolution:
            extra["media_resolution"] = types.MediaResolution[f"MEDIA_RESOLUTION_{options.media_resolution.upper()}"]
        timeout = options.timeout_seconds or self.timeout_seconds
        return types.GenerateContentConfig(
            http_options=types.HttpOptions(timeout=int(timeout * 1000)),
            temperature=0,
            max_output_tokens=ExtractionConfig.MAX_OUTPUT_TOKENS,
            response_mime_type="application/json",
            response_schema=build_response_schema(declared_type),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            **extra,
        )

    async def _generate(self, contents: list[Any], config: types.GenerateContentConfig, timeout: float) -> Any:
        try:
            async with asyncio.timeout(timeout):
                return await self.client.aio.models.generate_content(model=self.model, contents=contents, config=config)
        except genai_errors.APIError as ex:
            raise _map_api_error(ex) from ex
        except (TimeoutError, httpx.TimeoutException) as ex:
            msg = "Provider timeout"
            raise ProviderUnavailableError(msg, call_outcome=CallOutcome.TIMEOUT) from ex
        except INVALID_RESPONSE_ERRORS as ex:
            msg = "Invalid response from provider"
            raise ProviderUnavailableError(msg, call_outcome=CallOutcome.MALFORMED_OUTPUT) from ex
        except httpx.RequestError as ex:
            msg = "Provider connection error"
            raise ProviderUnavailableError(msg, call_outcome=CallOutcome.CONNECTION) from ex
        except ValueError as ex:
            msg = "Provider request could not be built"
            raise ExtractionError(msg, error_class=ProviderErrorClass.CONFIGURATION) from ex

    @staticmethod
    def _response_text(response: Any) -> str:
        feedback = getattr(response, "prompt_feedback", None)
        block_reason = _enum_name(getattr(feedback, "block_reason", None)) if feedback else None
        if block_reason:
            msg = "The provider blocked the request"
            raise ExtractionError(msg, error_class=ProviderErrorClass.CONTENT_BLOCKED, provider_reason=block_reason)
        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            msg = "The provider returned no candidates"
            raise ProviderUnavailableError(msg, call_outcome=CallOutcome.MALFORMED_OUTPUT)
        finish = _enum_name(getattr(candidates[0], "finish_reason", None))
        if finish == "MAX_TOKENS":
            msg = "The provider output was truncated"
            raise ExtractionError(msg, error_class=ProviderErrorClass.OUTPUT_LIMIT, provider_reason=finish)
        if is_content_block(finish):
            msg = "The provider blocked the response"
            raise ExtractionError(msg, error_class=ProviderErrorClass.CONTENT_BLOCKED, provider_reason=finish)
        return response.text or ""

    async def extract(
        self,
        files: list[ExtractionFile],
        declared_type: str,
        options: ExtractionOptions | None = None,
    ) -> ExtractionResult:
        """Send the files of one analysis in a single call and return the raw extraction."""
        options = options or ExtractionOptions()
        if not files:
            msg = "No files to extract"
            raise ExtractionError(msg)
        extraction_spec(declared_type)
        prepared = list(options.prepared or await asyncio.to_thread(prepare_files, files, declared_type))
        pages_sent = sum(p.pages_sent for p in prepared)
        log = CallLog(options, declared_type, self.model, len(prepared), pages_sent)

        contents: list[Any] = [build_prompt(declared_type, len(prepared))]
        contents += [types.Part.from_bytes(data=p.data, mime_type=p.mime_type) for p in prepared]
        config = self._config(declared_type, options)

        started = time.monotonic()
        try:
            response = await self._generate(contents, config, options.timeout_seconds or self.timeout_seconds)
            input_tokens, output_tokens = _usage(response)
            log.tokens(input_tokens, output_tokens)
            text = self._response_text(response)
            parsed = parse_output(text, declared_type)
        except (ExtractionError, ProviderUnavailableError) as ex:
            ex.input_tokens = log.entry["input_tokens"]
            ex.output_tokens = log.entry["output_tokens"]
            log.emit(started, ex)
            raise

        duration_ms = log.emit(started, None, parsed)
        return ExtractionResult(
            detected_type=parsed.detected_type,
            issuing_state=parsed.issuing_state,
            expiry_source=parsed.expiry_source,
            fields=parsed.fields,
            unreadable_fields=parsed.unreadable_fields,
            model_version=getattr(response, "model_version", None) or self.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost=estimate_cost(input_tokens, output_tokens),
            duration_ms=duration_ms,
            pages_sent=pages_sent,
            pages=[p.pages for p in prepared],
        )


def _enum_name(value: Any) -> str | None:
    if value is None:
        return None
    return getattr(value, "name", None) or str(value)


def _usage(response: Any) -> tuple[int, int]:
    """Return ``(input, output)`` tokens; output includes the thinking tokens (billed as output)."""
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return 0, 0
    output = (getattr(usage, "candidates_token_count", 0) or 0) + (getattr(usage, "thoughts_token_count", 0) or 0)
    return getattr(usage, "prompt_token_count", 0) or 0, output


class CallLog:
    """One structured log line per provider call."""

    def __init__(self, options: ExtractionOptions, declared_type: str, model: str, files: int, pages_sent: int):
        self.entry: dict[str, Any] = {
            "analysis_id": options.analysis_id,
            "declared_type": declared_type,
            "files": files,
            "pages_sent": pages_sent,
            "model": model,
            "attempt": options.attempt,
            "input_tokens": 0,
            "output_tokens": 0,
        }

    def tokens(self, input_tokens: int, output_tokens: int) -> None:
        """Record the token usage of the call."""
        self.entry["input_tokens"] = input_tokens
        self.entry["output_tokens"] = output_tokens

    def emit(self, started: float, error: Exception | None, parsed: ParsedOutput | None = None) -> int:
        """Write the log line and return the call duration in milliseconds."""
        duration_ms = int((time.monotonic() - started) * 1000)
        self.entry["duration_ms"] = duration_ms
        self.entry["estimated_cost"] = estimate_cost(self.entry["input_tokens"], self.entry["output_tokens"])
        if error is None:
            self.entry["outcome"] = "ok"
            self.entry["detected_type"] = parsed.detected_type if parsed else None
            self.entry["unreadable_fields"] = parsed.unreadable_fields if parsed else []
            logger.info("document_extraction_call %s", json.dumps(self.entry))
        else:
            self.entry["outcome"] = (
                "provider_unavailable" if isinstance(error, ProviderUnavailableError) else "extraction_error"
            )
            self.entry["status_code"] = getattr(error, "status_code", None)
            self.entry["error_class"] = str(getattr(error, "error_class", ProviderErrorClass.TRANSIENT))
            self.entry["provider_status"] = getattr(error, "provider_status", None)
            self.entry["provider_reason"] = getattr(error, "provider_reason", None)
            logger.warning("document_extraction_call %s", json.dumps(self.entry))
        return duration_ms


@cache
def get_document_extractor() -> GeminiExtractor:
    """Return the shared document extractor."""
    return GeminiExtractor()
