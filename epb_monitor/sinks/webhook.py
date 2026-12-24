"""Optional Discord/Telegram-style webhook sink for comparison only."""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from epb_monitor.config import WebhookConfig
from epb_monitor.models import AlertIntent

logger = logging.getLogger("epb_monitor")


class WebhookSink:
    def __init__(self, config: WebhookConfig, client: Optional[httpx.Client] = None) -> None:
        self.config = config
        self._client = client

    def send(self, intent: AlertIntent) -> bool:
        payload = {
            "content": f"[{intent.severity.upper()}] {intent.description}",
            "text": f"[{intent.severity.upper()}] {intent.description}",
            "severity": intent.severity,
            "source": intent.source,
            "check": intent.check,
        }
        try:
            client = self._client or httpx.Client(timeout=self.config.timeout_seconds)
            owns = self._client is None
            try:
                response = client.post(self.config.url, json=payload)
                ok = 200 <= response.status_code < 300
                if not ok:
                    logger.warning("webhook sink returned HTTP %s", response.status_code)
                return ok
            finally:
                if owns:
                    client.close()
        except httpx.HTTPError as exc:
            logger.warning("webhook sink failed: %s", exc)
            return False
