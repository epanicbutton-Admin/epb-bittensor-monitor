from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from epb_monitor.config import parse_config
from epb_monitor.mock_chain import MockChainProvider, default_demo_subnet


@pytest.fixture
def sample_config_dict(tmp_path: Path) -> dict:
    return {
        "network": "finney",
        "provider": "mock",
        "interval_seconds": 0,
        "state_path": str(tmp_path / "state.json"),
        "targets": [
            {
                "name": "miner-19-42",
                "netuid": 19,
                "uid": 42,
                "role": "miner",
                "checks": ["axon", "serving", "emissions", "deregistration"],
            },
            {
                "name": "validator-19-7",
                "netuid": 19,
                "uid": 7,
                "role": "validator",
                "checks": ["weights", "emissions"],
            },
        ],
        "epanicbutton": {
            "url": "https://stag.epanicbutton.com",
            "path": "/public/v1/alerts",
            "messages": {"critical": 102, "warning": 103, "info": 104},
            "max_retries": 2,
        },
        "alerts": {
            "consecutive": 3,
            "cooldown_minutes": {"warning": 30, "critical": 15, "info": 5},
            "notify_recovery": True,
            "rate_limit_per_minute": 10,
            "chain_failure_consecutive": 3,
        },
        "thresholds": {
            "axon_timeout_seconds": 1,
            "activity_window_blocks": 100,
            "emission_drop_percent": 30,
            "emission_history": 5,
            "deregistration_bottom_n": 2,
            "rank_drop_percent": 30,
        },
    }


@pytest.fixture
def app_config(sample_config_dict):
    return parse_config(sample_config_dict)


@pytest.fixture
def mock_chain():
    return MockChainProvider(subnet=default_demo_subnet(1100))


@pytest.fixture
def config_file(tmp_path: Path, sample_config_dict) -> Path:
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(sample_config_dict), encoding="utf-8")
    return path
