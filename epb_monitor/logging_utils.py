"""Logging helpers that never emit API keys."""

from __future__ import annotations

import logging
import sys
from typing import Optional


def mask_key(key: Optional[str]) -> str:
    if not key:
        return "(not set)"
    if key.startswith("epb_") and len(key) > 12:
        return key[:12] + "..."
    return "****"


class RedactingFilter(logging.Filter):
    def __init__(self, secrets: Optional[list[str]] = None) -> None:
        super().__init__()
        self.secrets = [s for s in (secrets or []) if s]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for secret in self.secrets:
            if secret and secret in message:
                message = message.replace(secret, mask_key(secret))
        record.msg = message
        record.args = ()
        return True


def setup_logging(verbose: bool = False, secrets: Optional[list[str]] = None) -> logging.Logger:
    logger = logging.getLogger("epb_monitor")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    handler.addFilter(RedactingFilter(secrets))
    logger.addHandler(handler)
    logger.propagate = False
    return logger
