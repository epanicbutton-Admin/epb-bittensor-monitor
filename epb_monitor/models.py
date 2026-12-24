"""Shared data models for chain snapshots, check results, and alerts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


SEVERITIES = ("info", "warning", "critical")
CHECK_NAMES = (
    "axon",
    "serving",
    "weights",
    "emissions",
    "deregistration",
    "missed_blocks",
    "http",
    "process",
)


@dataclass
class NeuronSnapshot:
    uid: int
    hotkey: str
    coldkey: str = ""
    serving: bool = False
    axon_ip: Optional[str] = None
    axon_port: Optional[int] = None
    last_update: int = 0
    emission: float = 0.0
    incentive: float = 0.0
    trust: float = 0.0
    consensus: float = 0.0
    rank: float = 0.0
    pruning_score: float = 0.0
    block_at_registration: int = 0
    validator_permit: bool = False
    dividends: float = 0.0
    stake: float = 0.0

    @property
    def axon_endpoint(self) -> Optional[str]:
        if self.axon_ip and self.axon_port:
            return f"{self.axon_ip}:{self.axon_port}"
        return None


@dataclass
class SubnetSnapshot:
    netuid: int
    block: int
    neurons: list[NeuronSnapshot] = field(default_factory=list)
    tempo: int = 360
    immunity_period: int = 4096
    activity_window_blocks: int = 5000
    owner_hotkey: str = ""
    max_uids: int = 256

    def neuron_by_uid(self, uid: int) -> Optional[NeuronSnapshot]:
        for neuron in self.neurons:
            if neuron.uid == uid:
                return neuron
        return None

    def neuron_by_hotkey(self, hotkey: str) -> Optional[NeuronSnapshot]:
        for neuron in self.neurons:
            if neuron.hotkey == hotkey:
                return neuron
        return None


@dataclass
class ProbeResult:
    ok: bool
    detail: str
    latency_ms: Optional[float] = None


@dataclass
class CheckResult:
    check: str
    target: str
    ok: bool
    severity: str
    message: str
    source: str
    netuid: Optional[int] = None
    uid: Optional[int] = None
    hotkey: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)
    skipped: bool = False
    skip_reason: str = ""

    @property
    def state_key(self) -> str:
        return f"{self.target}:{self.check}"


@dataclass
class AlertIntent:
    severity: str
    description: str
    location: str
    source: str
    check: str
    idempotency_key: str
    metadata: dict[str, Any]
    message_id: Optional[int] = None
    recovery: bool = False
    combined: bool = False


@dataclass
class SendResult:
    ok: bool
    status: Optional[int]
    fired: bool = False
    suppressed: bool = False
    idempotent_replay: bool = False
    dry_run: bool = False
    retryable: bool = False
    error: str = ""
    body: dict[str, Any] = field(default_factory=dict)
    attempts: int = 0
