"""Central logging configuration for SyncLink."""

from __future__ import annotations

import logging
from pathlib import Path

from shared.constants import DEFAULT_LOG_NAME

_LOGGER_NAME = "synclink"
_CONFIGURED = False


def configure_logging(data_dir: str | Path, level: str = "INFO") -> logging.Logger:
    """Configure the ``synclink`` logger with console and rotating file output.

    Safe to call repeatedly: existing SyncLink handlers are removed first.
    """
    global _CONFIGURED
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)
    try:
        directory = Path(data_dir)
        directory.mkdir(parents=True, exist_ok=True)
        from logging.handlers import RotatingFileHandler

        file_handler = RotatingFileHandler(
            directory / DEFAULT_LOG_NAME, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass
    _CONFIGURED = True
    return logger


def get_logger() -> logging.Logger:
    """Return the SyncLink logger, configuring console output if needed."""
    if not _CONFIGURED:
        return configure_logging(Path("data"), "INFO")
    return logging.getLogger(_LOGGER_NAME)
