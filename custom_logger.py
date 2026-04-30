"""
Custom logging setup for the automation system.
Provides both console and rotating file logging.
"""

import logging
import logging.handlers
import os
from typing import Optional


def setup_logger(
    log_file: str = "logs/custom_monitor.log",
    level: str = "INFO",
    max_bytes: int = 5242880,
    backup_count: int = 5
) -> logging.Logger:
    """
    Initialize logger with console + rotating file output.

    Args:
        log_file: Path to log file
        level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        max_bytes: Max log file size before rotation
        backup_count: Number of backup log files to keep

    Returns:
        Configured logger instance
    """
    # Create logs directory if not exists
    log_dir = os.path.dirname(log_file)
    if log_dir and not os.path.exists(log_dir):
        os.makedirs(log_dir, exist_ok=True)

    # Create logger
    logger = logging.getLogger("CustomMonitor")
    logger.setLevel(getattr(logging, level))

    # Avoid duplicate handlers
    if logger.hasHandlers():
        logger.handlers.clear()

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(getattr(logging, level))
    console_format = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    console_handler.setFormatter(console_format)
    logger.addHandler(console_handler)

    # Rotating file handler
    file_handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8"
    )
    file_handler.setLevel(getattr(logging, level))
    file_format = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(funcName)s() → %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    file_handler.setFormatter(file_format)
    logger.addHandler(file_handler)

    return logger


def get_logger(name: str = "CustomMonitor") -> logging.Logger:
    """Get or create a logger instance."""
    return logging.getLogger(name)
