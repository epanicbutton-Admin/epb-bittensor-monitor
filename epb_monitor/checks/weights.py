"""Stale validator weight updates."""

from __future__ import annotations

from epb_monitor.checks.base import missing_neuron, neuron_result
from epb_monitor.config import TargetConfig, ThresholdConfig
from epb_monitor.models import CheckResult, NeuronSnapshot, SubnetSnapshot


def check_weights(
    target: TargetConfig,
    subnet: SubnetSnapshot,
    neuron: NeuronSnapshot | None,
    thresholds: ThresholdConfig,
    network: str,
) -> CheckResult:
    if neuron is None:
        return missing_neuron(target, "weights", network)
    window = subnet.activity_window_blocks or thresholds.activity_window_blocks
    warning_blocks = thresholds.weights_warning_blocks or max(1, window // 2)
    critical_blocks = thresholds.weights_critical_blocks or window
    stale = max(0, subnet.block - neuron.last_update)
    details = {
        "last_update": neuron.last_update,
        "block": subnet.block,
        "blocks_since_update": stale,
        "warning_blocks": warning_blocks,
        "critical_blocks": critical_blocks,
        "validator_permit": neuron.validator_permit,
    }
    if stale >= critical_blocks:
        return neuron_result(
            target=target,
            check="weights",
            neuron=neuron,
            ok=False,
            severity="critical",
            message=(
                f"CRITICAL: {target.name} has not updated weights for {stale} blocks "
                f"(limit {critical_blocks})"
            ),
            details=details,
        )
    if stale >= warning_blocks:
        return neuron_result(
            target=target,
            check="weights",
            neuron=neuron,
            ok=False,
            severity="warning",
            message=(
                f"WARNING: {target.name} weights are stale ({stale} blocks since last update, "
                f"warning at {warning_blocks})"
            ),
            details=details,
        )
    return neuron_result(
        target=target,
        check="weights",
        neuron=neuron,
        ok=True,
        severity="info",
        message=f"{target.name} weights updated {stale} blocks ago",
        details=details,
    )
