import importlib
import logging

import pytest

from app.config import UPLOADS, variables
from app.config.validation import validate_upload_settings

UPLOAD_ENV_VARS = ("UPLOAD_MAX_DOCUMENT_BYTES", "UPLOAD_MAX_IMAGE_BYTES", "AI_MAX_DOCUMENT_BYTES")


@pytest.fixture
def load_uploads(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *_args, **_kwargs: None)
    for name in UPLOAD_ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    def _load(**env: str):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        return importlib.reload(variables).UPLOADS

    yield _load
    monkeypatch.undo()
    importlib.reload(variables)


@pytest.fixture
def upload_settings(monkeypatch):
    for name in UPLOAD_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(UPLOADS, "MAX_DOCUMENT_BYTES", 15 * 1024 * 1024)
    monkeypatch.setattr(UPLOADS, "MAX_IMAGE_BYTES", 10 * 1024 * 1024)
    return monkeypatch


class TestUploadSettingsFromEnv:
    """Upload limits read from the environment."""

    def test_defaults(self, load_uploads):
        uploads = load_uploads()

        assert uploads.MAX_DOCUMENT_BYTES == 15 * 1024 * 1024
        assert uploads.MAX_IMAGE_BYTES == 10 * 1024 * 1024

    def test_override_by_env(self, load_uploads):
        uploads = load_uploads(UPLOAD_MAX_DOCUMENT_BYTES="2048", UPLOAD_MAX_IMAGE_BYTES="1024")

        assert uploads.MAX_DOCUMENT_BYTES == 2048
        assert uploads.MAX_IMAGE_BYTES == 1024

    def test_document_limit_falls_back_to_the_legacy_variable(self, load_uploads):
        uploads = load_uploads(AI_MAX_DOCUMENT_BYTES="4096")

        assert uploads.MAX_DOCUMENT_BYTES == 4096

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("UPLOAD_MAX_DOCUMENT_BYTES", "15MB"),
            ("AI_MAX_DOCUMENT_BYTES", "15MB"),
            ("UPLOAD_MAX_IMAGE_BYTES", "1.5"),
        ],
    )
    def test_invalid_value_names_the_variable(self, load_uploads, name, value):
        with pytest.raises(ValueError, match=f"{name} must be an integer \\(got '{value}'\\)"):
            load_uploads(**{name: value})

    def test_new_variable_wins_over_the_legacy_one(self, load_uploads):
        uploads = load_uploads(UPLOAD_MAX_DOCUMENT_BYTES="2048", AI_MAX_DOCUMENT_BYTES="4096")

        assert uploads.MAX_DOCUMENT_BYTES == 2048

    def test_empty_variables_fall_back_to_defaults(self, load_uploads):
        uploads = load_uploads(**dict.fromkeys(UPLOAD_ENV_VARS, ""))

        assert uploads.MAX_DOCUMENT_BYTES == 15 * 1024 * 1024
        assert uploads.MAX_IMAGE_BYTES == 10 * 1024 * 1024


@pytest.mark.usefixtures("upload_settings")
class TestValidateUploadSettings:
    """validate_upload_settings."""

    def test_valid_settings(self, caplog):
        with caplog.at_level(logging.WARNING):
            validate_upload_settings()

        assert "deprecated" not in caplog.text

    @pytest.mark.parametrize(
        ("attribute", "name"),
        [("MAX_DOCUMENT_BYTES", "UPLOAD_MAX_DOCUMENT_BYTES"), ("MAX_IMAGE_BYTES", "UPLOAD_MAX_IMAGE_BYTES")],
    )
    @pytest.mark.parametrize("size", [0, -5])
    def test_rejects_non_positive_limits(self, upload_settings, attribute, name, size):
        upload_settings.setattr(UPLOADS, attribute, size)

        with pytest.raises(ValueError, match=f"{name} must be > 0"):
            validate_upload_settings()

    def test_warns_while_the_legacy_variable_is_used(self, upload_settings, caplog):
        upload_settings.setenv("AI_MAX_DOCUMENT_BYTES", "15728640")

        with caplog.at_level(logging.WARNING):
            validate_upload_settings()

        assert "AI_MAX_DOCUMENT_BYTES is deprecated" in caplog.text

    def test_no_warning_when_the_new_variable_is_set(self, upload_settings, caplog):
        upload_settings.setenv("AI_MAX_DOCUMENT_BYTES", "15728640")
        upload_settings.setenv("UPLOAD_MAX_DOCUMENT_BYTES", "15728640")

        with caplog.at_level(logging.WARNING):
            validate_upload_settings()

        assert "deprecated" not in caplog.text
