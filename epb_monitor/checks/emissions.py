"""Emission, incentive, trust, and consensus drop detection."""

from __future__ import annotations

from statistics import mean
from typing import Iterable

from epb_monitor.checks.base import missing_neuron, neuron_result
from epb_monitor.config import TargetConfig, ThresholdConfig
from epb_monitor.models import CheckResult, NeuronSnapshot, SubnetSnapshot

METRICS = ("emission", "incentive", "trust", "consensus")


def _drop_percent(current: float, baseline: float) -> float:
    if baseline <= 0:
        return 0.0 if current <= 0 else 0.0
    return max(0.0, (baseline - current) / baseline * 100.0)


def check_emissions(
    target: TargetConfig,
    subnet: SubnetSnapshot,
    neuron: NeuronSnapshot | None,
    thresholds: ThresholdConfig,
    network: str,
    history: dict[str, list[float]] | None = None,
) -> CheckResult:
    if neuron is None:
        return missing_neuron(target, "emissions", network)
    history = history or {}
    values = {metric: float(getattr(neuron, metric)) for metric in METRICS}
    details: dict = {"values": values, "drops": {}}

    if neuron.emission <= 0:
        return neuron_result(
            target=target,
            check="emissions",
            neuron=neuron,
            ok=False,
            severity="critical",
            message=f"CRITICAL: {target.name} emission reached 0",
            details=details,
        )

    worst_metric = None
    worst_drop = 0.0
    for metric, current in values.items():
        samples = list(history.get(metric) or [])
        if len(samples) < 1:
            continue
        baseline = mean(samples)
        drop = _drop_percent(current, baseline)
        details["drops"][metric] = {"baseline": baseline, "current": current, "drop_percent": drop}
        if drop > worst_drop:
            worst_drop = drop
            worst_metric = metric

    if worst_metric and worst_drop >= thresholds.emission_drop_percent:
        return neuron_result(
            target=target,
            check="emissions",
            neuron=neuron,
            ok=False,
            severity="warning",
            message=(
                f"WARNING: {target.name} {worst_metric} dropped {worst_drop:.1f}% "
                f"versus recent average (threshold {thresholds.emission_drop_percent:.0f}%)"
            ),
            details=details,
        )
    return neuron_result(
        target=target,
        check="emissions",
        neuron=neuron,
        ok=True,
        severity="info",
        message=f"{target.name} emission {neuron.emission:.4f} within threshold",
        details=details,
    )


def append_history(
    history: dict[str, list[float]], neuron: NeuronSnapshot, keep: int
) -> dict[str, list[float]]:
    updated = {metric: list(history.get(metric) or []) for metric in METRICS}
    for metric in METRICS:
        updated[metric].append(float(getattr(neuron, metric)))
        if len(updated[metric]) > keep:
            updated[metric] = updated[metric][-keep:]
    return updated


def history_ready(history: dict[str, Iterable[float]], minimum: int = 1) -> bool:
    return any(len(list(history.get(metric) or [])) >= minimum for metric in METRICS)
