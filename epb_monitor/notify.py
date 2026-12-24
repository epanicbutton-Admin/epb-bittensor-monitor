"""ePanicButton Public API client matching POST /public/v1/alerts."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import httpx

from epb_monitor.config import DEFAULT_API_PATH, DEFAULT_API_URL, EPanicButtonConfig
from epb_monitor.logging_utils import mask_key
from epb_monitor.models import AlertIntent, SendResult

logger = logging.getLogger("epb_monitor")

KEY_HEADER = "X-EPB-Api-Key"
IDEMPOTENCY_HEADER = "Idempotency-Key"
SUCCESS_STATUSES = {200, 202}
NO_RETRY_STATUSES = {400, 401, 403, 404, 413, 415, 422}
RETRY_STATUSES = {409, 429, 500, 502, 503, 504}

STATUS_HELP = {
    200: "OK - cool-down suppressed the repeat, or an Idempotency-Key replay.",
    202: "Accepted - alert fired and handed to delivery.",
    400: "Bad request - input not valid.",
    401: "Unauthorized - missing, malformed, unknown or revoked API key.",
    403: "Forbidden - Public API off, or Message not allowed for this key.",
    404: "Not found - wrong path.",
    409: "Conflict - a request with this Idempotency-Key is still being processed.",
    413: "Payload too large.",
    415: "Unsupported media type.",
    422: "Unprocessable - the Message has no receivers on any channel.",
    429: "Too many requests - rate limit.",
    500: "Server error - safe to retry.",
    502: "Delivery failed - alert recorded but no channel delivered it.",
}


def resolve_alerts_url(base: str, path: Optional[str] = None) -> str:
    base = (base or DEFAULT_API_URL).strip().rstrip("/")
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("EPB API URL must start with http:// or https://")
    endpoint = path or DEFAULT_API_PATH
    if parts.path.lower().endswith("/public/v1/alerts") or parts.path.lower().endswith(
        "/api/public/v1/alerts"
    ):
        return base
    if not endpoint.startswith("/"):
        endpoint = "/" + endpoint
    return base + endpoint.rstrip("/")


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


class EPanicButtonClient:
    def __init__(
        self,
        config: EPanicButtonConfig,
        api_key: str = "",
        dry_run: bool = False,
        client: Optional[httpx.Client] = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.api_key = api_key
        self.dry_run = dry_run
        self._client = client
        self._owns_client = client is None
        self._sleeper = sleeper
        self.url = resolve_alerts_url(config.url, config.path)

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.config.timeout_seconds)
        return self._client

    def build_body(self, intent: AlertIntent) -> dict[str, Any]:
        body: dict[str, Any] = {
            "description": truncate(intent.description, 500),
            "location": truncate(intent.location, 250),
            "metadata": intent.metadata,
        }
        message_id = intent.message_id
        if message_id is None:
            message_id = self.config.message_id_for(intent.severity)
        if message_id is not None:
            body["messageId"] = int(message_id)
        return body

    def build_headers(self, intent: AlertIntent) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            KEY_HEADER: self.api_key,
        }
        if intent.idempotency_key:
            headers[IDEMPOTENCY_HEADER] = intent.idempotency_key[:100]
        return headers

    def send(self, intent: AlertIntent) -> SendResult:
        body = self.build_body(intent)
        headers = self.build_headers(intent)
        if self.dry_run:
            logger.info(
                "dry-run POST %s severity=%s source=%s idempotency=%s body=%s",
                self.url,
                intent.severity,
                intent.source,
                intent.idempotency_key,
                json.dumps(body, ensure_ascii=False),
            )
            return SendResult(ok=True, status=None, dry_run=True, body=body, attempts=0)

        if not self.api_key:
            return SendResult(
                ok=False,
                status=None,
                error="API key required via EPB_API_KEY or api_key_file (or use --dry-run)",
            )

        attempts = 0
        last_error = ""
        max_attempts = max(1, self.config.max_retries + 1)
        while attempts < max_attempts:
            attempts += 1
            try:
                response = self._http().post(self.url, headers=headers, json=body)
            except httpx.HTTPError as exc:
                last_error = f"could not reach {self.url}: {exc}"
                logger.warning("alert send failed (attempt %s): %s", attempts, last_error)
                if attempts < max_attempts:
                    self._sleeper(min(2 ** (attempts - 1), 8))
                    continue
                return SendResult(ok=False, status=None, retryable=True, error=last_error, attempts=attempts)

            parsed = _parse_body(response)
            result = self._interpret(response.status_code, parsed, attempts)
            if result.ok or not result.retryable or attempts >= max_attempts:
                if not result.ok:
                    logger.error(
                        "alert rejected status=%s key=%s detail=%s",
                        result.status,
                        mask_key(self.api_key),
                        result.error or STATUS_HELP.get(result.status or 0, ""),
                    )
                else:
                    logger.info(
                        "alert status=%s fired=%s suppressed=%s replay=%s source=%s",
                        result.status,
                        result.fired,
                        result.suppressed,
                        result.idempotent_replay,
                        intent.source,
                    )
                return result

            delay = _retry_delay(response, attempts)
            logger.warning(
                "retrying alert status=%s after %.1fs (attempt %s/%s)",
                response.status_code,
                delay,
                attempts,
                max_attempts,
            )
            self._sleeper(delay)

        return SendResult(ok=False, status=None, error=last_error or "retries exhausted", attempts=attempts)

    def _interpret(self, status: int, body: dict[str, Any], attempts: int) -> SendResult:
        suppressed = bool(body.get("suppressed"))
        replay = bool(body.get("idempotentReplay") or body.get("idempotent_replay"))
        if status == 202:
            return SendResult(ok=True, status=status, fired=True, body=body, attempts=attempts)
        if status == 200:
            return SendResult(
                ok=True,
                status=status,
                fired=False,
                suppressed=suppressed or not replay,
                idempotent_replay=replay,
                body=body,
                attempts=attempts,
            )
        retryable = status in RETRY_STATUSES
        error = body.get("error") or body.get("message") or STATUS_HELP.get(status, f"HTTP {status}")
        if isinstance(body.get("fields"), dict):
            error = f"{error}: {body['fields']}"
        return SendResult(
            ok=False,
            status=status,
            retryable=retryable and status not in NO_RETRY_STATUSES,
            error=str(error),
            body=body,
            attempts=attempts,
        )


def _parse_body(response: httpx.Response) -> dict[str, Any]:
    if not response.content:
        return {}
    try:
        data = response.json()
    except ValueError:
        return {"raw": response.text}
    return data if isinstance(data, dict) else {"raw": data}


def _retry_delay(response: httpx.Response, attempts: int) -> float:
    if response.status_code == 429:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                return max(0.0, float(raw))
            except ValueError:
                pass
        return 1.0
    return float(min(2 ** (attempts - 1), 8))
