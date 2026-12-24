"""Axon / endpoint reachability."""

from __future__ import annotations

from epb_monitor.chain import ChainProvider
from epb_monitor.checks.base import missing_neuron, neuron_result
from epb_monitor.config import TargetConfig, ThresholdConfig
from epb_monitor.models import CheckResult, NeuronSnapshot, SubnetSnapshot


def check_axon(
    provider: ChainProvider,
    target: TargetConfig,
    subnet: SubnetSnapshot,
    neuron: NeuronSnapshot | None,
    thresholds: ThresholdConfig,
    network: str,
) -> CheckResult:
    if neuron is None:
        return missing_neuron(target, "axon", network)
    endpoint = neuron.axon_endpoint
    if not endpoint or not neuron.axon_ip or not neuron.axon_port:
        return neuron_result(
            target=target,
            check="axon",
            neuron=neuron,
            ok=False,
            severity="critical",
            message=f"CRITICAL: axon for {target.name} is missing on the metagraph",
            details={"axon": None},
        )
    probe = provider.probe_axon(neuron.axon_ip, neuron.axon_port, thresholds.axon_timeout_seconds)
    if probe.ok:
        return neuron_result(
            target=target,
            check="axon",
            neuron=neuron,
            ok=True,
            severity="info",
            message=f"axon {endpoint} reachable",
            details={"axon": endpoint, "latency_ms": probe.latency_ms, "detail": probe.detail},
        )
    return neuron_result(
        target=target,
        check="axon",
        neuron=neuron,
        ok=False,
        severity="critical",
        message=f"CRITICAL: axon {endpoint} not responding ({probe.detail})",
        details={"axon": endpoint, "detail": probe.detail},
    )
