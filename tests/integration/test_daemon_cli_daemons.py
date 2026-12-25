"""`hmz runtime` and `hmz remote` against real daemons, and `--daemon`.

This machine's daemon is the test's own, started by the first command that asks it. The other
machine is `hmz daemon serve` under a home of its own, listening on a TCP port of loopback once
`hmz secret create` made it a secret: kept in the registry under a name with that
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
from tests.support.doubles_daemon import hosting, project, serve_tcp, until
from tests.support.homes import places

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
    assert _said(capsys, "machine", "list")["machines"] == []
    drivers = _said(capsys, "machine", "drivers")["env_drivers"]
    assert {"ssh", "docker"} <= {one["id"] for one in drivers}
    line = ["machine", "add", "ssh", "box", "host=10.0.0.7", "port=2222"]
    line += ["options=Compression=yes", "workdir=/srv/x", "fallback=docker:lab"]

    assert cli.main(line) == 0
    assert capsys.readouterr().out == "Saved\n"

    shown = _said(capsys, "machine", "show", "ssh", "box")
    assert (shown["driver"], shown["name"]) == ("ssh", "box")
    assert shown["fields"]["made"] == "typed"
    assert shown["fields"]["host"] == "10.0.0.7"
    assert shown["fields"]["port"] == 2222
    assert shown["fields"]["options"] == {"Compression": "yes"}
    assert (shown["fields"]["workdir"], shown["fields"]["fallback"]) == (
        "/srv/x",
        ["docker:lab"],
    )
    assert cli.main(["machine", "list"]) == 0
    # Kept as it was given: how it was made is said only by one an import made.
    assert capsys.readouterr().out.splitlines()[1].split() == ["ssh", "box"]

    # Written again it is refused, in the daemon's words; replaced, it keeps what was unsaid.
    assert cli.main(line) == 1
    assert "box" in capsys.readouterr().err
    after = _said(capsys, "machine", "add", "ssh", "box", "--replace", "user=me")
    (box,) = after["machines"]
    config = box["config"]
    assert (config["host"], config["port"], config["user"]) == ("10.0.0.7", 2222, "me")
    assert box["workdir"] == "/srv/x"

    # What the driver's Config does not take is refused in its own words.
    assert cli.main(["machine", "add", "ssh", "bad", "port=many"]) == 1
    assert "port" in capsys.readouterr().err
    assert cli.main(["machine", "add", "ssh", "bad", "colour=red"]) == 1
    assert "colour" in capsys.readouterr().err
    assert cli.main(["machine", "add", "nope", "bad"]) == 1
    assert "nope is not a" in capsys.readouterr().err

    assert _said(capsys, "machine", "rm", "ssh", "box") == {"machines": []}
    assert cli.main(["machine", "rm", "ssh", "box"]) == 1
    err = capsys.readouterr().err
    assert "hmz machine rm:" in err
    assert "box" in err
    assert cli.main(["machine", "check", "ssh", "box"]) == 1
    capsys.readouterr()


def test_the_hosts_of_the_ssh_config_are_discovered_and_imported(
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = Path.home() / ".ssh" / "config"
    config.parent.mkdir(exist_ok=True)
    config.write_text("Host gpu-box\n  User me\n  Port 2222\n", encoding="utf-8")

    found = _said(capsys, "machine", "discover", "ssh")["found"]
    assert [(one["name"], one["saved"]) for one in found] == [("gpu-box", False)]

    assert cli.main(["machine", "import", "ssh", "gpu-box"]) == 0
    assert capsys.readouterr().out == "Imported\n"
    listed = _said(capsys, "machine", "list")["machines"]
    assert [(one["driver"], one["name"], one["config"]["made"]) for one in listed] == [
        ("ssh", "gpu-box", "imported")
    ]
    found = _said(capsys, "machine", "discover", "ssh")["found"]
    assert found[0]["saved"] is True
    assert cli.main(["machine", "import", "ssh", "nowhere"]) == 1
    assert "nowhere" in capsys.readouterr().err


@dataclasses.dataclass(frozen=True)
class _Served:
    """`hmz daemon serve` under a home of its own: its environment, port and first secret."""

    env: dict[str, str]
    port: int
    secret: str

    def secrets(self, *line: str) -> subprocess.CompletedProcess[str]:
        """One `hmz secret` command, asked of it over its socket."""
        return _secrets(self.env, *line)


def _secrets(env: dict[str, str], *line: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "hmz", "secret", *line],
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
    # Its machine directory in that `TMPDIR`, as another daemon's, never in this one's.
    there.pop("XDG_RUNTIME_DIR", None)
    serving = serve_tcp(there, tmp_path)
    try:
        assert serving.stdout is not None
        # Up before anything else asks for it, or the asking starts a daemon of its own.
        mine = subprocess.run(
            [
                sys.executable,
                "-c",
                "from hmz.daemon._internal.places import machine; print(machine())",
            ],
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
        made = _secrets(there, "create", "laptop", "--json")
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
    assert _said(capsys, "remote", "list") == {
        "daemons": [{"name": "local", "routes": ["unix:"], "secret": False}]
    }
    assert cli.main(["machine", "list", "--target", "lab"]) == 1
    assert capsys.readouterr().err == (
        "hmz machine list: No daemon is kept under the name lab.\n"
    )

    # Without its secret, the route is refused and nothing is written.
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert cli.main(["remote", "add", "lab", route]) == 1
    assert capsys.readouterr().err == (
        f"hmz remote add: {route} needs the secret of the daemon it reaches.\n"
    )

    monkeypatch.setattr("sys.stdin", io.StringIO(f"{served.secret}\n"))
    added = _said(capsys, "remote", "add", "lab", route)
    assert added == {"name": "lab", "routes": [route], "secret": True}
    assert _said(capsys, "remote", "list")["daemons"][1] == added
    assert _said(capsys, "remote", "show", "lab") == added | {
        "state": None,
        "version": None,
    }
    assert cli.main(["remote", "list"]) == 0
    assert served.secret not in capsys.readouterr().out

    # What is written there is written there alone.
    line = ["machine", "add", "ssh", "far-box", "host=10.0.0.9"]
    assert cli.main([*line, "--target", "lab"]) == 0
    capsys.readouterr()
    assert [
        one["name"]
        for one in _said(capsys, "machine", "list", "--target", "lab")["machines"]
    ] == ["far-box"]
    assert _said(capsys, "machine", "list")["machines"] == []

    shown = _said(capsys, "remote", "show", "lab", "--connect")
    assert shown["state"] == "up"
    assert shown["version"]

    with Client.named("lab") as client:
        assert client.device == "laptop"
        assert [one.name for one in client.runtimes.list().runtimes] == ["far-box"]
    with pytest.raises(LookupError):
        Client.named("nowhere")

    # Its secrets are managed over its socket alone, never over the route of one.
    assert cli.main(["secret", "list", "--target", "lab", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 403, "message": "Secrets are managed over a trusted route."}
    }

    # Revoked there, the secret lets nobody in.
    assert served.secrets("revoke", "laptop").returncode == 0
    assert cli.main(["machine", "list", "--target", "lab"]) != 0
    capsys.readouterr()

    # A name taken is kept as it is; removed, it names nothing.
    assert cli.main(["remote", "add", "lab", "ssh://elsewhere"]) == 1
    assert capsys.readouterr().err == "hmz remote add: There is already a daemon lab.\n"
    assert _said(capsys, "remote", "rm", "lab") == {"name": "lab"}
    assert cli.main(["machine", "list", "--target", "lab"]) == 1
    capsys.readouterr()


def test_a_daemon_added_by_a_route_that_reaches_nothing_cannot_be_reached(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "abcd-efgh-ijkl-mnop-qrst-uvwx-yz23-4567"
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{secret}\n"))
    assert cli.main(["remote", "add", "far", "tcp://127.0.0.1:1"]) == 0
    assert capsys.readouterr().out == "Added\n"

    assert cli.main(["machine", "list", "--target", "far", "--json"]) == 3
    said = capsys.readouterr()
    assert json.loads(said.out)["error"]["code"] == 503
    assert said.err == ""
