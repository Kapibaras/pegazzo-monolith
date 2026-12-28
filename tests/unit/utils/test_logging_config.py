import logging

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from uvicorn.logging import AccessFormatter

from app.database.core import engine
from app.utils.logging_config import logger, redact_database_detail, redacting_record_factory

CURP = "AAAA010101HDFXXX01"
UNIQUE_VIOLATION = (
    'duplicate key value violates unique constraint "driver_identification_number_key"\n'
    f"DETAIL:  Key (identification_number)=({CURP}) already exists."
)


def _record(msg, args, name="test"):
    return redacting_record_factory(name, logging.ERROR, __file__, 1, msg, args, None)


class TestRedactDatabaseDetail:
    """redact_database_detail."""

    def test_replaces_the_detail_line(self):
        redacted = redact_database_detail(UNIQUE_VIOLATION)

        assert CURP not in redacted
        assert "driver_identification_number_key" in redacted
        assert "DETAIL: [redacted]" in redacted

    def test_replaces_a_failing_row(self):
        redacted = redact_database_detail(f"violates check constraint\nDETAIL:  Failing row contains (1, {CURP}).")

        assert CURP not in redacted

    def test_keeps_text_without_detail(self):
        assert redact_database_detail("Error creating driver DRV-001") == "Error creating driver DRV-001"


class TestLogRecords:
    """Log records built by the application."""

    def test_message_argument_is_redacted(self, caplog):
        with caplog.at_level(logging.ERROR):
            logger.error("Error creating driver %s due to: %s", "DRV-001", UNIQUE_VIOLATION)

        assert CURP not in caplog.text
        assert "Error creating driver DRV-001" in caplog.text

    def test_traceback_is_redacted(self, caplog):
        error = IntegrityError("INSERT INTO driver", {}, Exception(UNIQUE_VIOLATION))
        with caplog.at_level(logging.ERROR):
            logger.error("Error creating driver %s", "DRV-001", exc_info=error)

        assert CURP not in caplog.text
        assert "IntegrityError" in caplog.text

    @pytest.mark.parametrize("logger_name", ["app.worker.base", "uvicorn.error", "celery.app.trace"])
    def test_every_logger_is_redacted(self, caplog, logger_name):
        with caplog.at_level(logging.ERROR):
            logging.getLogger(logger_name).error("Task failed: %s", UNIQUE_VIOLATION)

        assert CURP not in caplog.text

    def test_message_without_detail_keeps_its_arguments(self, caplog):
        with caplog.at_level(logging.INFO):
            logger.info("Analysis %s created: files=%d", "a1", 2)

        assert caplog.records[-1].args == ("a1", 2)
        assert "Analysis a1 created: files=2" in caplog.text

    def test_detail_argument_is_redacted_keeping_the_arguments(self):
        record = _record("Error creating driver %s due to: %s", ("DRV-001", UNIQUE_VIOLATION))

        assert len(record.args) == 2
        assert record.args[0] == "DRV-001"
        assert CURP not in record.getMessage()

    def test_mapping_arguments_are_redacted(self):
        record = _record("Error: %(reason)s", ({"reason": UNIQUE_VIOLATION},))

        assert CURP not in record.getMessage()
        assert "DETAIL: [redacted]" in record.getMessage()

    def test_access_log_line_keeps_its_format(self):
        record = _record(
            '%s - "%s %s HTTP/%s" %d',
            ("1.2.3.4", "GET", "/cars?q=DETAIL:x", "1.1", 200),
            name="uvicorn.access",
        )

        line = AccessFormatter().format(record)

        assert "DETAIL:x" not in line
        assert "[redacted]" in line

    def test_malformed_call_does_not_raise(self):
        record = _record("Failed %s for %s", ("x",))

        assert record.getMessage() == "Unformattable log message: Failed %s for %s"

    def test_malformed_call_with_detail_is_redacted(self):
        record = _record(f"Failed %s for %d {UNIQUE_VIOLATION}", ("x", "y"))

        assert record.getMessage().startswith("Unformattable log message: ")
        assert CURP not in record.getMessage()


class TestEngineParameters:
    """SQLAlchemy statement parameters."""

    def test_application_engine_hides_parameters(self):
        assert engine.hide_parameters is True

    def test_hidden_parameters_are_not_in_the_error(self):
        throwaway = create_engine("sqlite://", hide_parameters=True)
        with throwaway.connect() as conn:
            conn.execute(text("CREATE TABLE driver (curp TEXT UNIQUE)"))
            conn.execute(text("INSERT INTO driver VALUES (:curp)"), {"curp": CURP})
            with pytest.raises(IntegrityError) as error:
                conn.execute(text("INSERT INTO driver VALUES (:curp)"), {"curp": CURP})

        assert CURP not in str(error.value)
