"""YAML + environment configuration loading and validation."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from epb_monitor.models import CHECK_NAMES

DEFAULT_API_URL = "https://stag.epanicbutton.com"
DEFAULT_API_PATH = "/public/v1/alerts"
KNOWN_NETWORKS = ("finney", "test", "local")
KNOWN_PROVIDERS = ("bittensor", "mock")
KNOWN_ROLES = ("miner", "validator", "any")

DEFAULT_CONFIG_YAML = """\
network: finney
provider: bittensor
interval_seconds: 60
state_path: .epb-monitor-state.json

targets:
  - name: miner-19-42
    netuid: 19
    uid: 42
    role: miner
    checks: [axon, serving, emissions, deregistration]
  - name: validator-19-7
    netuid: 19
    uid: 7
    role: validator
    checks: [weights, emissions]

epanicbutton:
  url: https://stag.epanicbutton.com
  path: /public/v1/alerts
  api_key_env: EPB_API_KEY
  messages:
    critical: 102
    warning: 103
    info: 104

alerts:
  consecutive: 3
  cooldown_minutes:
    warning: 30
    critical: 15
    info: 5
  notify_recovery: true
  rate_limit_per_minute: 10
  chain_failure_consecutive: 3

thresholds:
  axon_timeout_seconds: 5
  activity_window_blocks: 5000
  emission_drop_percent: 30
  emission_history: 5
  deregistration_bottom_n: 5
  rank_drop_percent: 30
  missed_blocks: 10
