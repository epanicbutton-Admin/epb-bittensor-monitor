"""Generic process health check."""

from __future__ import annotations

import os
import re
from pathlib import Path

from epb_monitor.checks.base import source_for
from epb_monitor.config import ProcessCheckConfig
from epb_monitor.models import CheckResult


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _iter_proc_cmdlines() -> list[tuple[int, str]]:
    proc = Path("/proc")
    found: list[tuple[int, str]] = []
    if not proc.is_dir():
        return found
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        cmdline = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
        if not cmdline:
            try:
                cmdline = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
            except (FileNotFoundError, PermissionError):
                continue
        found.append((int(entry.name), cmdline))
    return found


def process_running(pattern: str | None = None, pid_file: str | None = None) -> tuple[bool, str]:
    if pid_file:
        path = Path(pid_file)
        if not path.is_file():
            return False, f"pid file {pid_file} is missing"
        try:
            pid = int(path.read_text(encoding="utf-8").strip().split()[0])
        except (ValueError, IndexError):
            return False, f"pid file {pid_file} is invalid"
        if _pid_alive(pid):
            return True, f"pid {pid} from {pid_file} is running"
        return False, f"pid {pid} from {pid_file} is not running"

    if not pattern:
        return False, "no process pattern or pid_file configured"

    regex = re.compile(pattern)
    for pid, cmdline in _iter_proc_cmdlines():
        if regex.search(cmdline):
            return True, f"matched pid {pid}: {cmdline[:120]}"
    return False, f"no process matched /{pattern}/"


def check_process(spec: ProcessCheckConfig) -> CheckResult:
    running, detail = process_running(spec.pattern, spec.pid_file)
    if running:
        return CheckResult(
            check="process",
            target=spec.name,
            ok=True,
            severity="info",
            message=f"{spec.name} is running",
            source=source_for(spec.name, "process"),
            details={"detail": detail},
        )
    return CheckResult(
        check="process",
        target=spec.name,
        ok=False,
        severity="critical",
        message=f"CRITICAL: process {spec.name} is not running ({detail})",
        source=source_for(spec.name, "process"),
        details={"detail": detail},
    )
