"""Centralized logging configuration for BriefReady."""

import logging
import sys


def configure_logging(log_level: str = "INFO") -> logging.Logger:
    """Configure root logging formatting and level once at application startup."""
    resolved_level = getattr(logging, log_level.upper(), logging.INFO)
    log_format = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"

    root_logger = logging.getLogger()
    if not root_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(log_format))
        root_logger.addHandler(handler)
    else:
        for handler in root_logger.handlers:
            handler.setFormatter(logging.Formatter(log_format))

    root_logger.setLevel(resolved_level)
    return logging.getLogger("briefready")