"""


class ConfigError(ValueError):
    """Raised when configuration is missing or invalid."""


@dataclass
class TargetConfig:
    name: str
    netuid: int
    uid: Optional[int] = None
    hotkey: Optional[str] = None
    role: str = "miner"
    checks: list[str] = field(default_factory=list)


@dataclass
class HttpCheckConfig:
    name: str
    url: str
    timeout_seconds: float = 5.0
    expected_status: tuple[int, int] = (200, 299)


@dataclass
class ProcessCheckConfig:
    name: str
    pattern: Optional[str] = None
    pid_file: Optional[str] = None


@dataclass
class LocalNodeConfig:
    network: str = "local"
    max_lag_blocks: int = 10


@dataclass
class EPanicButtonConfig:
    url: str = DEFAULT_API_URL
    path: str = DEFAULT_API_PATH
    api_key_env: str = "EPB_API_KEY"
    api_key_file: Optional[str] = None
    timeout_seconds: float = 30.0
    max_retries: int = 3
    messages: dict[str, int] = field(default_factory=dict)

    def resolve_api_key(self) -> str:
        env_key = (os.environ.get(self.api_key_env) or os.environ.get("EPB_API_KEY") or "").strip()
        if env_key:
            return env_key
        if self.api_key_file:
            path = Path(self.api_key_file).expanduser()
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        return ""

    def message_id_for(self, severity: str) -> Optional[int]:
        value = self.messages.get(severity)
        return int(value) if value is not None else None


@dataclass
class AlertConfig:
    consecutive: int = 3
    cooldown_minutes: dict[str, float] = field(
        default_factory=lambda: {"warning": 30.0, "critical": 15.0, "info": 5.0}
    )
    notify_recovery: bool = True
    rate_limit_per_minute: int = 10
    chain_failure_consecutive: int = 3

    def cooldown_seconds(self, severity: str) -> float:
        minutes = self.cooldown_minutes.get(severity)
        if minutes is None:
            minutes = self.cooldown_minutes.get("warning", 30.0)
        return float(minutes) * 60.0


@dataclass
class ThresholdConfig:
    axon_timeout_seconds: float = 5.0
    weights_warning_blocks: Optional[int] = None
    weights_critical_blocks: Optional[int] = None
    activity_window_blocks: int = 5000
    emission_drop_percent: float = 30.0
    emission_history: int = 5
    deregistration_bottom_n: int = 5
    rank_drop_percent: float = 30.0
    missed_blocks: int = 10


@dataclass
class WebhookConfig:
    url: str = ""
    timeout_seconds: float = 10.0


@dataclass
class AppConfig:
    network: str = "finney"
    provider: str = "bittensor"
    interval_seconds: float = 60.0
    state_path: str = ".epb-monitor-state.json"
    targets: list[TargetConfig] = field(default_factory=list)
    http_checks: list[HttpCheckConfig] = field(default_factory=list)
    process_checks: list[ProcessCheckConfig] = field(default_factory=list)
    local_node: Optional[LocalNodeConfig] = None
    epanicbutton: EPanicButtonConfig = field(default_factory=EPanicButtonConfig)
    alerts: AlertConfig = field(default_factory=AlertConfig)
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)
    webhook: Optional[WebhookConfig] = None
    source_path: Optional[str] = None

    def apply_env_overrides(self) -> None:
        url = (os.environ.get("EPB_API_URL") or "").strip()
        if url:
            self.epanicbutton.url = url
        network = (os.environ.get("BT_NETWORK") or "").strip()
        if network:
            self.network = network


def _as_int(value: Any, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} must be an integer") from exc


def _as_float(value: Any, name: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} must be a number") from exc


def _require_mapping(value: Any, name: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be a mapping")
    return value


def load_yaml(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.is_file():
        raise ConfigError(f"config file not found: {file_path}")
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {file_path}: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError("config root must be a mapping")
    return data


def parse_config(data: dict[str, Any], source_path: Optional[str] = None) -> AppConfig:
    cfg = AppConfig(source_path=source_path)
    if "network" in data:
        cfg.network = str(data["network"]).strip()
    if "provider" in data:
        cfg.provider = str(data["provider"]).strip()
    if "interval_seconds" in data:
        cfg.interval_seconds = _as_float(data["interval_seconds"], "interval_seconds")
    if "state_path" in data:
        cfg.state_path = str(data["state_path"])

    targets_raw = data.get("targets") or []
    if not isinstance(targets_raw, list):
        raise ConfigError("targets must be a list")
    for index, item in enumerate(targets_raw):
        mapping = _require_mapping(item, f"targets[{index}]")
        name = str(mapping.get("name") or "").strip()
        if not name:
            raise ConfigError(f"targets[{index}].name is required")
        if "netuid" not in mapping:
            raise ConfigError(f"targets[{index}].netuid is required")
        uid = mapping.get("uid")
        hotkey = mapping.get("hotkey")
        if uid is None and not hotkey:
            raise ConfigError(f"targets[{index}] needs uid or hotkey")
        checks = mapping.get("checks") or ["axon", "serving", "emissions", "deregistration"]
        if not isinstance(checks, list) or not checks:
            raise ConfigError(f"targets[{index}].checks must be a non-empty list")
        unknown = [c for c in checks if c not in CHECK_NAMES]
        if unknown:
            raise ConfigError(f"targets[{index}] has unknown checks: {unknown}")
        role = str(mapping.get("role") or "miner")
        if role not in KNOWN_ROLES:
            raise ConfigError(f"targets[{index}].role must be one of {KNOWN_ROLES}")
        cfg.targets.append(
            TargetConfig(
                name=name,
                netuid=_as_int(mapping["netuid"], f"targets[{index}].netuid"),
                uid=_as_int(uid, f"targets[{index}].uid") if uid is not None else None,
                hotkey=str(hotkey).strip() if hotkey else None,
                role=role,
                checks=[str(c) for c in checks],
            )
        )

    for index, item in enumerate(data.get("http_checks") or []):
        mapping = _require_mapping(item, f"http_checks[{index}]")
        name = str(mapping.get("name") or f"http-{index}")
        url = str(mapping.get("url") or "").strip()
        if not url:
            raise ConfigError(f"http_checks[{index}].url is required")
        cfg.http_checks.append(
            HttpCheckConfig(
                name=name,
                url=url,
                timeout_seconds=_as_float(mapping.get("timeout_seconds", 5), "timeout_seconds"),
            )
        )

    for index, item in enumerate(data.get("process_checks") or []):
        mapping = _require_mapping(item, f"process_checks[{index}]")
        name = str(mapping.get("name") or f"process-{index}")
        pattern = mapping.get("pattern")
        pid_file = mapping.get("pid_file")
        if not pattern and not pid_file:
            raise ConfigError(f"process_checks[{index}] needs pattern or pid_file")
        cfg.process_checks.append(
            ProcessCheckConfig(
                name=name,
                pattern=str(pattern) if pattern else None,
                pid_file=str(pid_file) if pid_file else None,
            )
        )

    if data.get("local_node"):
        mapping = _require_mapping(data["local_node"], "local_node")
        cfg.local_node = LocalNodeConfig(
            network=str(mapping.get("network") or "local"),
            max_lag_blocks=_as_int(mapping.get("max_lag_blocks", 10), "local_node.max_lag_blocks"),
        )

    epb = _require_mapping(data.get("epanicbutton"), "epanicbutton")
    messages_raw = _require_mapping(epb.get("messages"), "epanicbutton.messages")
    messages = {str(k): _as_int(v, f"messages.{k}") for k, v in messages_raw.items()}
    cfg.epanicbutton = EPanicButtonConfig(
        url=str(epb.get("url") or DEFAULT_API_URL).rstrip("/"),
        path=str(epb.get("path") or DEFAULT_API_PATH),
        api_key_env=str(epb.get("api_key_env") or "EPB_API_KEY"),
        api_key_file=str(epb["api_key_file"]) if epb.get("api_key_file") else None,
        timeout_seconds=_as_float(epb.get("timeout_seconds", 30), "timeout_seconds"),
        max_retries=_as_int(epb.get("max_retries", 3), "max_retries"),
        messages=messages,
    )

    alerts = _require_mapping(data.get("alerts"), "alerts")
    cooldown_raw = _require_mapping(alerts.get("cooldown_minutes"), "alerts.cooldown_minutes")
    cooldown = {"warning": 30.0, "critical": 15.0, "info": 5.0}
    for key, value in cooldown_raw.items():
        cooldown[str(key)] = _as_float(value, f"cooldown_minutes.{key}")
    cfg.alerts = AlertConfig(
        consecutive=_as_int(alerts.get("consecutive", 3), "alerts.consecutive"),
        cooldown_minutes=cooldown,
        notify_recovery=bool(alerts.get("notify_recovery", True)),
        rate_limit_per_minute=_as_int(alerts.get("rate_limit_per_minute", 10), "rate_limit_per_minute"),
        chain_failure_consecutive=_as_int(
            alerts.get("chain_failure_consecutive", 3), "chain_failure_consecutive"
        ),
    )

    thresholds = _require_mapping(data.get("thresholds"), "thresholds")
    cfg.thresholds = ThresholdConfig(
        axon_timeout_seconds=_as_float(thresholds.get("axon_timeout_seconds", 5), "axon_timeout_seconds"),
        weights_warning_blocks=(
            _as_int(thresholds["weights_warning_blocks"], "weights_warning_blocks")
            if thresholds.get("weights_warning_blocks") is not None
            else None
        ),
        weights_critical_blocks=(
            _as_int(thresholds["weights_critical_blocks"], "weights_critical_blocks")
            if thresholds.get("weights_critical_blocks") is not None
            else None
        ),
        activity_window_blocks=_as_int(
            thresholds.get("activity_window_blocks", 5000), "activity_window_blocks"
        ),
        emission_drop_percent=_as_float(
            thresholds.get("emission_drop_percent", 30), "emission_drop_percent"
        ),
        emission_history=_as_int(thresholds.get("emission_history", 5), "emission_history"),
        deregistration_bottom_n=_as_int(
            thresholds.get("deregistration_bottom_n", 5), "deregistration_bottom_n"
        ),
        rank_drop_percent=_as_float(thresholds.get("rank_drop_percent", 30), "rank_drop_percent"),
        missed_blocks=_as_int(thresholds.get("missed_blocks", 10), "missed_blocks"),
    )

    if data.get("webhook"):
        mapping = _require_mapping(data["webhook"], "webhook")
        url = str(mapping.get("url") or "").strip()
        if url:
            cfg.webhook = WebhookConfig(
                url=url,
                timeout_seconds=_as_float(mapping.get("timeout_seconds", 10), "webhook.timeout_seconds"),
            )

    cfg.apply_env_overrides()
    validate_config(cfg)
    return cfg


def validate_config(cfg: AppConfig) -> None:
    if cfg.network not in KNOWN_NETWORKS and not cfg.network.startswith(("ws://", "wss://")):
        raise ConfigError(f"network must be one of {KNOWN_NETWORKS} or a ws(s) URL")
    if cfg.provider not in KNOWN_PROVIDERS:
        raise ConfigError(f"provider must be one of {KNOWN_PROVIDERS}")
    if cfg.interval_seconds < 0:
        raise ConfigError("interval_seconds must be >= 0")
    if cfg.alerts.consecutive < 1:
        raise ConfigError("alerts.consecutive must be >= 1")
    if not cfg.targets and not cfg.http_checks and not cfg.process_checks and not cfg.local_node:
        raise ConfigError("configure at least one target, http check, process check, or local_node")
    names = [t.name for t in cfg.targets]
    if len(names) != len(set(names)):
        raise ConfigError("target names must be unique")
    path = cfg.epanicbutton.path
    if not path.startswith("/"):
        cfg.epanicbutton.path = "/" + path


def load_config(path: str | Path) -> AppConfig:
    data = load_yaml(path)
    return parse_config(data, source_path=str(path))


def demo_config(state_path: str = ".epb-monitor-demo-state.json") -> AppConfig:
    data = yaml.safe_load(DEFAULT_CONFIG_YAML)
    data["provider"] = "mock"
    data["interval_seconds"] = 0
    data["state_path"] = state_path
    data["alerts"]["rate_limit_per_minute"] = 30
    data["thresholds"]["activity_window_blocks"] = 100
    data["thresholds"]["deregistration_bottom_n"] = 2
    data["thresholds"]["axon_timeout_seconds"] = 1
    return parse_config(data, source_path="demo")


def write_default_config(path: str | Path, overwrite: bool = False) -> Path:
    dest = Path(path)
    if dest.exists() and not overwrite:
        raise ConfigError(f"{dest} already exists (pass --force to overwrite)")
    dest.write_text(DEFAULT_CONFIG_YAML, encoding="utf-8")
    return dest
