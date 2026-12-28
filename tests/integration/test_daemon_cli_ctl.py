"""`hmz ctl status` of a controller that runs, and of one that listens and says nothing."""

from __future__ import annotations

import json
import os
import socket
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli import main
from hmz.sdk._internal import where
from hmz.sdk._internal.places import machine
from hmz.sdk.client import Client
from tests.support.doubles_daemon import hosting, project

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [
    pytest.mark.timeout(90),
]


def _status(capsys: pytest.CaptureFixture[str], *, ends: int = 0) -> Any:
    ended = main(["ctl", "status", "--json"])
    out = capsys.readouterr().out
    assert ended == ends, out
    return json.loads(out)


def test_status_says_what_its_page_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-ctl(1): running, its pid, version, socket paths, and active host count."""
    sockets = {
        "socket": str(machine() / where.SOCKET),
        "ingress": str(machine() / where.INGRESS),
    }
    nothing = {"pid": None, "version": None, "runners": None, "active": None}
    assert _status(capsys, ends=3) == {"running": False, **nothing, **sockets}

    workspace = project(tmp_path, monkeypatch)
    with hosting(), Client.local() as client:
        pid = where.held(machine())["pid"]
        runs = {"running": True, "pid": pid, "version": client.version, **sockets}
        assert client.version
        assert _status(capsys) == {**runs, "runners": 0, "active": 0}

        client.hosts.open(str(workspace))
        assert _status(capsys) == {**runs, "runners": 1, "active": 0}

        assert main(["ctl", "status"]) == 0
        first, *rest = capsys.readouterr().out.splitlines()
        assert first == f"running (pid {pid}) at {sockets['socket']}"
        assert [one.split(maxsplit=1) for one in rest] == [
            ["version", client.version],
            ["ingress", sockets["ingress"]],
            ["runners", "1 (0 active)"],
        ]


def test_status_of_one_that_says_nothing_is_not_that_of_one_that_does_not_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-ctl(1): 3 where its "controller socket exists but did not respond in time"."""
    monkeypatch.setattr("hmz.sdk._internal.reach.OPENING", 1.0)
    at = machine()
    (at / where.RECORD).write_text(json.dumps({"pid": os.getpid()}))
    with socket.socket(socket.AF_UNIX) as listening:
        listening.bind(str(at / where.SOCKET))
        listening.listen()
        error = _status(capsys, ends=3)["error"]
        assert error["code"] == 504
        assert main(["ctl", "status"]) == 3
    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == "hmz ctl status: local controller did not respond in time\n"
