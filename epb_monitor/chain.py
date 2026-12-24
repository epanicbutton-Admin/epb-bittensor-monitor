"""Chain provider interface and axon probing."""

from __future__ import annotations

import socket
import time
from typing import Optional, Protocol

from epb_monitor.models import NeuronSnapshot, ProbeResult, SubnetSnapshot


class ChainError(RuntimeError):
    """Raised when a chain read fails."""


class ChainProvider(Protocol):
    network: str

    def get_block(self) -> int:
        ...

    def get_subnet(self, netuid: int) -> SubnetSnapshot:
        ...

    def get_neuron(
        self, netuid: int, uid: Optional[int] = None, hotkey: Optional[str] = None
    ) -> Optional[NeuronSnapshot]:
        ...

    def probe_axon(self, ip: str, port: int, timeout: float) -> ProbeResult:
        ...

    def close(self) -> None:
        ...


def parse_axon(axon: Optional[str]) -> tuple[Optional[str], Optional[int]]:
    if not axon:
        return None, None
    text = str(axon).strip()
    if not text or text in {"None", "0.0.0.0:0", "0:0"}:
        return None, None
    if text.startswith("[") and "]" in text:
        host, _, rest = text[1:].partition("]")
        port_text = rest[1:] if rest.startswith(":") else ""
    else:
        host, _, port_text = text.rpartition(":")
    try:
        port = int(port_text)
    except (TypeError, ValueError):
        return None, None
    if not host or port <= 0:
        return None, None
    return host, port


def tcp_probe(ip: str, port: int, timeout: float) -> ProbeResult:
    started = time.perf_counter()
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            latency = (time.perf_counter() - started) * 1000
            return ProbeResult(ok=True, detail=f"connected to {ip}:{port}", latency_ms=latency)
    except socket.timeout:
        return ProbeResult(ok=False, detail=f"timed out connecting to {ip}:{port}")
    except OSError as exc:
        return ProbeResult(ok=False, detail=f"unreachable {ip}:{port}: {exc}")


def resolve_neuron(
    subnet: SubnetSnapshot, uid: Optional[int] = None, hotkey: Optional[str] = None
) -> Optional[NeuronSnapshot]:
    if uid is not None:
        neuron = subnet.neuron_by_uid(uid)
        if neuron is None:
            return None
        if hotkey and neuron.hotkey != hotkey:
            return None
        return neuron
    if hotkey:
        return subnet.neuron_by_hotkey(hotkey)
    return None


def build_provider(provider: str, network: str, demo: bool = False) -> ChainProvider:
    if demo or provider == "mock":
        from epb_monitor.mock_chain import DemoChainProvider

        return DemoChainProvider(network=network)
    if provider == "bittensor":
        from epb_monitor.bittensor_chain import BittensorChainProvider

        return BittensorChainProvider(network=network)
    raise ChainError(f"unknown provider: {provider}")
