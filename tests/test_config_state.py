from __future__ import annotations

from pathlib import Path

import pytest

from epb_monitor.config import ConfigError, load_config, parse_config
from epb_monitor.idempotency import make_idempotency_key
from epb_monitor.state import MonitorState


def test_env_overrides(sample_config_dict, monkeypatch):
    monkeypatch.setenv("EPB_API_URL", "https://example.test")
    monkeypatch.setenv("BT_NETWORK", "test")
    cfg = parse_config(sample_config_dict)
    assert cfg.epanicbutton.url == "https://example.test"
    assert cfg.network == "test"


def test_target_requires_uid_or_hotkey():
    with pytest.raises(ConfigError):
        parse_config({"targets": [{"name": "x", "netuid": 1, "checks": ["axon"]}]})


def test_load_example_config():
    cfg = load_config(Path("config.example.yaml"))
    assert cfg.targets
    assert cfg.epanicbutton.url.startswith("https://")


def test_state_roundtrip(tmp_path: Path):
    path = tmp_path / "state.json"
    state = MonitorState(path)
    item = state.get("miner:axon")
    item.consecutive_failures = 2
    item.incident_start = 123
    state.save()
    loaded = MonitorState(path)
    assert loaded.get("miner:axon").consecutive_failures == 2
    assert loaded.get("miner:axon").incident_start == 123


def test_idempotency_key_length_and_stability():
    key1 = make_idempotency_key("finney", 19, "5" * 48, "deregistration", 1700000000)
    key2 = make_idempotency_key("finney", 19, "5" * 48, "deregistration", 1700000000)
    assert key1 == key2
    assert len(key1) <= 100
    other = make_idempotency_key("finney", 19, "5" * 48, "deregistration", 1700000001)
    assert other != key1


def test_cooldown_helper(tmp_path: Path):
    state = MonitorState(tmp_path / "s.json")
    item = state.get("a:axon")
    item.last_alert_at = 100.0
    assert state.in_cooldown("a:axon", 30, now=110)
    assert not state.in_cooldown("a:axon", 30, now=140)
