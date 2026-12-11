from __future__ import annotations

import pytest
import os
import subprocess
import sys
from pathlib import Path


def load_cli(monkeypatch, tmp_path):
    import deploy.gaze as cli

    monkeypatch.setattr(cli, "ROOT", tmp_path / "app" / "gaze")
    monkeypatch.setattr(cli, "CONFIG", tmp_path / "config" / "gaze")
    monkeypatch.setattr(cli, "DATA", tmp_path / "data" / "gaze")
    monkeypatch.setattr(cli, "ENV", cli.CONFIG / "gaze.env")
    return cli


def test_config_write_is_private_and_atomic(monkeypatch, tmp_path):
    cli = load_cli(monkeypatch, tmp_path)
    cli.save_config({"API_PORT": "8123", "GAZE_DATA_DIR": str(cli.DATA)})
    assert cli.config()["API_PORT"] == "8123"
    if os.name != "nt":
        assert (cli.CONFIG / "gaze.env").stat().st_mode & 0o777 == 0o600
    assert not (cli.CONFIG / "gaze.tmp").exists()


def test_missing_configuration_fails_closed(monkeypatch, tmp_path):
    cli = load_cli(monkeypatch, tmp_path)
    with pytest.raises(SystemExit):
        cli.config()


def test_deletion_paths_reject_overlap(monkeypatch, tmp_path):
    cli = load_cli(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "DATA", cli.ROOT / "data")
    with pytest.raises(SystemExit):
        cli.safe_deletion_paths()


def test_deletion_paths_accept_separate_managed_directories(monkeypatch, tmp_path):
    cli = load_cli(monkeypatch, tmp_path)
    cli.safe_deletion_paths()


def test_status_reports_partially_running_components_as_error(monkeypatch, tmp_path, capsys):
    cli = load_cli(monkeypatch, tmp_path)
    cli.save_config({"API_PORT": "18080"})
    monkeypatch.setattr(cli, "compose", lambda *a, **k: subprocess.CompletedProcess(a, 0, "api\n", ""))
    monkeypatch.setattr(cli, "health", lambda *_: (True, ""))
    with pytest.raises(SystemExit):
        cli.status()
    assert "not healthy" in capsys.readouterr().err


def test_reset_password_handles_crlf_from_docker_compose(monkeypatch, tmp_path):
    from app.auth_models import AuthStore, verify_password

    cli = load_cli(monkeypatch, tmp_path)
    database = tmp_path / "gaze.sqlite3"
    store = AuthStore(str(database))
    store.initialize("original-password-123")
    password = "replacement-password-123"
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: password)
    monkeypatch.setattr(cli, "running", lambda: True)

    def compose(*args, **kwargs):
        assert args[:3] == ("exec", "-T", "api")
        script = args[-1].replace("/service/backend", (Path(__file__).resolve().parents[1] / "backend").as_posix())
        script = script.replace("sqlite:////data/gaze.sqlite3", database.as_posix())
        return subprocess.run(
            [sys.executable, "-c", script],
            input=kwargs["input_data"].replace("\n", "\r\n"),
            text=True,
            capture_output=True,
        )

    monkeypatch.setattr(cli, "compose", compose)
    cli.reset_password()
    assert verify_password(password, store.password_hash())
    assert not verify_password(password + "\r", store.password_hash())
