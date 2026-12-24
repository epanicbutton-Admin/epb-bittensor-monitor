"""Local node lag versus chain head."""

from __future__ import annotations

from epb_monitor.checks.base import source_for
from epb_monitor.models import CheckResult


def check_missed_blocks(
    *,
    name: str,
    chain_head: int,
    local_head: int,
    max_lag: int,
    network: str,
) -> CheckResult:
    lag = chain_head - local_head
    details = {"chain_head": chain_head, "local_head": local_head, "lag": lag, "max_lag": max_lag}
    if lag > max_lag:
        return CheckResult(
            check="missed_blocks",
            target=name,
            ok=False,
            severity="warning",
            message=f"WARNING: local node is {lag} blocks behind {network} head {chain_head}",
            source=source_for(name, "missed_blocks"),
            details=details,
        )
    return CheckResult(
        check="missed_blocks",
        target=name,
        ok=True,
        severity="info",
        message=f"local node lag {lag} blocks",
        source=source_for(name, "missed_blocks"),
        details=details,
    )
