"""Run checks, apply consecutive/cooldown rules, and dispatch alerts."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from epb_monitor.chain import ChainError, ChainProvider
from epb_monitor.checks.axon import check_axon
from epb_monitor.checks.base import location_for, source_for
from epb_monitor.checks.deregistration import check_deregistration
from epb_monitor.checks.emissions import append_history, check_emissions
from epb_monitor.checks.http_health import check_http
from epb_monitor.checks.missed_blocks import check_missed_blocks
from epb_monitor.checks.process import check_process
from epb_monitor.checks.serving import check_serving
from epb_monitor.checks.weights import check_weights
from epb_monitor.config import AppConfig, TargetConfig
from epb_monitor.idempotency import make_idempotency_key
from epb_monitor.models import AlertIntent, CheckResult, SendResult, SubnetSnapshot
from epb_monitor.notify import EPanicButtonClient
from epb_monitor.sinks.webhook import WebhookSink
from epb_monitor.state import MonitorState

logger = logging.getLogger("epb_monitor")


@dataclass
class CycleReport:
    results: list[CheckResult] = field(default_factory=list)
    alerts: list[AlertIntent] = field(default_factory=list)
    send_results: list[SendResult] = field(default_factory=list)
    chain_error: Optional[str] = None
    suppressed_cooldown: int = 0
    combined: int = 0

    @property
    def critical_failures(self) -> int:
        return sum(1 for r in self.results if not r.ok and not r.skipped and r.severity == "critical")


class MonitorEngine:
    def __init__(
        self,
        config: AppConfig,
        provider: ChainProvider,
        client: EPanicButtonClient,
        state: Optional[MonitorState] = None,
        webhook: Optional[WebhookSink] = None,
        local_provider: Optional[ChainProvider] = None,
        clock=time.time,
    ) -> None:
        self.config = config
        self.provider = provider
        self.client = client
        self.state = state or MonitorState(config.state_path)
        self.webhook = webhook
        self.local_provider = local_provider
        self.clock = clock
        self._subnet_cache: dict[int, SubnetSnapshot] = {}

    def run_cycle(self, cycle: int = 0) -> CycleReport:
        report = CycleReport()
        now = self.clock()
        self._subnet_cache = {}

        chain_ok = True
        if self._needs_chain():
            try:
                self.provider.get_block()
                self.state.chain_failures = 0
                if self.state.chain_alerting and self.config.alerts.notify_recovery:
                    report.alerts.append(self._chain_recovery_intent(now))
                self.state.chain_alerting = False
                self.state.chain_incident_start = None
            except Exception as exc:  # noqa: BLE001
                chain_ok = False
                report.chain_error = str(exc)
                self.state.chain_failures += 1
                logger.warning("chain read failed (%s/%s): %s", self.state.chain_failures, self.config.alerts.chain_failure_consecutive, exc)
                if self.state.chain_failures >= self.config.alerts.chain_failure_consecutive:
                    if self.state.chain_incident_start is None:
                        self.state.chain_incident_start = int(now)
                    self.state.chain_alerting = True
                    report.alerts.append(self._chain_failure_intent())

        if chain_ok:
            try:
                for target in self.config.targets:
                    report.results.extend(self._run_target(target))
                if self.config.local_node and "missed_blocks" not in {r.check for r in report.results}:
                    missed = self._run_missed_blocks()
                    if missed:
                        report.results.append(missed)
            except Exception as exc:  # noqa: BLE001
                chain_ok = False
                report.chain_error = str(exc)
                self.state.chain_failures += 1
                logger.warning("chain snapshot failed: %s", exc)
                if self.state.chain_failures >= self.config.alerts.chain_failure_consecutive:
                    if self.state.chain_incident_start is None:
                        self.state.chain_incident_start = int(now)
                    self.state.chain_alerting = True
                    report.alerts.append(self._chain_failure_intent())
        if not chain_ok and not report.results:
            for target in self.config.targets:
                for check in target.checks:
                    if check in {"http", "process"}:
                        continue
                    report.results.append(
                        CheckResult(
                            check=check,
                            target=target.name,
                            ok=True,
                            severity="info",
                            message="skipped because chain is unreachable",
                            source=source_for(target.name, check),
                            netuid=target.netuid,
                            uid=target.uid,
                            hotkey=target.hotkey,
                            skipped=True,
                            skip_reason="chain_unreachable",
                        )
                    )
        for spec in self.config.http_checks:
            report.results.append(check_http(spec))
        for spec in self.config.process_checks:
            report.results.append(check_process(spec))

        pending: list[AlertIntent] = list(report.alerts)
        report.alerts = []
        for result in report.results:
            intent = self._evaluate_result(result, now)
            if intent is None:
                continue
            if intent.metadata.get("cooldown"):
                report.suppressed_cooldown += 1
                continue
            pending.append(intent)

        dispatched = self._dispatch(pending, report, now)
        report.alerts = dispatched
        self.state.save()
        return report

    def _needs_chain(self) -> bool:
        if self.config.targets:
            return True
        if self.config.local_node:
            return True
        return False

    def _subnet(self, netuid: int) -> SubnetSnapshot:
        if netuid not in self._subnet_cache:
            self._subnet_cache[netuid] = self.provider.get_subnet(netuid)
        return self._subnet_cache[netuid]

    def _resolve(self, target: TargetConfig, subnet: SubnetSnapshot):
        if target.uid is not None:
            neuron = subnet.neuron_by_uid(target.uid)
            if neuron and target.hotkey and neuron.hotkey != target.hotkey:
                return None
            return neuron
        if target.hotkey:
            return subnet.neuron_by_hotkey(target.hotkey)
        return None

    def _run_target(self, target: TargetConfig) -> list[CheckResult]:
        results: list[CheckResult] = []
        try:
            subnet = self._subnet(target.netuid)
        except Exception as exc:  # noqa: BLE001
            raise ChainError(str(exc)) from exc
        neuron = self._resolve(target, subnet)
        network = self.config.network
        for check in target.checks:
            key = f"{target.name}:{check}"
            stored = self.state.get(key)
            if check == "axon":
                results.append(
                    check_axon(self.provider, target, subnet, neuron, self.config.thresholds, network)
                )
            elif check == "serving":
                result = check_serving(target, subnet, neuron, network, stored.last_serving)
                if neuron is not None:
                    stored.last_serving = neuron.serving
                results.append(result)
            elif check == "weights":
                results.append(check_weights(target, subnet, neuron, self.config.thresholds, network))
            elif check == "emissions":
                result = check_emissions(
                    target, subnet, neuron, self.config.thresholds, network, stored.history
                )
                if neuron is not None and result.ok:
                    stored.history = append_history(
                        stored.history, neuron, self.config.thresholds.emission_history
                    )
                elif neuron is not None and not stored.history:
                    stored.history = append_history(
                        stored.history, neuron, self.config.thresholds.emission_history
                    )
                results.append(result)
            elif check == "deregistration":
                result = check_deregistration(
                    target, subnet, neuron, self.config.thresholds, network, stored.last_rank
                )
                if neuron is not None:
                    stored.last_rank = neuron.rank
                results.append(result)
            elif check == "missed_blocks":
                missed = self._run_missed_blocks(target.name)
                if missed:
                    results.append(missed)
            elif check == "http":
                continue
            elif check == "process":
                continue
        return results

    def _run_missed_blocks(self, name: str = "local-node") -> Optional[CheckResult]:
        try:
            chain_head = self.provider.get_block()
            if self.local_provider is not None:
                local_head = self.local_provider.get_block()
            elif hasattr(self.provider, "local_block") and getattr(self.provider, "local_block") is not None:
                local_head = int(getattr(self.provider, "local_block"))
            else:
                return CheckResult(
                    check="missed_blocks",
                    target=name,
                    ok=True,
                    severity="info",
                    message="missed_blocks skipped: no local node configured",
                    source=source_for(name, "missed_blocks"),
                    skipped=True,
                    skip_reason="no_local_node",
                )
        except Exception as exc:  # noqa: BLE001
            return CheckResult(
                check="missed_blocks",
                target=name,
                ok=False,
                severity="warning",
                message=f"WARNING: could not compare local node height: {exc}",
                source=source_for(name, "missed_blocks"),
            )
        max_lag = (
            self.config.local_node.max_lag_blocks
            if self.config.local_node
            else self.config.thresholds.missed_blocks
        )
        return check_missed_blocks(
            name=name,
            chain_head=chain_head,
            local_head=local_head,
            max_lag=max_lag,
            network=self.config.network,
        )

    def _evaluate_result(self, result: CheckResult, now: float) -> Optional[AlertIntent]:
        if result.skipped:
            return None
        stored = self.state.get(result.state_key)
        stored.last_ok = result.ok
        if result.ok:
            stored.consecutive_failures = 0
            if stored.alerting and self.config.alerts.notify_recovery:
                stored.alerting = False
                incident = stored.incident_start or int(now)
                stored.incident_start = None
                stored.recovery_sent = True
                stored.last_alert_at = now
                stored.last_severity = "info"
                return self._intent_from_result(
                    result,
                    severity="info",
                    description=f"RECOVERED: {result.target} {result.check} is healthy again",
                    incident_start=incident,
                    recovery=True,
                    now=now,
                )
            stored.alerting = False
            stored.incident_start = None
            stored.recovery_sent = False
            return None

        stored.consecutive_failures += 1
        if stored.incident_start is None:
            stored.incident_start = int(now)
        if stored.consecutive_failures < self.config.alerts.consecutive:
            logger.info(
                "%s failing (%s/%s): %s",
                result.state_key,
                stored.consecutive_failures,
                self.config.alerts.consecutive,
                result.message,
            )
            return None

        stored.alerting = True
        cooldown = self.config.alerts.cooldown_seconds(result.severity)
        escalated = stored.last_severity in {None, "info", "warning"} and result.severity == "critical"
        if stored.last_alert_at is not None and not escalated:
            if (now - stored.last_alert_at) < cooldown:
                logger.info("cooldown: not sending %s (%s)", result.state_key, result.severity)
                dummy = self._intent_from_result(
                    result,
                    severity=result.severity,
                    description=result.message,
                    incident_start=stored.incident_start or int(now),
                    recovery=False,
                    now=now,
                )
                dummy.metadata["cooldown"] = True
                return dummy

        stored.last_alert_at = now
        stored.last_severity = result.severity
        consecutive_note = f"{stored.consecutive_failures} checks"
        description = result.message
        if "checks" not in description:
            description = f"{description} ({consecutive_note})"
        return self._intent_from_result(
            result,
            severity=result.severity,
            description=description,
            incident_start=stored.incident_start or int(now),
            recovery=False,
            now=now,
        )

    def _intent_from_result(
        self,
        result: CheckResult,
        *,
        severity: str,
        description: str,
        incident_start: int,
        recovery: bool,
        now: float,
    ) -> AlertIntent:
        identity = result.hotkey or (str(result.uid) if result.uid is not None else result.target)
        check_name = f"{result.check}-recovery" if recovery else result.check
        key = make_idempotency_key(
            self.config.network, result.netuid, identity, check_name, incident_start
        )
        source = result.source
        metadata = {
            "source": source,
            "check": result.check,
            "severity": severity,
            "target": result.target,
            "recovery": recovery,
        }
        if result.netuid is not None:
            metadata["netuid"] = result.netuid
        if result.uid is not None:
            metadata["uid"] = result.uid
        if result.hotkey:
            metadata["hotkey"] = result.hotkey
        location = location_for(self.config.network, result.netuid, result.uid, result.hotkey)
        return AlertIntent(
            severity=severity,
            description=description,
            location=location,
            source=source,
            check=result.check,
            idempotency_key=key,
            metadata=metadata,
            message_id=self.config.epanicbutton.message_id_for(severity),
            recovery=recovery,
        )

    def _chain_failure_intent(self) -> AlertIntent:
        incident = self.state.chain_incident_start or int(self.clock())
        key = make_idempotency_key(self.config.network, "chain", "rpc", "chain", incident)
        return AlertIntent(
            severity="warning",
            description=f"WARNING: cannot reach {self.config.network} chain after repeated failures",
            location=self.config.network,
            source="chain:rpc",
            check="chain",
            idempotency_key=key,
            metadata={
                "source": "chain:rpc",
                "check": "chain",
                "severity": "warning",
                "network": self.config.network,
            },
            message_id=self.config.epanicbutton.message_id_for("warning"),
        )

    def _chain_recovery_intent(self, now: float) -> AlertIntent:
        incident = self.state.chain_incident_start or int(now)
        key = make_idempotency_key(self.config.network, "chain", "rpc", "chain-recovery", incident)
        return AlertIntent(
            severity="info",
            description=f"RECOVERED: {self.config.network} chain reads are succeeding again",
            location=self.config.network,
            source="chain:rpc",
            check="chain",
            idempotency_key=key,
            metadata={
                "source": "chain:rpc",
                "check": "chain",
                "severity": "info",
                "recovery": True,
            },
            message_id=self.config.epanicbutton.message_id_for("info"),
            recovery=True,
        )

    def _dispatch(self, pending: list[AlertIntent], report: CycleReport, now: float) -> list[AlertIntent]:
        if not pending:
            return []
        budget = max(1, self.config.alerts.rate_limit_per_minute)
        already = self.state.sends_in_last_minute(now)
        remaining = max(0, budget - already)
        to_send = pending
        combined_intent = None
        if remaining <= 0:
            combined_intent = self._combine(pending, now)
            to_send = []
        elif len(pending) > remaining:
            keep = max(0, remaining - 1)
            overflow = pending[keep:]
            to_send = pending[:keep]
            combined_intent = self._combine(overflow, now)
            report.combined = len(overflow)

        sent: list[AlertIntent] = []
        for intent in to_send + ([combined_intent] if combined_intent else []):
            result = self.client.send(intent)
            report.send_results.append(result)
            if result.ok or result.dry_run:
                self.state.record_send(now)
            if self.webhook is not None:
                self.webhook.send(intent)
            sent.append(intent)
            status = "dry-run" if result.dry_run else result.status
            print(
                f"ALERT {intent.severity.upper()} {intent.source} -> {status}: {intent.description}",
                flush=True,
            )
        return sent

    def _combine(self, overflow: list[AlertIntent], now: float) -> AlertIntent:
        warnings = sum(1 for a in overflow if a.severity == "warning")
        critical = sum(1 for a in overflow if a.severity == "critical")
        infos = sum(1 for a in overflow if a.severity == "info")
        parts = []
        if critical:
            parts.append(f"{critical} more critical")
        if warnings:
            parts.append(f"{warnings} more warnings")
        if infos:
            parts.append(f"{infos} more notices")
        summary = ", ".join(parts) or f"{len(overflow)} more alerts"
        severity = "critical" if critical else ("warning" if warnings else "info")
        incident = int(now)
        key = make_idempotency_key(self.config.network, "batch", "combined", "rate", incident)
        return AlertIntent(
            severity=severity,
            description=f"{summary} (rate budget)",
            location=self.config.network,
            source="monitor:rate-budget",
            check="rate",
            idempotency_key=key,
            metadata={
                "source": "monitor:rate-budget",
                "check": "rate",
                "severity": severity,
                "combined": True,
                "count": len(overflow),
            },
            message_id=self.config.epanicbutton.message_id_for(severity),
            combined=True,
        )
