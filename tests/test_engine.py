from __future__ import annotations

import httpx

from epb_monitor.config import parse_config
from epb_monitor.engine import MonitorEngine
from epb_monitor.mock_chain import MockChainProvider, default_demo_subnet
from epb_monitor.notify import EPanicButtonClient
from epb_monitor.state import MonitorState


class RecordingClient(EPanicButtonClient):
    def __init__(self, config):
        super().__init__(config, api_key="epb_test", dry_run=True)
        self.sent = []

    def send(self, intent):
        self.sent.append(intent)
        return super().send(intent)


def _engine(app_config, chain, tmp_path):
    client = RecordingClient(app_config.epanicbutton)
    state = MonitorState(tmp_path / "state.json")
    engine = MonitorEngine(app_config, chain, client, state=state, clock=lambda: 1_700_000_000.0)
    return engine, client, state


def test_consecutive_failures_required_before_alert(app_config, tmp_path):
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    engine, client, _state = _engine(app_config, chain, tmp_path)
    engine.run_cycle(1)
    engine.run_cycle(2)
    assert client.sent == []
    engine.run_cycle(3)
    axon_alerts = [a for a in client.sent if a.check == "axon"]
    assert len(axon_alerts) == 1
    assert axon_alerts[0].source == "miner-19-42:axon"
    assert axon_alerts[0].idempotency_key.startswith("btm-finney-19-")


def test_idempotency_key_stable_across_retries(app_config, tmp_path):
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    app_config.alerts.cooldown_minutes["critical"] = 0
    engine, client, _state = _engine(app_config, chain, tmp_path)
    for i in range(1, 5):
        engine.run_cycle(i)
    keys = [a.idempotency_key for a in client.sent if a.check == "axon"]
    assert len(keys) >= 2
    assert len(set(keys)) == 1


def test_cooldown_suppresses_repeats(app_config, tmp_path):
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    engine, client, _state = _engine(app_config, chain, tmp_path)
    for i in range(1, 6):
        engine.run_cycle(i)
    axon_alerts = [a for a in client.sent if a.check == "axon" and not a.recovery]
    assert len(axon_alerts) == 1


def test_recovery_alert_sent_once(app_config, tmp_path):
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    engine, client, _state = _engine(app_config, chain, tmp_path)
    for i in range(1, 4):
        engine.run_cycle(i)
    chain.unreachable_axons.clear()
    engine.run_cycle(4)
    recoveries = [a for a in client.sent if a.recovery and a.check == "axon"]
    assert len(recoveries) == 1
    engine.run_cycle(5)
    recoveries = [a for a in client.sent if a.recovery and a.check == "axon"]
    assert len(recoveries) == 1


def test_chain_failure_is_not_reported_as_node_failure(app_config, tmp_path):
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.fail_reads = True
    engine, client, _state = _engine(app_config, chain, tmp_path)
    engine.run_cycle(1)
    engine.run_cycle(2)
    assert client.sent == []
    report = engine.run_cycle(3)
    assert report.chain_error
    assert all(r.skipped or r.check in {"http", "process"} for r in report.results)
    assert any(a.check == "chain" for a in client.sent)
    assert not any(a.check == "axon" for a in client.sent)


def test_distinct_source_per_neuron_and_check(app_config, tmp_path):
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    chain.set_neuron(19, 42, serving=False, emission=0.0)
    engine, client, _state = _engine(app_config, chain, tmp_path)
    for i in range(1, 4):
        engine.run_cycle(i)
    sources = {a.source for a in client.sent}
    assert "miner-19-42:axon" in sources
    assert "miner-19-42:serving" in sources
    assert "miner-19-42:emissions" in sources


def test_rate_budget_combines_overflow(sample_config_dict, tmp_path):
    sample_config_dict["alerts"]["consecutive"] = 1
    sample_config_dict["alerts"]["rate_limit_per_minute"] = 2
    sample_config_dict["http_checks"] = []
    cfg = parse_config(sample_config_dict)
    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    chain.set_neuron(19, 42, serving=False, emission=0.0, pruning_score=0.0, rank=0.0)
    chain.set_neuron(19, 7, last_update=1, emission=0.0)
    client = RecordingClient(cfg.epanicbutton)
    engine = MonitorEngine(cfg, chain, client, state=MonitorState(tmp_path / "s.json"), clock=lambda: 50.0)
    report = engine.run_cycle(1)
    assert any(a.combined for a in report.alerts)
    assert len(client.sent) <= 2


def test_live_client_records_202(app_config, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={"fired": True})

    chain = MockChainProvider(subnet=default_demo_subnet())
    chain.unreachable_axons.add(("127.0.0.1", 8091))
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = EPanicButtonClient(app_config.epanicbutton, api_key="epb_x", client=http, sleeper=lambda s: None)
    engine = MonitorEngine(app_config, chain, client, state=MonitorState(tmp_path / "s.json"))
    for i in range(3):
        report = engine.run_cycle(i)
    assert any(r.fired for r in report.send_results)
