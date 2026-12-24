"""CLI: init, check-config, test-alert, check/once, run."""

from __future__ import annotations

import argparse
import shutil
import signal
import sys
import time
from pathlib import Path
from typing import Optional

from epb_monitor import __version__
from epb_monitor.chain import ChainError, build_provider
from epb_monitor.config import (
    ConfigError,
    demo_config,
    load_config,
    write_default_config,
)
from epb_monitor.engine import CycleReport, MonitorEngine
from epb_monitor.logging_utils import mask_key, setup_logging
from epb_monitor.mock_chain import DemoChainProvider
from epb_monitor.models import AlertIntent
from epb_monitor.notify import EPanicButtonClient
from epb_monitor.sinks.webhook import WebhookSink
from epb_monitor.state import MonitorState

_STOP = False


def _handle_stop(signum, frame) -> None:  # noqa: ANN001
    global _STOP
    _STOP = True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="epb-bt-monitor",
        description="Monitor Bittensor miners and validators and alert through ePanicButton.",
    )
    parser.add_argument("--version", action="version", version=f"epb-bt-monitor {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser, config_required: bool = False) -> None:
        p.add_argument("--config", default="config.yaml", required=config_required, help="Path to config YAML")
        p.add_argument("--dry-run", action="store_true", help="Print alerts without calling ePanicButton")
        p.add_argument("--demo", action="store_true", help="Use the built-in mock metagraph and scripted failures")
        p.add_argument(
            "--mock-failure",
            action="store_true",
            help="With --demo, start the failure scenario immediately",
        )
        p.add_argument("-v", "--verbose", action="store_true", help="Debug logging")

    init_p = sub.add_parser("init", help="Write a sample config.yaml")
    init_p.add_argument("--config", default="config.yaml")
    init_p.add_argument("--force", action="store_true", help="Overwrite an existing config")

    check_cfg = sub.add_parser("check-config", help="Validate config and print a summary")
    add_common(check_cfg)

    test_p = sub.add_parser("test-alert", help="Send one test alert to confirm the API key and Messages")
    add_common(test_p)
    test_p.add_argument("--severity", default="info", choices=["info", "warning", "critical"])

    check_p = sub.add_parser("check", help="Run all checks once (alias: once)")
    add_common(check_p)
    check_p.add_argument("--cycles", type=int, default=None, help="Repeat N cycles (demo default: 5)")

    once_p = sub.add_parser("once", help="Run all checks once")
    add_common(once_p)
    once_p.add_argument("--cycles", type=int, default=None)

    run_p = sub.add_parser("run", help="Run checks on an interval until stopped")
    add_common(run_p)
    run_p.add_argument("--cycles", type=int, default=None, help="Stop after N cycles (useful for demos)")

    return parser


def _load_app_config(args: argparse.Namespace):
    if args.demo:
        state = ".epb-monitor-demo-state.json"
        cfg = demo_config(state_path=state)
        config_path = Path(args.config)
        if config_path.is_file():
            loaded = load_config(config_path)
            loaded.provider = "mock"
            loaded.state_path = loaded.state_path or state
            return loaded
        return cfg
    return load_config(args.config)


def cmd_init(args: argparse.Namespace) -> int:
    try:
        path = write_default_config(args.config, overwrite=args.force)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    env_example = Path(".env.example")
    if not Path(".env").exists() and env_example.is_file():
        shutil.copy(env_example, ".env")
        print("wrote .env from .env.example (add EPB_API_KEY before sending alerts)")
    print(f"wrote {path}")
    print("next: edit targets, export EPB_API_KEY, then run: epb-bt-monitor check-config")
    return 0


def cmd_check_config(args: argparse.Namespace) -> int:
    try:
        cfg = _load_app_config(args)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    key = cfg.epanicbutton.resolve_api_key()
    print(f"config: {cfg.source_path or args.config}")
    print(f"network: {cfg.network}")
    print(f"provider: {cfg.provider}")
    print(f"interval_seconds: {cfg.interval_seconds}")
    print(f"targets: {len(cfg.targets)}")
    for target in cfg.targets:
        ident = target.hotkey or f"uid {target.uid}"
        print(f"  - {target.name} netuid={target.netuid} {ident} checks={','.join(target.checks)}")
    print(f"http_checks: {len(cfg.http_checks)}")
    print(f"process_checks: {len(cfg.process_checks)}")
    print(f"epanicbutton.url: {cfg.epanicbutton.url}{cfg.epanicbutton.path}")
    print(f"epanicbutton.api_key: {mask_key(key)}")
    print(f"messages: {cfg.epanicbutton.messages or '(key default)'}")
    print(f"consecutive: {cfg.alerts.consecutive}")
    print("config is valid")
    return 0


def _client_for(cfg, dry_run: bool) -> EPanicButtonClient:
    return EPanicButtonClient(cfg.epanicbutton, api_key=cfg.epanicbutton.resolve_api_key(), dry_run=dry_run)


def cmd_test_alert(args: argparse.Namespace) -> int:
    try:
        cfg = _load_app_config(args)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    client = _client_for(cfg, args.dry_run)
    intent = AlertIntent(
        severity=args.severity,
        description="epb-bittensor-monitor test alert: API key and Message mapping are working",
        location=f"{cfg.network} monitor",
        source="epb-bt-monitor:test",
        check="test",
        idempotency_key=f"btm-test-{int(time.time())}",
        metadata={
            "source": "epb-bt-monitor:test",
            "check": "test",
            "severity": args.severity,
        },
        message_id=cfg.epanicbutton.message_id_for(args.severity),
    )
    result = client.send(intent)
    client.close()
    if result.dry_run:
        print("dry-run: test alert was not sent")
        print(result.body)
        return 0
    if result.ok:
        label = "fired" if result.fired else ("replay" if result.idempotent_replay else "suppressed")
        print(f"test alert accepted ({label}, HTTP {result.status})")
        return 0
    print(f"error: test alert failed: {result.error}", file=sys.stderr)
    return 1


def _print_report(report: CycleReport, cycle: int) -> None:
    print(f"\n=== cycle {cycle} ===", flush=True)
    if report.chain_error:
        print(f"chain: ERROR {report.chain_error}", flush=True)
    for result in report.results:
        flag = "SKIP" if result.skipped else ("OK" if result.ok else result.severity.upper())
        print(f"[{flag}] {result.target}/{result.check}: {result.message}", flush=True)
    if report.suppressed_cooldown:
        print(f"cooldown suppressed: {report.suppressed_cooldown}", flush=True)
    if not report.alerts and not report.chain_error:
        failing = [r for r in report.results if not r.ok and not r.skipped]
        if not failing:
            print("all checks healthy", flush=True)


def _engine_from_args(args: argparse.Namespace):
    cfg = _load_app_config(args)
    logger = setup_logging(args.verbose, secrets=[cfg.epanicbutton.resolve_api_key()])
    provider = build_provider(cfg.provider, cfg.network, demo=args.demo)
    if isinstance(provider, DemoChainProvider):
        provider.apply_cycle(0, mock_failure=args.mock_failure)
    local_provider = None
    if cfg.local_node and not args.demo and cfg.provider == "bittensor":
        local_provider = build_provider("bittensor", cfg.local_node.network, demo=False)
    client = _client_for(cfg, args.dry_run)
    webhook = WebhookSink(cfg.webhook) if cfg.webhook else None
    if args.demo:
        state_path = Path(cfg.state_path)
        if state_path.exists():
            state_path.unlink()
    state = MonitorState(cfg.state_path)
    engine = MonitorEngine(
        cfg,
        provider,
        client,
        state=state,
        webhook=webhook,
        local_provider=local_provider,
    )
    return cfg, engine, provider, client, local_provider, logger


def _run_cycles(args: argparse.Namespace, cycles: Optional[int], loop: bool) -> int:
    try:
        cfg, engine, provider, client, local_provider, _logger = _engine_from_args(args)
    except (ConfigError, ChainError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not args.dry_run and not cfg.epanicbutton.resolve_api_key():
        print("error: EPB_API_KEY is not set. Use --dry-run to try checks without sending.", file=sys.stderr)
        client.close()
        provider.close()
        return 2

    global _STOP
    _STOP = False
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    cycle = 0
    exit_code = 0
    try:
        while not _STOP:
            cycle += 1
            if isinstance(provider, DemoChainProvider):
                provider.advance(1)
                provider.apply_cycle(cycle, mock_failure=args.mock_failure)
            report = engine.run_cycle(cycle)
            _print_report(report, cycle)
            if report.critical_failures:
                exit_code = 1
            if cycles is not None and cycle >= cycles:
                break
            if not loop:
                break
            delay = cfg.interval_seconds if not args.demo else min(cfg.interval_seconds, 0)
            if loop and (cycles is None or cycle < cycles):
                if delay > 0:
                    time.sleep(delay)
                elif args.demo:
                    time.sleep(0)
    finally:
        client.close()
        provider.close()
        if local_provider is not None:
            local_provider.close()
    return exit_code


def cmd_check(args: argparse.Namespace) -> int:
    cycles = args.cycles
    if args.demo and cycles is None:
        cycles = 10
    loop = bool(args.demo or (cycles is not None and cycles > 1))
    if cycles is None:
        cycles = 1
        loop = False
    return _run_cycles(args, cycles=cycles, loop=loop)


def cmd_run(args: argparse.Namespace) -> int:
    cycles = args.cycles
    if args.demo and cycles is None:
        cycles = 10
    return _run_cycles(args, cycles=cycles, loop=True)


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "init":
        return cmd_init(args)
    if args.command == "check-config":
        return cmd_check_config(args)
    if args.command == "test-alert":
        return cmd_test_alert(args)
    if args.command in {"check", "once"}:
        return cmd_check(args)
    if args.command == "run":
        return cmd_run(args)
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
