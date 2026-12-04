"""Centralized logging configuration module for Aira AI backend."""

import logging
import sys
from typing import Optional
from backend.app.core.config import Settings, get_settings

DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DEFAULT_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
AIRA_HANDLER_NAME = "aira_console_handler"


def setup_logging(settings: Optional[Settings] = None) -> None:
    """Configure the application logging safely and idempotently.

    - Ensures consistent formatting for the application-owned handler.
    - Preserves third-party and test handlers without unintended modification.
    - Prevents handler duplication across repeated initializations.
    - Sets log level to DEBUG if settings.DEBUG is True, else INFO.
    """
    if settings is None:
        settings = get_settings()

    log_level = logging.DEBUG if settings.DEBUG else logging.INFO

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Locate application-owned handler if already attached
    app_handler = next(
        (h for h in root_logger.handlers if getattr(h, "name", None) == AIRA_HANDLER_NAME),
        None,
    )

    formatter = logging.Formatter(fmt=DEFAULT_LOG_FORMAT, datefmt=DEFAULT_DATE_FORMAT)

    if app_handler is not None:
        # Update existing application handler
        app_handler.setLevel(log_level)
        app_handler.setFormatter(formatter)
    else:
        # Create and attach the designated application console handler on stderr
        # (stdout is reserved for the structured sidecar READY frame and closed by Tauri after bootstrap)
        handler = logging.StreamHandler(sys.stderr)
        handler.name = AIRA_HANDLER_NAME
        handler.setLevel(log_level)
        handler.setFormatter(formatter)
        root_logger.addHandler(handler)

    # Align standard web server loggers with application settings
    for logger_name in ("uvicorn", "uvicorn.error", "fastapi"):
        logging.getLogger(logger_name).setLevel(log_level)


def get_logger(name: str) -> logging.Logger:
    """Return a logger configured for the specified module name."""
    return logging.getLogger(name)
