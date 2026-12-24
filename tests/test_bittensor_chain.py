from __future__ import annotations

from types import SimpleNamespace

from epb_monitor.bittensor_chain import BittensorChainProvider
from epb_monitor.chain import parse_axon


class FakeV11Neuron:
    def __init__(self, uid, hotkey, **kwargs):
        self.uid = uid
        self.hotkey = hotkey
        self.coldkey = "ck"
        self.active = kwargs.get("active", True)
        self.axon = kwargs.get("axon", "10.0.0.8:8091")
        self.last_update = kwargs.get("last_update", 100)
        self.emission = kwargs.get("emission", 1.2)
        self.incentive = 0.4
        self.trust = 0.5
        self.consensus = 0.6
        self.rank = 0.7
        self.pruning_score = kwargs.get("pruning_score", 0.7)
        self.block_at_registration = 10
        self.validator_permit = kwargs.get("validator_permit", False)
        self.dividends = 0.0
        self.total_stake = 12.0


class FakeMetagraph:
    def __init__(self, neurons):
        self._neurons = neurons
        self.tempo = 360
        self.owner_hotkey = neurons[0].hotkey

    def __iter__(self):
        return iter(self._neurons)


class FakeClient:
    def __init__(self):
        self.block = 200
        neurons = [
            FakeV11Neuron(0, "owner", pruning_score=0.9),
            FakeV11Neuron(42, "miner", axon="10.0.0.8:8091"),
        ]
        self.subnets = SimpleNamespace(metagraph=lambda netuid: FakeMetagraph(neurons))
        self.hyperparameters = SimpleNamespace(
            immunity_period=lambda netuid: 100,
            activity_cutoff=lambda netuid: 80,
        )


def test_parse_axon():
    assert parse_axon("1.2.3.4:8091") == ("1.2.3.4", 8091)
    assert parse_axon(None) == (None, None)
    assert parse_axon("0.0.0.0:0") == (None, None)


def test_v11_adapter_reads_metagraph():
    provider = BittensorChainProvider(network="finney", client=FakeClient())
    subnet = provider.get_subnet(19)
    miner = subnet.neuron_by_uid(42)
    assert miner is not None
    assert miner.serving is True
    assert miner.axon_endpoint == "10.0.0.8:8091"
    assert subnet.immunity_period == 100
    assert subnet.activity_window_blocks == 80
    assert provider.get_block() == 200


def test_missing_sdk_message(monkeypatch):
    provider = BittensorChainProvider(network="test")

    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "bittensor":
            raise ImportError("no sdk")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    try:
        provider.get_block()
        assert False, "expected ChainError"
    except Exception as exc:
        assert "bittensor SDK is not installed" in str(exc)
