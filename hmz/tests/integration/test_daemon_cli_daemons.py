"""`hmz runtimes` and `hmz daemons` against real daemons, and `--daemon`.

This machine's daemon is the test's own, started by the first command that asks it. The other
machine is `hmz daemon serve` under a home of its own, listening on a TCP port of loopback once
`hmz daemon secrets generate` made it a secret: kept in the registry under a name with that
secret, read from standard input, and asked by that name with `--daemon` and with
`Client.named` until the secret is revoked.
"""

from __future__ import annotations

import dataclasses
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from hmz import cli
from hmz.sdk.client import Client
from tests.homes import places
from tests.integration.doubles_daemon import hosting, project, until

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = [pytest.mark.timeout(180)]


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    with hosting():
        yield at


def _said(capsys: pytest.CaptureFixture[str], *line: str) -> Any:
    """What one command answers under `--json`, having done what it was asked."""
    capsys.readouterr()
    assert cli.main([*line, "--json"]) == 0, capsys.readouterr()
    return json.loads(capsys.readouterr().out)


def test_a_runtime_is_written_shown_changed_and_removed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _said(capsys, "runtimes", "list")["runtimes"] == []
    backends = _said(capsys, "runtimes", "backends")["backends"]
    assert {"ssh", "docker"} <= {one["id"] for one in backends}
    line = ["runtimes", "add", "ssh", "box", "host=10.0.0.7", "port=2222"]
    line += ["options=Compression=yes", "workdir=/srv/x", "fallback=docker:lab"]

    assert cli.main(line) == 0
    assert capsys.readouterr().out == "Saved\n"

    shown = _said(capsys, "runtimes", "show", "ssh", "box")
    assert (shown["backend"], shown["name"]) == ("ssh", "box")
    assert shown["fields"]["made"] == "typed"
    assert shown["fields"]["host"] == "10.0.0.7"
    assert shown["fields"]["port"] == 2222
    assert shown["fields"]["options"] == {"Compression": "yes"}
    assert (shown["fields"]["workdir"], shown["fields"]["fallback"]) == (
        "/srv/x",
        ["docker:lab"],
    )
    assert cli.main(["runtimes", "list"]) == 0
    # Kept as it was given: how it was made is said only by one an import made.
    assert capsys.readouterr().out.splitlines()[1].split() == ["ssh", "box"]

    # Written again it is refused, in the daemon's words; replaced, it keeps what was unsaid.
    assert cli.main(line) == 1
    assert "box" in capsys.readouterr().err
    after = _said(capsys, "runtimes", "add", "ssh", "box", "--replace", "user=me")
    (box,) = after["runtimes"]
    config = box["config"]
    assert (config["host"], config["port"], config["user"]) == ("10.0.0.7", 2222, "me")
    assert box["workdir"] == "/srv/x"

    # What the backend's Config does not take is refused in its own words.
    assert cli.main(["runtimes", "add", "ssh", "bad", "port=many"]) == 1
    assert "port" in capsys.readouterr().err
    assert cli.main(["runtimes", "add", "ssh", "bad", "colour=red"]) == 1
    assert "colour" in capsys.readouterr().err
    assert cli.main(["runtimes", "add", "nope", "bad"]) == 1
    assert "nope is not a runtime backend" in capsys.readouterr().err

    assert _said(capsys, "runtimes", "remove", "ssh", "box") == {"runtimes": []}
    assert cli.main(["runtimes", "remove", "ssh", "box"]) == 1
    assert capsys.readouterr().err == (
        "hmz runtimes remove: There is no ssh runtime called box.\n"
    )
    assert cli.main(["runtimes", "check", "ssh", "box"]) == 1
    capsys.readouterr()


