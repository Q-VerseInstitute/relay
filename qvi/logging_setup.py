"""Centralised logging configuration for the QVI bot."""
from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def setup_logging(log_file: Path, level: int = logging.INFO) -> logging.Logger:
    """Configure the root ``qvi`` logger with console and rotating-file handlers."""
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger("qvi")
    root.setLevel(level)

    # Avoid duplicate handlers on re-invocation (e.g. reloads).
    if root.handlers:
        return root

    formatter = logging.Formatter(_FORMAT)

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    root.addHandler(stream)

    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # Discord library is noisy at INFO; keep it at WARNING.
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)

    return root


def get_logger(name: str) -> logging.Logger:
    """Return a child logger namespaced under ``qvi``."""
    return logging.getLogger(f"qvi.{name}")
