"""Generic HTTP health check."""

from __future__ import annotations

from typing import Optional

import httpx

from epb_monitor.checks.base import source_for
from epb_monitor.config import HttpCheckConfig
from epb_monitor.models import CheckResult


def check_http(
    spec: HttpCheckConfig,
    client: Optional[httpx.Client] = None,
) -> CheckResult:
    owns = client is None
    http = client or httpx.Client(timeout=spec.timeout_seconds, follow_redirects=True)
    try:
        response = http.get(spec.url)
        ok = spec.expected_status[0] <= response.status_code <= spec.expected_status[1]
        if ok:
            return CheckResult(
                check="http",
                target=spec.name,
                ok=True,
                severity="info",
                message=f"{spec.name} HTTP {response.status_code}",
                source=source_for(spec.name, "http"),
                details={"url": spec.url, "status": response.status_code},
            )
        return CheckResult(
            check="http",
            target=spec.name,
            ok=False,
            severity="warning",
            message=f"WARNING: {spec.name} returned HTTP {response.status_code}",
            source=source_for(spec.name, "http"),
            details={"url": spec.url, "status": response.status_code},
        )
    except httpx.TimeoutException:
        return CheckResult(
            check="http",
            target=spec.name,
            ok=False,
            severity="warning",
            message=f"WARNING: {spec.name} timed out",
            source=source_for(spec.name, "http"),
            details={"url": spec.url, "error": "timeout"},
        )
    except httpx.HTTPError as exc:
        return CheckResult(
            check="http",
            target=spec.name,
            ok=False,
            severity="warning",
            message=f"WARNING: {spec.name} HTTP error: {exc}",
            source=source_for(spec.name, "http"),
            details={"url": spec.url, "error": str(exc)},
        )
    finally:
        if owns:
            http.close()
