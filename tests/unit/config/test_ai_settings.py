import importlib
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.config import AI, validation, variables
from app.config.validation import validate_ai_settings
from app.main import app

AI_ENV_VARS = (
    "GOOGLE_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_TIMEOUT_SECONDS",
    "AI_MAX_DOCUMENT_BYTES",
    "AI_RETRY_BUDGET_SECONDS",
    "AI_MAX_CONCURRENT_CALLS",
    "AI_MAX_ANALYSIS_RUNS",
)
FAKE_KEY = "fake-google-api-key-for-tests"


@pytest.fixture
def load_ai(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *_args, **_kwargs: None)
    for name in AI_ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    def _load(**env: str):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(variables).AI

    yield _load
    monkeypatch.undo()
    importlib.reload(variables)


@pytest.fixture
def ai_settings(monkeypatch):
    monkeypatch.setattr(validation, "ENVIRONMENT", "LOCAL")
    monkeypatch.setattr(AI, "GOOGLE_API_KEY", FAKE_KEY)
    monkeypatch.setattr(AI, "GEMINI_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(AI, "RETRY_BUDGET_SECONDS", 30.0)
    monkeypatch.setattr(AI, "MAX_DOCUMENT_BYTES", 15 * 1024 * 1024)
    monkeypatch.setattr(AI, "MAX_CONCURRENT_CALLS", 4)
    monkeypatch.setattr(AI, "MAX_ANALYSIS_RUNS", 3)
    return monkeypatch


class TestAISettingsFromEnv:
    """AI settings read from the environment."""

    def test_defaults(self, load_ai):
        ai = load_ai()

        assert ai.GOOGLE_API_KEY == ""
        assert ai.GEMINI_MODEL == "gemini-3.6-flash"
        assert ai.GEMINI_TIMEOUT_SECONDS == 30
        assert ai.MAX_DOCUMENT_BYTES == 15 * 1024 * 1024
        assert ai.RETRY_BUDGET_SECONDS == 55
        assert ai.MAX_CONCURRENT_CALLS == 4
        assert ai.MAX_ANALYSIS_RUNS == 3

    def test_override_by_env(self, load_ai):
        ai = load_ai(
            GOOGLE_API_KEY=FAKE_KEY,
            GEMINI_MODEL="gemini-other",
            GEMINI_TIMEOUT_SECONDS="7.5",
            AI_MAX_DOCUMENT_BYTES="2048",
            AI_RETRY_BUDGET_SECONDS="30",
            AI_MAX_CONCURRENT_CALLS="2",
            AI_MAX_ANALYSIS_RUNS="5",
        )

        assert ai.GOOGLE_API_KEY == FAKE_KEY
        assert ai.GEMINI_MODEL == "gemini-other"
        assert ai.GEMINI_TIMEOUT_SECONDS == 7.5
        assert ai.MAX_DOCUMENT_BYTES == 2048
        assert ai.RETRY_BUDGET_SECONDS == 30
        assert ai.MAX_CONCURRENT_CALLS == 2
        assert ai.MAX_ANALYSIS_RUNS == 5

    def test_empty_variables_fall_back_to_defaults(self, load_ai):
        ai = load_ai(**dict.fromkeys(AI_ENV_VARS, ""))

        assert ai.GEMINI_MODEL == "gemini-3.6-flash"
        assert ai.GEMINI_TIMEOUT_SECONDS == 30
        assert ai.MAX_DOCUMENT_BYTES == 15 * 1024 * 1024
        assert ai.RETRY_BUDGET_SECONDS == 55
        assert ai.MAX_ANALYSIS_RUNS == 3


@pytest.mark.usefixtures("ai_settings")
class TestValidateAISettings:
    """validate_ai_settings."""

    def test_valid_settings(self):
        validate_ai_settings()

    def test_key_not_required_in_local(self, ai_settings):
        ai_settings.setattr(AI, "GOOGLE_API_KEY", "")

        validate_ai_settings()

    @pytest.mark.parametrize("environment", ["STAGING", "PRODUCTION"])
    def test_key_required_outside_local(self, ai_settings, environment):
        ai_settings.setattr(validation, "ENVIRONMENT", environment)
        ai_settings.setattr(AI, "GOOGLE_API_KEY", "")

        with pytest.raises(ValueError, match="GOOGLE_API_KEY environment variable is required"):
            validate_ai_settings()

    def test_passes_outside_local_with_key(self, ai_settings):
        ai_settings.setattr(validation, "ENVIRONMENT", "PRODUCTION")

        validate_ai_settings()

    @pytest.mark.parametrize("timeout", [0, -1, 9.9])
    def test_rejects_timeout_below_the_provider_minimum(self, ai_settings, timeout):
        ai_settings.setattr(AI, "GEMINI_TIMEOUT_SECONDS", timeout)

        with pytest.raises(ValueError, match="GEMINI_TIMEOUT_SECONDS must be >= 10") as exc:
            validate_ai_settings()
        assert FAKE_KEY not in str(exc.value)

    def test_rejects_budget_lower_than_timeout(self, ai_settings):
        ai_settings.setattr(AI, "GEMINI_TIMEOUT_SECONDS", 30.0)
        ai_settings.setattr(AI, "RETRY_BUDGET_SECONDS", 25.0)

        with pytest.raises(ValueError, match="AI_RETRY_BUDGET_SECONDS") as exc:
            validate_ai_settings()
        assert FAKE_KEY not in str(exc.value)

    def test_rejects_a_budget_that_outlives_the_claim(self, ai_settings):
        ai_settings.setattr(AI, "RETRY_BUDGET_SECONDS", 120.0)

        with pytest.raises(ValueError, match="below the claim expiry") as exc:
            validate_ai_settings()
        assert FAKE_KEY not in str(exc.value)

    def test_accepts_budget_equal_to_timeout(self):
        validate_ai_settings()

    def test_storage_time_is_not_counted_since_the_claim_is_refreshed_before_the_provider(self, ai_settings):
        ai_settings.setattr(AI, "RETRY_BUDGET_SECONDS", 100.0)

        validate_ai_settings()

    @pytest.mark.parametrize("size", [0, -5])
    def test_rejects_non_positive_max_document_bytes(self, ai_settings, size):
        ai_settings.setattr(AI, "MAX_DOCUMENT_BYTES", size)

        with pytest.raises(ValueError, match="AI_MAX_DOCUMENT_BYTES must be > 0") as exc:
            validate_ai_settings()
        assert FAKE_KEY not in str(exc.value)

    @pytest.mark.parametrize("name", ["MAX_CONCURRENT_CALLS", "MAX_ANALYSIS_RUNS"])
    def test_rejects_non_positive_limits(self, ai_settings, name):
        ai_settings.setattr(AI, name, 0)

        with pytest.raises(ValueError, match=f"AI_{name} must be > 0"):
            validate_ai_settings()


class TestLifespan:
    """FastAPI lifespan."""

    def test_startup_runs_validation_and_database_check(self):
        with (
            patch("app.main.validate_ai_settings") as validate,
            patch("app.main.test_connection") as check_db,
            TestClient(app),
        ):
            validate.assert_called_once()
            check_db.assert_called_once()

    def test_invalid_settings_stop_the_startup(self):
        with (
            patch("app.main.validate_ai_settings", side_effect=ValueError("bad settings")),
            patch("app.main.test_connection"),
            pytest.raises(ValueError, match="bad settings"),
            TestClient(app),
        ):
            pass