def test_the_hosts_of_the_ssh_config_are_discovered_and_imported(
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = Path.home() / ".ssh" / "config"
    config.parent.mkdir(exist_ok=True)
    config.write_text("Host gpu-box\n  User me\n  Port 2222\n", encoding="utf-8")

    found = _said(capsys, "runtimes", "discover", "ssh")["found"]
    assert [(one["name"], one["saved"]) for one in found] == [("gpu-box", False)]

    assert cli.main(["runtimes", "import", "ssh", "gpu-box"]) == 0
    assert capsys.readouterr().out == "Imported\n"
    listed = _said(capsys, "runtimes", "list")["runtimes"]
    assert [(one["backend"], one["name"], one["config"]["made"]) for one in listed] == [
        ("ssh", "gpu-box", "imported")
    ]
    found = _said(capsys, "runtimes", "discover", "ssh")["found"]
    assert found[0]["saved"] is True
    assert cli.main(["runtimes", "import", "ssh", "nowhere"]) == 1
    assert "nowhere" in capsys.readouterr().err


@dataclasses.dataclass(frozen=True)
class _Served:
    """`hmz daemon serve` under a home of its own: its environment, port and first secret."""

    env: dict[str, str]
    port: int
    secret: str

    def secrets(self, *line: str) -> subprocess.CompletedProcess[str]:
        """One `hmz daemon secrets` command, asked of it over its socket."""
        return _secrets(self.env, *line)


def _secrets(env: dict[str, str], *line: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "hmz", "daemon", "secrets", *line],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def served(tmp_path: Path) -> Iterator[_Served]:
    """The daemon of another machine: one under a home of its own, listening on loopback.

    Its TCP listener opens once it has a secret, which it is made over its socket.
    """
    there = dict(
        os.environ,
        **places(tmp_path / "served"),
        # Short, as a socket's path under it must be.
        TMPDIR=tempfile.mkdtemp(prefix="s", dir=os.environ["TMPDIR"]),
    )
    serving = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "hmz",
            "daemon",
            "serve",
            "--listen",
            "tcp://127.0.0.1:0",
        ],
        env=there,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert serving.stdout is not None
        # Up before anything else asks for it, or the asking starts a daemon of its own.
        mine = subprocess.run(
            [sys.executable, "-c", "import hmz; print(hmz.machine())"],
            env=there,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        assert until(
            lambda: all(
                (Path(mine) / one).exists() for one in ("daemon.json", "daemon.sock")
            )
        )
        made = _secrets(there, "generate", "laptop", "--json")
        assert made.returncode == 0, made.stderr
        secret = json.loads(made.stdout)["secret"]
        said = serving.stdout.readline()
        assert "listening on tcp://" in said
        yield _Served(there, int(said.strip().rsplit(":", 1)[1]), secret)
    finally:
        serving.terminate()
        serving.wait(10)


def test_another_daemon_is_kept_with_its_secret_and_asked_by_its_name(
    served: _Served,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    route = f"tcp://127.0.0.1:{served.port}"
    assert _said(capsys, "daemons", "list") == {
        "daemons": [{"name": "local", "routes": ["unix:"], "secret": False}]
    }
    assert cli.main(["runtimes", "list", "--daemon", "lab"]) == 1
    assert capsys.readouterr().err == (
        "hmz runtimes list: No daemon is kept under the name lab.\n"
    )

    # Without its secret, the route is refused and nothing is written.
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cli.main(["daemons", "add", "lab", route]) == 1
    assert capsys.readouterr().err == (
        f"hmz daemons add: {route} needs the secret of the daemon it reaches.\n"
    )

    monkeypatch.setattr("sys.stdin", io.StringIO(f"{served.secret}\n"))
    added = _said(capsys, "daemons", "add", "lab", route)
    assert added == {"name": "lab", "routes": [route], "secret": True}
    assert _said(capsys, "daemons", "list")["daemons"][1] == added
    assert _said(capsys, "daemons", "show", "lab") == added | {
        "state": None,
        "version": None,
    }
    assert cli.main(["daemons", "list"]) == 0
    assert served.secret not in capsys.readouterr().out

    # What is written there is written there alone.
    line = ["runtimes", "add", "ssh", "far-box", "host=10.0.0.9"]
    assert cli.main([*line, "--daemon", "lab"]) == 0
    capsys.readouterr()
    assert [
        one["name"]
        for one in _said(capsys, "runtimes", "list", "--daemon", "lab")["runtimes"]
    ] == ["far-box"]
    assert _said(capsys, "runtimes", "list")["runtimes"] == []

    shown = _said(capsys, "daemons", "show", "lab", "--connect")
    assert shown["state"] == "up"
    assert shown["version"]

    with Client.named("lab") as client:
        assert client.device == "laptop"
        assert [one.name for one in client.runtimes.list().runtimes] == ["far-box"]
    with pytest.raises(LookupError):
        Client.named("nowhere")

    # Its secrets are managed over its socket alone, never over the route of one.
    assert cli.main(["daemon", "secrets", "list", "--daemon", "lab", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 403, "message": "Secrets are managed over a trusted route."}
    }

    # Revoked there, the secret lets nobody in.
    assert served.secrets("revoke", "laptop").returncode == 0
    assert cli.main(["runtimes", "list", "--daemon", "lab"]) != 0
    capsys.readouterr()

    # A name taken is kept as it is; removed, it names nothing.
    assert cli.main(["daemons", "add", "lab", "ssh://elsewhere"]) == 1
    assert (
        capsys.readouterr().err == "hmz daemons add: There is already a daemon lab.\n"
    )
    assert _said(capsys, "daemons", "remove", "lab") == {"name": "lab"}
    assert cli.main(["runtimes", "list", "--daemon", "lab"]) == 1
    capsys.readouterr()


def test_a_daemon_added_by_a_route_that_reaches_nothing_cannot_be_reached(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{secret}\n"))
    assert cli.main(["daemons", "add", "far", "tcp://127.0.0.1:1"]) == 0
    assert capsys.readouterr().out == "Added\n"

    assert cli.main(["runtimes", "list", "--daemon", "far", "--json"]) == 3
    said = capsys.readouterr()
    assert json.loads(said.out)["error"]["code"] == 503
    assert said.err == ""
