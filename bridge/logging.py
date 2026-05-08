"""Structured logging configuration for hermes-opencode-bridge.

Provides JSON file output (DEBUG with rotation) and colored console output (INFO).
Privacy rule: content fields are stripped at INFO level and above, preserved at DEBUG.
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import structlog

# Fields considered "content" that should be stripped at INFO+ for privacy
_PRIVACY_CONTENT_FIELDS = frozenset(
    {"content", "body", "text", "payload", "data", "full_message"}
)


def _privacy_processor(logger, method_name, event_dict):
    """Remove content fields at INFO level and above — keep only IDs."""
    level = (event_dict.get("level") or method_name or "info").lower()
    if level in ("info", "warning", "error", "critical"):
        for key in list(event_dict.keys()):
            if key in _PRIVACY_CONTENT_FIELDS:
                event_dict.pop(key, None)
    return event_dict


def configure_logging(
    log_file: str = "/tmp/bridge.log",
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> None:
    """Configure structlog with JSON file output and colored console output.

    File handler:  DEBUG level, JSON format, rotates at *max_bytes* (default 10 MB).
    Console handler: INFO level, human-readable coloured output.

    Args:
        log_file: Path for the rotating JSON log file.
        max_bytes: Maximum bytes per log file before rotation.
        backup_count: Number of rotated backup files to keep.
    """
    structlog.reset_defaults()

    json_formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer(),
        foreign_pre_chain=[],
    )
    console_formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.dev.ConsoleRenderer(colors=True),
        foreign_pre_chain=[],
    )

    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    file_handler = RotatingFileHandler(
        str(log_path), maxBytes=max_bytes, backupCount=backup_count
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(json_formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(console_formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(console_handler)
    root.setLevel(logging.DEBUG)

    structlog.configure(
        processors=[
            _privacy_processor,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger with ``module=name`` bound into context."""
    return structlog.get_logger(module=name)
