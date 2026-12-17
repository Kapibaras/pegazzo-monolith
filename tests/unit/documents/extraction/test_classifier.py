import json
from pathlib import Path

import pytest

from app.documents.extraction.classifier import classify_api_error, classify_provider_error, is_content_block
from app.documents.extraction.errors import (
    ExtractionError,
    InputTooLargeError,
    ProviderErrorClass,
    ProviderUnavailableError,
)

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "gemini_errors"


def _fixtures():
    return [
        pytest.param(json.loads(path.read_text(encoding="utf-8")), id=path.stem) for path in sorted(FIXTURES.glob("*.json"))
    ]


class TestCapturedErrors:
    """Every captured or documented provider error lands in its class."""

    @pytest.mark.parametrize("fixture", _fixtures())
    def test_fixture_class(self, fixture):
        info = classify_api_error(fixture["code"], fixture["status"], fixture["message"], fixture["details"])

        assert info.error_class == ProviderErrorClass(fixture["expected_class"])

    def test_every_fixture_declares_where_it_comes_from(self):
        sources = {json.loads(path.read_text(encoding="utf-8"))["source"] for path in FIXTURES.glob("*.json")}

        assert sources <= {"probe", "poc", "synthetic"}


class TestQuota:
    """Per-minute limits are retried; daily quotas and spend caps are not."""

    @staticmethod
    def _load(name):
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    def test_per_minute_limit_keeps_the_retry_delay(self):
        fixture = self._load("rate_limit_per_minute")

        info = classify_api_error(fixture["code"], fixture["status"], fixture["message"], fixture["details"])

        assert info.retry_after == 24.0
        assert info.reason == "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"

    def test_daily_quota_ignores_the_short_retry_delay(self):
        fixture = self._load("quota_per_day")

        info = classify_api_error(fixture["code"], fixture["status"], fixture["message"], fixture["details"])

        assert info.error_class is ProviderErrorClass.QUOTA_OR_BILLING
        assert info.retry_after is None
        assert info.reason == "GenerateRequestsPerDayPerProjectPerModel-FreeTier"

    def test_fractional_retry_delay(self):
        details = {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "8.5s"}]}}

        assert classify_api_error(503, "UNAVAILABLE", "busy", details).retry_after == 8.5

    def test_invalid_key_reports_the_reason(self):
        fixture = self._load("invalid_api_key")

        info = classify_api_error(fixture["code"], fixture["status"], fixture["message"], fixture["details"])

        assert info.reason == "API_KEY_INVALID"


class TestShapes:
    """Bodies with missing or unexpected parts."""

    @pytest.mark.parametrize("details", [None, "raw text", {"error": "text"}, {"error": {"details": "x"}}])
    def test_unusual_bodies(self, details):
        assert classify_api_error(500, None, None, details).error_class is ProviderErrorClass.TRANSIENT

    def test_status_and_message_read_from_the_body(self):
        details = {"error": {"status": "INVALID_ARGUMENT", "message": "Unable to process input image."}}

        info = classify_api_error(400, None, None, details)

        assert info.error_class is ProviderErrorClass.INPUT
        assert info.status == "INVALID_ARGUMENT"

    def test_no_code_is_transient(self):
        assert classify_api_error(None, None, None, None).error_class is ProviderErrorClass.TRANSIENT

    def test_billing_reason_on_403(self):
        details = {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "BILLING_DISABLED"}]}}

        assert classify_api_error(403, "PERMISSION_DENIED", "", details).error_class is ProviderErrorClass.QUOTA_OR_BILLING


class TestUnrecognizedClientErrors:
    """Only the codes the API uses for a wrong key, model or setting stop the provider for everyone."""

    @pytest.mark.parametrize(
        ("code", "status"),
        [(400, "INVALID_ARGUMENT"), (401, "UNAUTHENTICATED"), (403, "PERMISSION_DENIED"), (404, "NOT_FOUND")],
    )
    def test_configuration_codes(self, code, status):
        info = classify_api_error(code, status, "Something new about the request.", None)

        assert info.error_class is ProviderErrorClass.CONFIGURATION

    @pytest.mark.parametrize(("code", "status"), [(409, "ABORTED"), (499, "CANCELLED"), (422, None), (405, None)])
    def test_other_client_errors_are_transient(self, code, status):
        details = {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "3s"}]}}

        info = classify_api_error(code, status, "Something new.", details)

        assert info.error_class is ProviderErrorClass.TRANSIENT
        assert info.retry_after == 3.0


class TestExceptions:
    """Class of the exceptions raised by the extractor."""

    def test_provider_unavailable_is_transient(self):
        assert classify_provider_error(ProviderUnavailableError("down", 503)) is ProviderErrorClass.TRANSIENT

    def test_extraction_error_keeps_its_class(self):
        error = ExtractionError("blocked", error_class=ProviderErrorClass.CONTENT_BLOCKED)

        assert classify_provider_error(error) is ProviderErrorClass.CONTENT_BLOCKED

    def test_input_too_large_is_input(self):
        assert classify_provider_error(InputTooLargeError("too big")) is ProviderErrorClass.INPUT

    def test_unexpected_exception_is_transient(self):
        assert classify_provider_error(RuntimeError("boom")) is ProviderErrorClass.TRANSIENT


class TestContentBlock:
    """Finish reasons that mean the provider refused the content."""

    @pytest.mark.parametrize(
        "reason",
        ["SAFETY", "spii", "PROHIBITED_CONTENT", "RECITATION", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT"],
    )
    def test_blocking_reasons(self, reason):
        assert is_content_block(reason)

    @pytest.mark.parametrize("reason", [None, "", "STOP", "MAX_TOKENS", "OTHER", "LANGUAGE"])
    def test_other_reasons(self, reason):
        assert not is_content_block(reason)
