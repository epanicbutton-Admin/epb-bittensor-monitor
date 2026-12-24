"""Live Finney/Testnet/local reads through the optional bittensor SDK."""

from __future__ import annotations

from typing import Any, Optional

from epb_monitor.chain import ChainError, parse_axon, resolve_neuron, tcp_probe
from epb_monitor.models import NeuronSnapshot, ProbeResult, SubnetSnapshot


def _as_float(value: Any) -> float:
    if value is None:
        return 0.0
    if hasattr(value, "tao"):
        try:
            return float(value.tao)
        except Exception:
            pass
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _axon_from_neuron(neuron: Any) -> tuple[Optional[str], Optional[int]]:
    axon = getattr(neuron, "axon", None)
    if isinstance(axon, str) or axon is None:
        return parse_axon(axon)
    ip = getattr(axon, "ip", None) or getattr(axon, "ip_str", None)
    port = getattr(axon, "port", None)
    if ip and port:
        return str(ip), int(port)
    return parse_axon(str(axon) if axon else None)


class BittensorChainProvider:
    """Reads metagraph state via bittensor SDK v11, with a v9/v10 fallback."""

    def __init__(self, network: str = "finney", client: Any = None) -> None:
        self.network = network
        self._client = client
        self._owns_client = client is None
        self._legacy = False

    def _connect(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import bittensor as bt
        except ImportError as exc:
            raise ChainError(
                "bittensor SDK is not installed. Install with: pip install 'epb-bittensor-monitor[chain]' "
                "or run with --demo / provider: mock"
            ) from exc
        try:
            if hasattr(bt, "Subtensor"):
                self._client = bt.Subtensor(self.network) if self.network != "finney" else bt.Subtensor()
            elif hasattr(bt, "subtensor"):
                self._legacy = True
                self._client = bt.subtensor(network=self.network)
            else:
                raise ChainError("unsupported bittensor SDK: Subtensor client not found")
        except ChainError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ChainError(f"failed to connect to {self.network}: {exc}") from exc
        return self._client

    def get_block(self) -> int:
        client = self._connect()
        try:
            if hasattr(client, "block") and not callable(client.block):
                return int(client.block)
            if hasattr(client, "block") and callable(client.block):
                return int(client.block())
            if hasattr(client, "get_current_block"):
                return int(client.get_current_block())
        except Exception as exc:  # noqa: BLE001
            raise ChainError(f"failed to read chain head: {exc}") from exc
        raise ChainError("unable to read current block from chain client")

    def get_subnet(self, netuid: int) -> SubnetSnapshot:
        client = self._connect()
        block = self.get_block()
        try:
            metagraph = self._load_metagraph(client, netuid)
            neurons = self._neurons_from_metagraph(metagraph)
            immunity = self._immunity_period(client, netuid)
            activity = self._activity_window(client, netuid)
            tempo = _as_int(getattr(metagraph, "tempo", 360), 360)
            owner = str(getattr(metagraph, "owner_hotkey", "") or "")
            return SubnetSnapshot(
                netuid=netuid,
                block=block,
                neurons=neurons,
                tempo=tempo,
                immunity_period=immunity,
                activity_window_blocks=activity,
                owner_hotkey=owner,
                max_uids=max(len(neurons), 256),
            )
        except ChainError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ChainError(f"failed to read metagraph for netuid {netuid}: {exc}") from exc

    def get_neuron(
        self, netuid: int, uid: Optional[int] = None, hotkey: Optional[str] = None
    ) -> Optional[NeuronSnapshot]:
        return resolve_neuron(self.get_subnet(netuid), uid=uid, hotkey=hotkey)

    def probe_axon(self, ip: str, port: int, timeout: float) -> ProbeResult:
        return tcp_probe(ip, port, timeout)

    def close(self) -> None:
        client = self._client
        self._client = None
        if client is None or not self._owns_client:
            return
        close = getattr(client, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def _load_metagraph(self, client: Any, netuid: int) -> Any:
        subnets = getattr(client, "subnets", None)
        if subnets is not None and hasattr(subnets, "metagraph"):
            return subnets.metagraph(netuid)
        if hasattr(client, "metagraph"):
            mg = client.metagraph(netuid)
            if hasattr(mg, "sync"):
                mg.sync()
            return mg
        raise ChainError("chain client cannot load a metagraph")

    def _neurons_from_metagraph(self, metagraph: Any) -> list[NeuronSnapshot]:
        if hasattr(metagraph, "neurons") and not hasattr(metagraph, "uids"):
            return [self._from_v11(n) for n in metagraph]
        if hasattr(metagraph, "__iter__") and not hasattr(metagraph, "uids"):
            try:
                first = next(iter(metagraph))
            except StopIteration:
                return []
            except TypeError:
                first = None
            if first is not None and hasattr(first, "uid") and hasattr(first, "hotkey"):
                return [self._from_v11(n) for n in metagraph]
        return self._from_legacy(metagraph)

    def _from_v11(self, neuron: Any) -> NeuronSnapshot:
        ip, port = _axon_from_neuron(neuron)
        serving = bool(getattr(neuron, "active", False) or getattr(neuron, "serving", False))
        pruning = getattr(neuron, "pruning_score", None)
        emission = _as_float(getattr(neuron, "emission", 0.0))
        return NeuronSnapshot(
            uid=_as_int(getattr(neuron, "uid", 0)),
            hotkey=str(getattr(neuron, "hotkey", "")),
            coldkey=str(getattr(neuron, "coldkey", "") or ""),
            serving=serving,
            axon_ip=ip,
            axon_port=port,
            last_update=_as_int(getattr(neuron, "last_update", 0)),
            emission=emission,
            incentive=_as_float(getattr(neuron, "incentive", 0.0)),
            trust=_as_float(getattr(neuron, "trust", 0.0)),
            consensus=_as_float(getattr(neuron, "consensus", 0.0)),
            rank=_as_float(getattr(neuron, "rank", 0.0)),
            pruning_score=_as_float(pruning if pruning is not None else emission),
            block_at_registration=_as_int(getattr(neuron, "block_at_registration", 0)),
            validator_permit=bool(getattr(neuron, "validator_permit", False)),
            dividends=_as_float(getattr(neuron, "dividends", 0.0)),
            stake=_as_float(getattr(neuron, "total_stake", getattr(neuron, "stake", 0.0))),
        )

    def _from_legacy(self, mg: Any) -> list[NeuronSnapshot]:
        uids = list(getattr(mg, "uids", []))
        neurons: list[NeuronSnapshot] = []
        axons = getattr(mg, "axons", None)
        hotkeys = list(getattr(mg, "hotkeys", []))
        coldkeys = list(getattr(mg, "coldkeys", []))
        for index, uid in enumerate(uids):
            uid_i = _as_int(uid)
            axon_ip = None
            axon_port = None
            serving = False
            if axons is not None and index < len(axons):
                axon_ip, axon_port = _axon_from_neuron(axons[index])
                serving = bool(getattr(axons[index], "is_serving", False))
            if hasattr(mg, "active"):
                serving = bool(mg.active[index])
            emission = _as_float(mg.E[index]) if hasattr(mg, "E") else 0.0
            incentive = _as_float(mg.I[index]) if hasattr(mg, "I") else 0.0
            neurons.append(
                NeuronSnapshot(
                    uid=uid_i,
                    hotkey=str(hotkeys[index]) if index < len(hotkeys) else "",
                    coldkey=str(coldkeys[index]) if index < len(coldkeys) else "",
                    serving=serving,
                    axon_ip=axon_ip,
                    axon_port=axon_port,
                    last_update=_as_int(mg.last_update[index]) if hasattr(mg, "last_update") else 0,
                    emission=emission,
                    incentive=incentive,
                    trust=_as_float(mg.T[index]) if hasattr(mg, "T") else 0.0,
                    consensus=_as_float(mg.C[index]) if hasattr(mg, "C") else 0.0,
                    rank=_as_float(mg.R[index]) if hasattr(mg, "R") else 0.0,
                    pruning_score=_as_float(mg.Pruning[index]) if hasattr(mg, "Pruning") else emission,
                    block_at_registration=(
                        _as_int(mg.block_at_registration[index])
                        if hasattr(mg, "block_at_registration")
                        else 0
                    ),
                    validator_permit=bool(mg.validator_permit[index]) if hasattr(mg, "validator_permit") else False,
                    dividends=_as_float(mg.D[index]) if hasattr(mg, "D") else 0.0,
                    stake=_as_float(mg.S[index]) if hasattr(mg, "S") else 0.0,
                )
            )
        return neurons

    def _immunity_period(self, client: Any, netuid: int) -> int:
        hyperparameters = getattr(client, "hyperparameters", None)
        if hyperparameters is not None and hasattr(hyperparameters, "immunity_period"):
            try:
                return _as_int(hyperparameters.immunity_period(netuid=netuid), 4096)
            except Exception:
                pass
        if hasattr(client, "immunity_period"):
            try:
                return _as_int(client.immunity_period(netuid), 4096)
            except Exception:
                pass
        return 4096

    def _activity_window(self, client: Any, netuid: int) -> int:
        hyperparameters = getattr(client, "hyperparameters", None)
        for name in ("activity_cutoff", "activity_cutoff_blocks"):
            if hyperparameters is not None and hasattr(hyperparameters, name):
                try:
                    value = getattr(hyperparameters, name)(netuid=netuid)
                    parsed = _as_int(value, 0)
                    if parsed > 0:
                        return parsed
                except Exception:
                    pass
        if hasattr(client, "activity_cutoff"):
            try:
                parsed = _as_int(client.activity_cutoff(netuid), 0)
                if parsed > 0:
                    return parsed
            except Exception:
                pass
        return 5000
