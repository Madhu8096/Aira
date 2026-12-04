import logging
from backend.app.core.config import Settings
from backend.app.core.logging import (
    AIRA_HANDLER_NAME,
    DEFAULT_DATE_FORMAT,
    DEFAULT_LOG_FORMAT,
    get_logger,
    setup_logging,
)


def test_setup_logging_debug_mode():
    settings = Settings(DEBUG=True)
    setup_logging(settings)

    root_logger = logging.getLogger()
    assert root_logger.level == logging.DEBUG


def test_setup_logging_info_mode():
    settings = Settings(DEBUG=False)
    setup_logging(settings)

    root_logger = logging.getLogger()
    assert root_logger.level == logging.INFO


def test_setup_logging_idempotent():
    settings = Settings(DEBUG=False)
    root_logger = logging.getLogger()

    # Call multiple times
    setup_logging(settings)
    setup_logging(settings)
    setup_logging(settings)

    # There must only be exactly one handler with AIRA_HANDLER_NAME
    aira_handlers = [
        h for h in root_logger.handlers if getattr(h, "name", None) == AIRA_HANDLER_NAME
    ]
    assert len(aira_handlers) == 1


def test_application_handler_formatting():
    settings = Settings(DEBUG=False)
    setup_logging(settings)

    root_logger = logging.getLogger()
    app_handler = next(
        h for h in root_logger.handlers if getattr(h, "name", None) == AIRA_HANDLER_NAME
    )

    assert app_handler.formatter is not None
    assert app_handler.formatter._fmt == DEFAULT_LOG_FORMAT
    assert app_handler.formatter.datefmt == DEFAULT_DATE_FORMAT

    # Verify log record format output
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname="test.py",
        lineno=10,
        msg="Test log message",
        args=(),
        exc_info=None,
    )
    formatted = app_handler.format(record)
    assert "INFO" in formatted
    assert "test.logger" in formatted
    assert "Test log message" in formatted


def test_setup_logging_preserves_third_party_handlers():
    root_logger = logging.getLogger()

    # Create and attach a mock third-party handler
    third_party_handler = logging.StreamHandler()
    third_party_handler.name = "third_party_custom_handler"
    custom_formatter = logging.Formatter("CUSTOM: %(message)s")
    third_party_handler.setFormatter(custom_formatter)
    root_logger.addHandler(third_party_handler)

    try:
        # Re-run setup_logging
        setup_logging(Settings(DEBUG=False))

        # Ensure third-party handler is still present and formatter is untouched
        found = next(
            (h for h in root_logger.handlers if getattr(h, "name", None) == "third_party_custom_handler"),
            None,
        )
        assert found is not None
        assert found.formatter == custom_formatter
    finally:
        # Cleanup
        if third_party_handler in root_logger.handlers:
            root_logger.removeHandler(third_party_handler)


def test_get_logger():
    logger = get_logger("backend.test_module")
    assert isinstance(logger, logging.Logger)
    assert logger.name == "backend.test_module"


def test_application_handler_uses_stderr_not_stdout():
    import sys

    settings = Settings(DEBUG=False)
    setup_logging(settings)

    root_logger = logging.getLogger()
    app_handler = next(
        h for h in root_logger.handlers if getattr(h, "name", None) == AIRA_HANDLER_NAME
    )
    assert app_handler.stream is sys.stderr
