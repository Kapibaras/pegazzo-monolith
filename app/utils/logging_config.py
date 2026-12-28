import logging
import re
from collections.abc import Mapping
from typing import Any

_DATABASE_DETAIL = re.compile(r"DETAIL:.*")
_REDACTED_DETAIL = "DETAIL: [redacted]"
_exception_formatter = logging.Formatter()
_base_record_factory = logging.getLogRecordFactory()


def redact_database_detail(text: str) -> str:
    """Replace the DETAIL lines of database errors, which echo the offending values, with a placeholder."""
    return _DATABASE_DETAIL.sub(_REDACTED_DETAIL, text)


def _redact_argument(value: Any) -> Any:
    text = str(value)
    return redact_database_detail(text) if "DETAIL:" in text else value


def _redact_message(record: logging.LogRecord) -> None:
    if isinstance(record.msg, str) and "DETAIL:" in record.msg:
        record.msg = redact_database_detail(record.msg)
    if isinstance(record.args, Mapping):
        record.args = {key: _redact_argument(value) for key, value in record.args.items()}
    elif record.args:
        record.args = tuple(_redact_argument(value) for value in record.args)


def redacting_record_factory(*args, **kwargs) -> logging.LogRecord:
    """Build a log record whose message and traceback carry no database DETAIL values, without failing the caller."""
    record = _base_record_factory(*args, **kwargs)
    try:
        message = record.getMessage()
    except (TypeError, ValueError, KeyError):
        record.msg = f"Unformattable log message: {redact_database_detail(str(record.msg))}"
        record.args = ()
    else:
        if "DETAIL:" in message:
            _redact_message(record)
    if record.exc_info and record.exc_info[1] is not None:
        record.exc_text = redact_database_detail(_exception_formatter.formatException(record.exc_info))
    return record


def setup_logger():
    """Set up the logger."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    logging.setLogRecordFactory(redacting_record_factory)


logger = logging.getLogger(__name__)
setup_logger()
