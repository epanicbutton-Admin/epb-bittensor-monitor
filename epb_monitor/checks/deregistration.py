"""Deregistration risk and rank alerts."""

from __future__ import annotations

from epb_monitor.checks.base import missing_neuron, neuron_result
from epb_monitor.config import TargetConfig, ThresholdConfig
from epb_monitor.models import CheckResult, NeuronSnapshot, SubnetSnapshot


def is_immune(neuron: NeuronSnapshot, subnet: SubnetSnapshot) -> bool:
    if subnet.owner_hotkey and neuron.hotkey == subnet.owner_hotkey:
        return True
    age = subnet.block - neuron.block_at_registration
    return age < subnet.immunity_period


def check_deregistration(
    target: TargetConfig,
    subnet: SubnetSnapshot,
    neuron: NeuronSnapshot | None,
    thresholds: ThresholdConfig,
    network: str,
    previous_rank: float | None = None,
) -> CheckResult:
    if neuron is None:
        result = missing_neuron(target, "deregistration", network)
        result.message = (
            f"CRITICAL: {target.name} UID lost or hotkey no longer registered on netuid {target.netuid}"
        )
        return result

    immune = is_immune(neuron, subnet)
    ranked = sorted(subnet.neurons, key=lambda n: (n.pruning_score, n.block_at_registration, n.uid))
    position = next((i for i, n in enumerate(ranked) if n.uid == neuron.uid), len(ranked) - 1)
    bottom_n = max(1, thresholds.deregistration_bottom_n)
    in_bottom = position < bottom_n
    details = {
        "pruning_score": neuron.pruning_score,
        "rank": neuron.rank,
        "position_from_bottom": position,
        "bottom_n": bottom_n,
        "immune": immune,
        "previous_rank": previous_rank,
        "registered": True,
    }

    if previous_rank is not None and previous_rank > 0:
        drop = (previous_rank - neuron.rank) / previous_rank * 100.0
        details["rank_drop_percent"] = drop
        if drop >= thresholds.rank_drop_percent:
            return neuron_result(
                target=target,
                check="deregistration",
                neuron=neuron,
                ok=False,
                severity="warning",
                message=(
                    f"WARNING: {target.name} rank fell {drop:.1f}% "
                    f"(threshold {thresholds.rank_drop_percent:.0f}%)"
                ),
                details=details,
            )

    if in_bottom and not immune:
        return neuron_result(
            target=target,
            check="deregistration",
            neuron=neuron,
            ok=False,
            severity="warning",
            message=(
                f"WARNING: {target.name} is among the lowest {bottom_n} pruning scores "
                f"and is not immune (score {neuron.pruning_score:.4f})"
            ),
            details=details,
        )

    return neuron_result(
        target=target,
        check="deregistration",
        neuron=neuron,
        ok=True,
        severity="info",
        message=f"{target.name} deregistration risk is low",
        details=details,
    )
