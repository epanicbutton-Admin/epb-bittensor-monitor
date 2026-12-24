"""Serving status on the metagraph."""

from __future__ import annotations

from epb_monitor.checks.base import missing_neuron, neuron_result
from epb_monitor.config import TargetConfig
from epb_monitor.models import CheckResult, NeuronSnapshot, SubnetSnapshot


def check_serving(
    target: TargetConfig,
    subnet: SubnetSnapshot,
    neuron: NeuronSnapshot | None,
    network: str,
    previous_serving: bool | None = None,
) -> CheckResult:
    if neuron is None:
        return missing_neuron(target, "serving", network)
    if neuron.serving:
        return neuron_result(
            target=target,
            check="serving",
            neuron=neuron,
            ok=True,
            severity="info",
            message=f"{target.name} is serving",
            details={"serving": True, "previous_serving": previous_serving},
        )
    dropped = previous_serving is True
    message = (
        f"WARNING: {target.name} serving went from true to false"
        if dropped
        else f"WARNING: {target.name} is not marked as serving"
    )
    return neuron_result(
        target=target,
        check="serving",
        neuron=neuron,
        ok=False,
        severity="warning",
        message=message,
        details={"serving": False, "previous_serving": previous_serving},
    )
