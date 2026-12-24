"""Helpers shared by checks."""

from __future__ import annotations

from typing import Optional

from epb_monitor.config import TargetConfig
from epb_monitor.models import CheckResult, NeuronSnapshot


def source_for(target: str, check: str) -> str:
    return f"{target}:{check}"


def location_for(network: str, netuid: Optional[int], uid: Optional[int], hotkey: Optional[str] = None) -> str:
    parts = [network]
    if netuid is not None:
        parts.append(f"netuid {netuid}")
    if uid is not None:
        parts.append(f"uid {uid}")
    elif hotkey:
        parts.append(hotkey[:12])
    return " ".join(parts)


def missing_neuron(target: TargetConfig, check: str, network: str) -> CheckResult:
    identity = target.hotkey or (str(target.uid) if target.uid is not None else "?")
    return CheckResult(
        check=check,
        target=target.name,
        ok=False,
        severity="critical",
        message=f"CRITICAL: {target.name} ({identity}) is not registered on netuid {target.netuid}",
        source=source_for(target.name, check),
        netuid=target.netuid,
        uid=target.uid,
        hotkey=target.hotkey,
        details={"registered": False, "network": network},
    )


def neuron_result(
    *,
    target: TargetConfig,
    check: str,
    neuron: NeuronSnapshot,
    ok: bool,
    severity: str,
    message: str,
    details: Optional[dict] = None,
) -> CheckResult:
    return CheckResult(
        check=check,
        target=target.name,
        ok=ok,
        severity=severity if not ok else "info",
        message=message,
        source=source_for(target.name, check),
        netuid=target.netuid,
        uid=neuron.uid,
        hotkey=neuron.hotkey,
        details=details or {},
    )
