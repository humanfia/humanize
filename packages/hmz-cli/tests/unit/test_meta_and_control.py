"""Unit tests for meta, launcher, frontend, control-plane, and connector CLI commands."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import itertools
import json
import os
import signal
import subprocess
import sys
import threading
import types
from typing import TYPE_CHECKING, Any
from unittest import mock

import hmz.where
from hmz.cli import main, tree

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_version_text_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("hmz ")
    assert "Python" in out

    assert main(["version", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "version" in data
    assert "python" in data
    assert isinstance(data["packages"], dict)


def test_doctor_json_reports_checks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    fake_client = mock.MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    monkeypatch.setattr(
        "hmz.sdk.client.Client.local", mock.Mock(return_value=fake_client)
    )
    monkeypatch.setattr(hmz.where, "at", lambda: tmp_path / "daemon.sock")

    assert main(["doctor", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    names = {c["name"] for c in data["checks"]}
    assert {
        "packages",
        "connectors",
        "sockets",
        "coganchor",
        "service",
        "controller",
    } <= names


def test_doctor_unreachable_target_exits_3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    monkeypatch.setattr(
        "hmz.sdk.client.Client.named",
        mock.Mock(side_effect=OSError("connection refused")),
    )
    monkeypatch.setattr(hmz.where, "at", lambda: tmp_path / "daemon.sock")

    assert main(["doctor", "-t", "gpu", "--json"]) == 3
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False


def test_connector_list_and_dispatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[list[str]] = []

    class FakeEP:
        name = "stdio"
        value = "hmz.connector_stdio:main"

        def load(self) -> Any:
            def _entry(argv: list[str]) -> int:
                called.append(argv)
                return 0

            return _entry

    def fake_entry_points(*, group: str = "") -> list[Any]:
        if group == "hmz.connectors":
            return [FakeEP()]
        return []

    monkeypatch.setattr(importlib.metadata, "entry_points", fake_entry_points)

    assert main(["connector", "list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    by_kind = {item["kind"]: item["installed"] for item in data["connectors"]}
    assert by_kind == {"p2p": False, "stdio": True, "tcp": False}

    assert main(["connector", "stdio", "--route", "unix:"]) == 0
    assert called == [["--route", "unix:"]]

    # Missing known connector exits 4 with actionable install hint.
    assert main(["connector", "tcp"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector-tcp is not installed" in err
    assert "uv tool install 'hmz[tcp]'" in err

    # Under --json, emits error schema with code 501.
    assert main(["connector", "p2p", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == 501
    assert "hmz-connector-p2p" in payload["error"]["message"]
    assert "uv tool install 'hmz[p2p]'" in payload["error"]["message"]

    # Missing stdio connector exits 4 with hmz[stdio] hint.
    def no_entry_points(*, group: str = "") -> list[Any]:
        return []

    monkeypatch.setattr(importlib.metadata, "entry_points", no_entry_points)
    assert main(["connector", "stdio"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector-stdio is not installed" in err
    assert "uv tool install 'hmz[stdio]'" in err

    # Unknown connector exits 2.
    assert main(["connector", "unknown"]) == 2


def test_ctl_run_status_stop_and_runners(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    assert main(["ctl", "--help"]) == 0
    assert "runners" in capsys.readouterr().out

    # ctl run delegates to hmz.daemon.serving.serve when installed.
    fake_serving = types.ModuleType("hmz.daemon.serving")
    serve_mock = mock.Mock(return_value=0)
    fake_serving.__dict__["serve"] = serve_mock
    monkeypatch.setitem(sys.modules, "hmz.daemon.serving", fake_serving)
    assert main(["ctl", "run"]) == 0
    serve_mock.assert_called_once_with()

    # ctl run exits 4 when hmz.daemon.serving is absent.
    monkeypatch.setitem(sys.modules, "hmz.daemon.serving", None)
    assert main(["ctl", "run"]) == 4
    assert "hmz-daemon is not installed" in capsys.readouterr().err

    # ctl status reports not running with exit 3.
    monkeypatch.setattr(hmz.where, "at", lambda: tmp_path / "daemon.sock")

    def _no_held(_at: object) -> dict[str, object]:
        return {}

    monkeypatch.setattr(hmz.where, "held", _no_held)
    assert main(["ctl", "status", "--json"]) == 3
    status = json.loads(capsys.readouterr().out)
    assert status["running"] is False

    # ctl stop when not running exits 3.
    assert main(["ctl", "stop", "--json"]) == 3
    assert json.loads(capsys.readouterr().out)["error"]["code"] == 503

    # ctl runners lists hosts from controller.
    fake_client = mock.MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    fake_client.hosts.list.return_value = [
        types.SimpleNamespace(
            workspace="/w", slot="", pid=123, started="2026-01-01T00:00:00Z"
        )
    ]
    fake_client.hosts.running.return_value = []
    monkeypatch.setattr(
        "hmz.sdk.client.Client.local", mock.Mock(return_value=fake_client)
    )
    assert main(["ctl", "runners", "--json"]) == 0
    runners = json.loads(capsys.readouterr().out)["runners"]
    assert len(runners) == 1
    assert runners[0]["workspace"] == "/w"


def test_serve_missing_connector_for_explicit_listen_exits_4(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _no_eps(*, group: str = "") -> list[object]:
        return []

    monkeypatch.setattr(importlib.metadata, "entry_points", _no_eps)
    assert main(["serve", "--listen", "tcp://127.0.0.1:7777"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector-tcp is not installed" in err


def test_serve_without_a_daemon_to_start_goes_on_beside_anothers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-serve(1): it exits 4 only where the controller is required and not installed."""

    def absent(name: str) -> None:
        # As the import system does where the package holding a module is not there.
        if name.count(".") > 1:
            raise ModuleNotFoundError(name)

    monkeypatch.setattr(importlib.util, "find_spec", absent)
    monkeypatch.setattr(hmz.where, "connects", mock.Mock())
    held = mock.Mock(return_value={})
    monkeypatch.setattr(hmz.where, "held", held)
    assert main(["serve"]) == 4
    assert "hmz-daemon is not installed" in capsys.readouterr().err

    # Another's runs as it starts, and ends before it looks again.
    held.side_effect = itertools.chain([{"pid": os.getpid()}], itertools.repeat({}))
    ends = threading.Timer(6.0, os.kill, (os.getpid(), signal.SIGTERM))
    ends.start()
    try:
        assert main(["serve"]) == 0
    finally:
        ends.cancel()


