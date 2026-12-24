from __future__ import annotations

from pathlib import Path

import httpx

from epb_monitor.checks.axon import check_axon
from epb_monitor.checks.deregistration import check_deregistration
from epb_monitor.checks.emissions import check_emissions
from epb_monitor.checks.http_health import check_http
from epb_monitor.checks.missed_blocks import check_missed_blocks
from epb_monitor.checks.process import check_process
from epb_monitor.checks.serving import check_serving
from epb_monitor.checks.weights import check_weights
from epb_monitor.config import HttpCheckConfig, ProcessCheckConfig, TargetConfig, ThresholdConfig
from epb_monitor.mock_chain import MockChainProvider, default_demo_subnet


def _miner() -> TargetConfig:
    return TargetConfig(name="miner-19-42", netuid=19, uid=42, role="miner", checks=["axon"])


def _validator() -> TargetConfig:
    return TargetConfig(name="validator-19-7", netuid=19, uid=7, role="validator", checks=["weights"])


def test_axon_ok_and_unreachable():
    chain = MockChainProvider(subnet=default_demo_subnet())
    subnet = chain.get_subnet(19)
    neuron = subnet.neuron_by_uid(42)
    thresholds = ThresholdConfig(axon_timeout_seconds=1)
    ok = check_axon(chain, _miner(), subnet, neuron, thresholds, "finney")
    assert ok.ok
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    bad = check_axon(chain, _miner(), subnet, neuron, thresholds, "finney")
    assert not bad.ok and bad.severity == "critical"
    assert bad.source == "miner-19-42:axon"


def test_axon_missing_endpoint():
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.set_neuron(19, 42, axon_ip=None, axon_port=None)
    subnet = chain.get_subnet(19)
    result = check_axon(chain, _miner(), subnet, subnet.neuron_by_uid(42), ThresholdConfig(), "finney")
    assert not result.ok
    assert "missing" in result.message


def test_serving_drop():
    chain = MockChainProvider(subnet=default_demo_subnet())
    subnet = chain.get_subnet(19)
    neuron = subnet.neuron_by_uid(42)
    healthy = check_serving(_miner(), subnet, neuron, "finney", previous_serving=True)
    assert healthy.ok
    chain.set_neuron(19, 42, serving=False)
    subnet = chain.get_subnet(19)
    dropped = check_serving(_miner(), subnet, subnet.neuron_by_uid(42), "finney", previous_serving=True)
    assert not dropped.ok and dropped.severity == "warning"
    assert "true to false" in dropped.message


def test_weights_stale_warning_and_critical():
    chain = MockChainProvider(subnet=default_demo_subnet(1100))
    thresholds = ThresholdConfig(activity_window_blocks=100)
    chain.set_neuron(19, 7, last_update=1080)
    subnet = chain.get_subnet(19)
    ok = check_weights(_validator(), subnet, subnet.neuron_by_uid(7), thresholds, "finney")
    assert ok.ok
    chain.set_neuron(19, 7, last_update=1040)
    chain.block = 1100
    subnet = chain.get_subnet(19)
    warn = check_weights(_validator(), subnet, subnet.neuron_by_uid(7), thresholds, "finney")
    assert not warn.ok and warn.severity == "warning"
    chain.set_neuron(19, 7, last_update=990)
    subnet = chain.get_subnet(19)
    crit = check_weights(_validator(), subnet, subnet.neuron_by_uid(7), thresholds, "finney")
    assert not crit.ok and crit.severity == "critical"


def test_emissions_drop_and_zero():
    chain = MockChainProvider(subnet=default_demo_subnet())
    subnet = chain.get_subnet(19)
    neuron = subnet.neuron_by_uid(42)
    history = {"emission": [1.0, 1.0, 1.0], "incentive": [0.5], "trust": [0.8], "consensus": [0.7]}
    thresholds = ThresholdConfig(emission_drop_percent=30)
    chain.set_neuron(19, 42, incentive=0.2)
    subnet = chain.get_subnet(19)
    dropped = check_emissions(_miner(), subnet, subnet.neuron_by_uid(42), thresholds, "finney", history)
    assert not dropped.ok and dropped.severity == "warning"
    chain.set_neuron(19, 42, emission=0.0)
    subnet = chain.get_subnet(19)
    zero = check_emissions(_miner(), subnet, subnet.neuron_by_uid(42), thresholds, "finney", history)
    assert not zero.ok and zero.severity == "critical"


def test_deregistration_bottom_and_missing_uid():
    chain = MockChainProvider(subnet=default_demo_subnet(1100))
    thresholds = ThresholdConfig(deregistration_bottom_n=2, rank_drop_percent=30)
    subnet = chain.get_subnet(19)
    miner = subnet.neuron_by_uid(42)
    ok = check_deregistration(_miner(), subnet, miner, thresholds, "finney")
    assert ok.ok
    chain.set_neuron(19, 42, pruning_score=0.001, rank=0.01, block_at_registration=1)
    subnet = chain.get_subnet(19)
    risk = check_deregistration(_miner(), subnet, subnet.neuron_by_uid(42), thresholds, "finney")
    assert not risk.ok and risk.severity == "warning"
    missing = check_deregistration(_miner(), subnet, None, thresholds, "finney")
    assert not missing.ok and missing.severity == "critical"


def test_rank_drop():
    chain = MockChainProvider(subnet=default_demo_subnet())
    subnet = chain.get_subnet(19)
    chain.set_neuron(19, 42, rank=0.2)
    subnet = chain.get_subnet(19)
    result = check_deregistration(
        _miner(), subnet, subnet.neuron_by_uid(42), ThresholdConfig(rank_drop_percent=30), "finney", previous_rank=0.6
    )
    assert not result.ok
    assert "rank fell" in result.message


def test_missed_blocks():
    ok = check_missed_blocks(name="local", chain_head=100, local_head=95, max_lag=10, network="finney")
    assert ok.ok
    bad = check_missed_blocks(name="local", chain_head=100, local_head=80, max_lag=10, network="finney")
    assert not bad.ok and bad.severity == "warning"


def test_http_check_success_and_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(503, json={"ok": False})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    good = check_http(HttpCheckConfig(name="ok", url="https://example.test/ok"), client=client)
    bad = check_http(HttpCheckConfig(name="bad", url="https://example.test/down"), client=client)
    assert good.ok
    assert not bad.ok and bad.severity == "warning"


def test_http_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = check_http(HttpCheckConfig(name="slow", url="https://example.test/slow"), client=client)
    assert not result.ok
    assert "timed out" in result.message


def test_process_check_pid_file(tmp_path: Path):
    pid_file = tmp_path / "miner.pid"
    pid_file.write_text(str(Path("/proc/1").name and 1), encoding="utf-8")
    # PID 1 exists on Linux.
    running = check_process(ProcessCheckConfig(name="init", pid_file=str(pid_file)))
    assert running.ok
    missing = check_process(ProcessCheckConfig(name="gone", pattern="epb-definitely-not-running-xyz"))
    assert not missing.ok and missing.severity == "critical"
