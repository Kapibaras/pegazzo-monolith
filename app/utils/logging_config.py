import logging
import re

_DATABASE_DETAIL = re.compile(r"DETAIL:.*")
_REDACTED_DETAIL = "DETAIL: [redacted]"
_exception_formatter = logging.Formatter()
_base_record_factory = logging.getLogRecordFactory()


def redact_database_detail(text: str) -> str:
    """Replace the DETAIL lines of database errors, which echo the offending values, with a placeholder."""
    return _DATABASE_DETAIL.sub(_REDACTED_DETAIL, text)


def redacting_record_factory(*args, **kwargs) -> logging.LogRecord:
    """Build a log record whose message and traceback carry no database DETAIL values."""
    record = _base_record_factory(*args, **kwargs)
    message = record.getMessage()
    if "DETAIL:" in message:
        record.msg = redact_database_detail(message)
        record.args = ()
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
