"""
logger_config.py — Structured logging setup with console + rotating file handler.
"""

import logging
import os
from logging.handlers import RotatingFileHandler


def setup_logger(
    name: str = "myoperator_monitor",
    log_file: str = "logs/monitor.log",
    level: str = "INFO",
    max_bytes: int = 5 * 1024 * 1024,  # 5 MB
    backup_count: int = 5,
) -> logging.Logger:
    """
    Configure and return the application logger.
    Creates log directory automatically if missing.
    """
    # Ensure log directory exists
    log_dir = os.path.dirname(log_file)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    logger = logging.getLogger(name)

    # Avoid duplicate handlers on re-import
    if logger.handlers:
        return logger

    log_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(log_level)

    # Formatter with timestamp, level, module, and message
    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(module)s:%(lineno)d | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(fmt)
    logger.addHandler(console_handler)

    # Rotating file handler
    try:
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError as e:
        logger.warning(f"Could not create log file handler: {e}. Logging to console only.")

    return logger


def get_logger(name: str = "myoperator_monitor") -> logging.Logger:
    """Retrieve an already-configured logger by name."""
    return logging.getLogger(name)
