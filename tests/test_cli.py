from __future__ import annotations

from pathlib import Path

from epb_monitor.cli import main


def test_init_writes_config(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "--config", "config.yaml"]) == 0
    assert (tmp_path / "config.yaml").is_file()
    assert main(["init", "--config", "config.yaml"]) == 2


def test_check_config_ok(config_file: Path):
    assert main(["check-config", "--config", str(config_file), "--demo"]) == 0


def test_check_config_invalid(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text("network: finney\n", encoding="utf-8")
    assert main(["check-config", "--config", str(path)]) == 2


def test_test_alert_dry_run(config_file: Path):
    assert main(["test-alert", "--config", str(config_file), "--dry-run"]) == 0


def test_check_requires_key_without_dry_run(config_file: Path, monkeypatch):
    monkeypatch.delenv("EPB_API_KEY", raising=False)
    assert main(["check", "--config", str(config_file)]) == 2


def test_check_demo_dry_run(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code = main(["check", "--demo", "--dry-run", "--mock-failure", "--cycles", "4"])
    assert code in {0, 1}


def test_run_demo_dry_run(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code = main(["run", "--demo", "--dry-run", "--cycles", "3"])
    assert code in {0, 1}


def test_once_alias(config_file: Path):
    assert main(["once", "--config", str(config_file), "--dry-run"]) in {0, 1}


def test_version(capsys):
    try:
        main(["--version"])
    except SystemExit as exc:
        assert exc.code == 0
    out = capsys.readouterr().out
    assert "epb-bt-monitor" in out
