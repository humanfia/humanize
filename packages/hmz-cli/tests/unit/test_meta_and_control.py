"""Unit tests for meta, launcher, frontend, control-plane, and connector CLI commands."""

from __future__ import annotations

import importlib.metadata
import json
import sys
import types
from typing import TYPE_CHECKING, Any
from unittest import mock

import hmz.cli._internal.where as _hmz_where
from hmz.cli import main, tree

if TYPE_CHECKING:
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
    monkeypatch.setattr(_hmz_where, "at", lambda: tmp_path / "daemon.sock")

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
    monkeypatch.setattr(_hmz_where, "at", lambda: tmp_path / "daemon.sock")

    assert main(["doctor", "-t", "gpu", "--json"]) == 3
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False


def test_connector_list_and_dispatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[list[str]] = []

    import os
    import subprocess
    from pathlib import Path

    from hmz.cli._internal.reach import connector as connector_bin

    monkeypatch.setattr(
        connector_bin, "found", lambda: Path("/usr/local/bin/hmz-connector")
    )

    def fake_execve(_path: str, argv: list[str], _env: dict[str, str]) -> None:
        called.append(argv)

    def fake_run(argv: list[str], **_kwargs: Any) -> Any:
        called.append(argv)
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(os, "execve", fake_execve)
    monkeypatch.setattr(subprocess, "run", fake_run)

    assert main(["connector", "list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    by_kind = {item["kind"]: item["installed"] for item in data["connectors"]}
    assert by_kind == {"p2p": True, "stdio": True, "tcp": True}

    assert main(["connector", "stdio", "--route", "unix:"]) == 0
    assert called == [["/usr/local/bin/hmz-connector", "stdio", "--route", "unix:"]]

    # Missing hmz-connector binary exits 4 with actionable GitHub Release install hint.
    monkeypatch.setattr(connector_bin, "found", lambda: None)

    assert main(["connector", "tcp"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector is not installed" in err
    assert "releases" in err

    # Under --json, emits error schema with code 501.
    assert main(["connector", "p2p", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == 501
    assert "hmz-connector" in payload["error"]["message"]

    # Missing stdio connector exits 4 with hmz-connector hint.
    assert main(["connector", "stdio"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector is not installed" in err

    # Unknown connector exits 2.
    assert main(["connector", "unknown"]) == 2


def test_ctl_run_status_stop_and_runners(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Any
) -> None:
    assert main(["ctl", "--help"]) == 0
    assert "runners" in capsys.readouterr().out

    # ctl run execs the standalone hmz-daemon binary when installed.
    import os
    from pathlib import Path

    from hmz.cli._internal.reach import daemon as daemon_bin

    monkeypatch.setattr(daemon_bin, "found", lambda: Path("/usr/local/bin/hmz-daemon"))
    execd: list[tuple[str, list[str]]] = []

    def fake_execve(path: str, argv: list[str], _env: dict[str, str]) -> None:
        execd.append((path, argv))

    monkeypatch.setattr(os, "execve", fake_execve)
    assert main(["ctl", "run"]) == 0
    assert execd == [
        ("/usr/local/bin/hmz-daemon", ["/usr/local/bin/hmz-daemon", "run"])
    ]

    # ctl run exits 4 when hmz-daemon is absent.
    monkeypatch.setattr(daemon_bin, "found", lambda: None)
    assert main(["ctl", "run"]) == 4
    assert "hmz-daemon is not installed" in capsys.readouterr().err

    # ctl status reports not running with exit 3.
    monkeypatch.setattr(_hmz_where, "at", lambda: tmp_path / "daemon.sock")

    def _no_held(_at: object) -> dict[str, object]:
        return {}

    monkeypatch.setattr(_hmz_where, "held", _no_held)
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
    from hmz.cli._internal.reach import connector as connector_bin

    monkeypatch.setattr(connector_bin, "found", lambda: None)
    assert main(["serve", "--listen", "tcp://127.0.0.1:7777"]) == 4
    err = capsys.readouterr().err
    assert "hmz-connector is not installed" in err


def test_service_install_missing_daemon_exits_4(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.cli._internal.reach import daemon as daemon_bin

    monkeypatch.setattr(daemon_bin, "found", lambda: None)
    assert main(["service", "install", "--json"]) == 4
    payload = json.loads(capsys.readouterr().out)
    assert payload["error"]["code"] == 501
    assert "hmz-daemon" in payload["error"]["message"]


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
