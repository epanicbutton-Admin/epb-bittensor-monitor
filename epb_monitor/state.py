"""Local JSON state: consecutive failures, cooldowns, incident ids, history."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class CheckState:
    consecutive_failures: int = 0
    alerting: bool = False
    incident_start: Optional[int] = None
    last_alert_at: Optional[float] = None
    last_severity: Optional[str] = None
    last_ok: Optional[bool] = None
    last_serving: Optional[bool] = None
    last_rank: Optional[float] = None
    history: dict[str, list[float]] = field(default_factory=dict)
    recovery_sent: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "consecutive_failures": self.consecutive_failures,
            "alerting": self.alerting,
            "incident_start": self.incident_start,
            "last_alert_at": self.last_alert_at,
            "last_severity": self.last_severity,
            "last_ok": self.last_ok,
            "last_serving": self.last_serving,
            "last_rank": self.last_rank,
            "history": self.history,
            "recovery_sent": self.recovery_sent,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CheckState":
        return cls(
            consecutive_failures=int(data.get("consecutive_failures") or 0),
            alerting=bool(data.get("alerting")),
            incident_start=data.get("incident_start"),
            last_alert_at=data.get("last_alert_at"),
            last_severity=data.get("last_severity"),
            last_ok=data.get("last_ok"),
            last_serving=data.get("last_serving"),
            last_rank=data.get("last_rank"),
            history=dict(data.get("history") or {}),
            recovery_sent=bool(data.get("recovery_sent")),
        )


class MonitorState:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.checks: dict[str, CheckState] = {}
        self.chain_failures: int = 0
        self.chain_alerting: bool = False
        self.chain_incident_start: Optional[int] = None
        self.sent_timestamps: list[float] = []
        self.load()

    def load(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self.checks = {
            key: CheckState.from_dict(value) for key, value in (data.get("checks") or {}).items()
        }
        self.chain_failures = int(data.get("chain_failures") or 0)
        self.chain_alerting = bool(data.get("chain_alerting"))
        self.chain_incident_start = data.get("chain_incident_start")
        self.sent_timestamps = [float(x) for x in (data.get("sent_timestamps") or [])]

    def save(self) -> None:
        payload = {
            "checks": {key: value.to_dict() for key, value in self.checks.items()},
            "chain_failures": self.chain_failures,
            "chain_alerting": self.chain_alerting,
            "chain_incident_start": self.chain_incident_start,
            "sent_timestamps": self.sent_timestamps[-50:],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, key: str) -> CheckState:
        if key not in self.checks:
            self.checks[key] = CheckState()
        return self.checks[key]

    def record_send(self, now: Optional[float] = None) -> None:
        self.sent_timestamps.append(now if now is not None else time.time())

    def sends_in_last_minute(self, now: Optional[float] = None) -> int:
        current = now if now is not None else time.time()
        self.sent_timestamps = [ts for ts in self.sent_timestamps if current - ts < 60]
        return len(self.sent_timestamps)

    def in_cooldown(self, key: str, cooldown_seconds: float, now: Optional[float] = None) -> bool:
        state = self.get(key)
        if state.last_alert_at is None:
            return False
        current = now if now is not None else time.time()
        return (current - state.last_alert_at) < cooldown_seconds
