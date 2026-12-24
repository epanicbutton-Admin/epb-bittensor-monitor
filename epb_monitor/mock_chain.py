"""In-memory chain used by tests and --demo mode."""

from __future__ import annotations

from copy import deepcopy
from typing import Optional

from epb_monitor.chain import resolve_neuron, tcp_probe
from epb_monitor.models import NeuronSnapshot, ProbeResult, SubnetSnapshot


def _neuron(
    uid: int,
    hotkey: str,
    *,
    serving: bool = True,
    axon_ip: Optional[str] = "127.0.0.1",
    axon_port: Optional[int] = 8091,
    last_update: int = 1000,
    emission: float = 1.0,
    incentive: float = 0.5,
    trust: float = 0.8,
    consensus: float = 0.7,
    rank: float = 0.6,
    pruning_score: float = 0.6,
    block_at_registration: int = 1,
    validator_permit: bool = False,
) -> NeuronSnapshot:
    return NeuronSnapshot(
        uid=uid,
        hotkey=hotkey,
        coldkey=f"cold-{hotkey}",
        serving=serving,
        axon_ip=axon_ip,
        axon_port=axon_port,
        last_update=last_update,
        emission=emission,
        incentive=incentive,
        trust=trust,
        consensus=consensus,
        rank=rank,
        pruning_score=pruning_score,
        block_at_registration=block_at_registration,
        validator_permit=validator_permit,
        stake=1000.0 if validator_permit else 10.0,
    )


def default_demo_subnet(block: int = 1100) -> SubnetSnapshot:
    neurons = [
        _neuron(0, "5OwnerHotkey000000000000000000000000000000000", pruning_score=0.99, emission=2.0),
        _neuron(7, "5ValidatorHotkey0000000000000000000000000000", last_update=block, validator_permit=True, pruning_score=0.9, emission=1.5, incentive=0.1),
        _neuron(42, "5MinerHotkey00000000000000000000000000000000", last_update=block - 5, pruning_score=0.55, emission=1.0),
        _neuron(50, "5LowRankHotkey000000000000000000000000000000", pruning_score=0.05, emission=0.05, incentive=0.01, rank=0.02),
        _neuron(51, "5LowRankHotkey111111111111111111111111111111", pruning_score=0.04, emission=0.04, incentive=0.01, rank=0.01),
    ]
    # Fill a few more healthy neurons so ranking is meaningful.
    for uid in range(1, 7):
        neurons.append(_neuron(uid, f"5FillerHotkey{uid:040d}", pruning_score=0.4 + uid * 0.01, emission=0.4))
    neurons.sort(key=lambda n: n.uid)
    return SubnetSnapshot(
        netuid=19,
        block=block,
        neurons=neurons,
        tempo=360,
        immunity_period=50,
        activity_window_blocks=100,
        owner_hotkey=neurons[0].hotkey,
        max_uids=256,
    )


class MockChainProvider:
    """Mutable fake metagraph. Axon probes succeed unless marked unreachable."""

    def __init__(self, network: str = "finney", subnet: Optional[SubnetSnapshot] = None) -> None:
        self.network = network
        self.block = subnet.block if subnet else 1100
        self.subnets: dict[int, SubnetSnapshot] = {}
        self.unreachable_axons: set[tuple[str, int]] = set()
        self.fail_reads = False
        self.fail_reads_remaining = 0
        self.local_block: Optional[int] = None
        if subnet is not None:
            self.subnets[subnet.netuid] = subnet
        else:
            demo = default_demo_subnet(self.block)
            self.subnets[demo.netuid] = demo

    def _maybe_fail(self) -> None:
        if self.fail_reads or self.fail_reads_remaining > 0:
            if self.fail_reads_remaining > 0:
                self.fail_reads_remaining -= 1
            raise RuntimeError("mock RPC unavailable")

    def get_block(self) -> int:
        self._maybe_fail()
        return self.block

    def get_subnet(self, netuid: int) -> SubnetSnapshot:
        self._maybe_fail()
        if netuid not in self.subnets:
            raise RuntimeError(f"unknown netuid {netuid}")
        snapshot = deepcopy(self.subnets[netuid])
        snapshot.block = self.block
        return snapshot

    def get_neuron(
        self, netuid: int, uid: Optional[int] = None, hotkey: Optional[str] = None
    ) -> Optional[NeuronSnapshot]:
        subnet = self.get_subnet(netuid)
        return resolve_neuron(subnet, uid=uid, hotkey=hotkey)

    def probe_axon(self, ip: str, port: int, timeout: float) -> ProbeResult:
        if (ip, port) in self.unreachable_axons:
            return ProbeResult(ok=False, detail=f"unreachable {ip}:{port}: mock failure")
        # Demo axons are fictional; treat listed endpoints as reachable unless marked down.
        if ip in {"127.0.0.1", "0.0.0.0"} or ip.startswith("10.") or ip.startswith("192.168."):
            return ProbeResult(ok=True, detail=f"mock connected to {ip}:{port}", latency_ms=1.0)
        return tcp_probe(ip, port, timeout)

    def close(self) -> None:
        return None

    def set_neuron(self, netuid: int, uid: int, **changes: object) -> NeuronSnapshot:
        subnet = self.subnets[netuid]
        neuron = subnet.neuron_by_uid(uid)
        if neuron is None:
            raise KeyError(uid)
        for key, value in changes.items():
            setattr(neuron, key, value)
        return neuron

    def remove_neuron(self, netuid: int, uid: int) -> None:
        subnet = self.subnets[netuid]
        subnet.neurons = [n for n in subnet.neurons if n.uid != uid]

    def advance(self, blocks: int = 1) -> None:
        self.block += blocks
        for subnet in self.subnets.values():
            subnet.block = self.block


class DemoChainProvider(MockChainProvider):
    """Scripted failure/recovery timeline for hackathon demo recordings."""

    def __init__(self, network: str = "finney") -> None:
        super().__init__(network=network)
        self.cycle = 0
        self.mock_failure = False

    def apply_cycle(self, cycle: int, mock_failure: bool = False) -> None:
        self.cycle = cycle
        self.mock_failure = mock_failure
        miner = self.subnets[19].neuron_by_uid(42)
        validator = self.subnets[19].neuron_by_uid(7)
        assert miner is not None and validator is not None

        # Healthy baseline.
        miner.serving = True
        miner.axon_ip = "127.0.0.1"
        miner.axon_port = 8091
        miner.emission = 1.0
        miner.incentive = 0.5
        miner.trust = 0.8
        miner.consensus = 0.7
        miner.rank = 0.6
        miner.pruning_score = 0.55
        miner.last_update = self.block
        validator.last_update = self.block
        validator.emission = 1.5
        self.unreachable_axons.clear()

        fail_from = 0 if mock_failure else 2
        recover_at = 8 if not mock_failure else 6

        if fail_from <= cycle < recover_at:
            miner.serving = False
            miner.emission = 0.0
            miner.incentive = 0.05
            miner.trust = 0.2
            miner.pruning_score = 0.01
            miner.rank = 0.01
            self.unreachable_axons.add(("127.0.0.1", 8091))
            validator.last_update = self.block - 120
            validator.emission = 0.4
        elif cycle >= recover_at:
            miner.serving = True
            miner.emission = 1.0
            miner.incentive = 0.5
            miner.trust = 0.8
            miner.pruning_score = 0.55
            miner.rank = 0.6
            validator.last_update = self.block
            validator.emission = 1.5
