"""Deterministic Idempotency-Key helpers."""

from __future__ import annotations

import hashlib
import re

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _short_identity(identity: str) -> str:
    cleaned = _SAFE.sub("", identity) or "unknown"
    if len(cleaned) <= 24:
        return cleaned
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
    return f"{cleaned[:8]}{digest}"


def make_idempotency_key(
    network: str,
    netuid: int | str | None,
    identity: str,
    check: str,
    incident_start: int,
) -> str:
    net = "na" if netuid is None else str(netuid)
    raw = f"btm-{network}-{net}-{_short_identity(identity)}-{check}-{incident_start}"
    if len(raw) <= 100:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    compact = f"btm-{network}-{net}-{check}-{incident_start}-{digest}"
    return compact[:100]