def test_service_install_missing_daemon_exits_4(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "hmz.daemon.serving", None)
    assert main(["service", "install", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == 501
    assert "hmz-daemon" in payload["error"]["message"]


def test_the_login_service_leaves_the_runners_where_it_ends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """hmz-ctl(1): runners go on through a restart of the controller.

    systemd ends all that is left of a unit as the unit ends, runners too, unless the unit
    says to end its own process alone.
    """
    from hmz.cli import service

    program = tmp_path / "hmz"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    unit = tmp_path / "hmz-daemon.service"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "argv", [str(program)])
    monkeypatch.setitem(
        sys.modules, "hmz.daemon.serving", types.ModuleType("hmz.daemon.serving")
    )
    monkeypatch.setattr(hmz.where, "configured", lambda: tmp_path)
    monkeypatch.setattr(hmz.where, "unit_path", mock.Mock(return_value=unit))
    done = subprocess.CompletedProcess[str]([], 0, "", "")
    monkeypatch.setattr(service.subprocess, "run", mock.Mock(return_value=done))

    assert main(["service", "install"]) == 0

    _, _, serves = unit.read_text().partition("[Service]\n")
    assert "KillMode=process" in serves.partition("\n\n")[0].splitlines()


def test_entry_point_command_dispatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class CustomEP:
        name = "hello-plugin"
        value = "custom:run"

        def load(self) -> Any:
            def _run(argv: list[str]) -> int:
                sys.stdout.write(f"plugin:{','.join(argv)}\n")
                return 0

            return _run

    def fake_entry_points(*, group: str = "") -> list[Any]:
        if group == "hmz.commands":
            return [CustomEP()]
        return []

    monkeypatch.setattr(importlib.metadata, "entry_points", fake_entry_points)
    assert main(["hello-plugin", "a", "b"]) == 0
    assert capsys.readouterr().out == "plugin:a,b\n"


def test_remote_ping(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_client = mock.MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    fake_client.version = "0.5.0"
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=fake_client))

    assert main(["remote", "ping", "local", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["name"] == "local"
    assert data["ok"] is True
    assert data["version"] == "0.5.0"
    assert isinstance(data["latency_ms"], float)
