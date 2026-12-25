"""Unix sockets under a temporary directory too long to hold them: a Mac's, or a fence's.

A socket path has 104 bytes on macOS, its NUL included. A Mac's `TMPDIR` spends 49 of them and
a fenced process's more, so every socket Humanize makes is checked here under one long enough
that nothing under it would fit -- and is bound, which is what refuses a path too long.
"""

from __future__ import annotations

import ast
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from hmz.coganchor import binary
from hmz.coganchor._internal.reach.unix import LONGEST
from hmz.coganchor.transport import Road, Target
from tests.support.doubles_anchor import RpcError, controlled, fakes
from tests.support.homes import setting


@pytest.fixture
def long() -> Path:
    """A temporary directory with no room under it for any socket."""
    at = Path(tempfile.gettempdir()) / ("t" * LONGEST)
    at.mkdir()
    return at


def _binds(path: str) -> None:
    assert len(path.encode()) <= LONGEST
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as held:
        held.bind(path)
    Path(path).unlink()


def test_a_native_turns_relay_binds_its_socket_however_long_its_path(
    long: Path,
) -> None:
    # Its directory is the machine directory's, never one of a temporary directory every
    # fenced program may write in, however long that leaves its socket's path: bound through
    # the directory, and reached from inside it.
    exe = binary.found()
    assert exe is not None
    environ = {k: v for k, v in os.environ.items() if k != "XDG_RUNTIME_DIR"}
    relay = subprocess.Popen(
        [str(exe), "internal", "relay", "--cli", "tix"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**environ, "TMPDIR": str(long)},
    )
    try:
        assert relay.stdout is not None
        dir_ = Path(relay.stdout.readline().decode().strip())
        sock = dir_ / "s"
        assert str(sock).startswith(str(long.resolve()))
        assert len(str(sock).encode()) > LONGEST
        assert sock.is_socket()
        assert (dir_ / "tix").is_file()
        assert (dir_ / "coganchor").resolve() == Path(exe).resolve()
        reached = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import os, socket, sys; os.chdir(sys.argv[1]); "
                    "socket.socket(socket.AF_UNIX).connect('s')"
                ),
                str(dir_),
            ],
            check=False,
            timeout=30,
        )
        assert reached.returncode == 0
    finally:
        assert relay.stdin is not None
        relay.stdin.close()
        assert relay.wait(timeout=30) == 0
    assert not dir_.exists(), "the directory goes with the relay"


def _prefix(environ: dict[str, str]) -> list[str]:
    """What `ssh` to a target with options of its own is started with, in a fresh process."""
    said = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from hmz.coganchor.transport import Road, Target\n"
                "print(list(Road.to(Target.parse('ssh://me@box?F=/dev/null&IdentityFile=/k')).prefix))"
            ),
        ],
        env=environ,
        capture_output=True,
        text=True,
        check=True,
    )
    return ast.literal_eval(said.stdout)


def test_an_ssh_control_socket_fits(long: Path) -> None:
    environ = {k: v for k, v in os.environ.items() if k != "XDG_RUNTIME_DIR"}
    environ |= {"TMPDIR": str(long), "HUMANIZE_SSH_REUSE": "on"}
    prefix = _prefix(environ)
    path = next(one for one in prefix if one.startswith("ControlPath="))
    path = path.removeprefix("ControlPath=")
    control = Path(path).parent
    assert control.name == f"hmz-ssh-{os.getuid()}"
    assert not str(control).startswith(str(long))
    assert control.stat().st_mode & 0o777 == 0o700
    # What ssh binds first, before renaming it to the path it was told: `%C` and 16 digits.
    _binds(path.replace("%C", "c" * 40) + "." + "0" * 16)


def test_an_ssh_control_directory_not_this_users_alone_is_not_shared() -> None:
    # Short enough to be used rather than passed over for `/tmp`, which this test leaves alone.
    with tempfile.TemporaryDirectory(dir="/tmp") as under:
        control = Path(under) / f"hmz-ssh-{os.getuid()}"
        control.mkdir()
        control.chmod(0o755)
        environ = os.environ | {"XDG_RUNTIME_DIR": under, "HUMANIZE_SSH_REUSE": "on"}
        prefix = _prefix(environ)
    assert not any(one.startswith("ControlPath=") for one in prefix)
    assert "ControlMaster=auto" not in prefix


@pytest.mark.parametrize(
    ("host_config", "configured"),
    [("ControlPath /custom/%C", True), ("ControlMaster auto", False), ("", False)],
)
def test_python_and_native_roads_follow_the_hosts_ssh_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_config: str, configured: bool
) -> None:
    ssh = shutil.which("ssh")
    assert ssh is not None
    config = tmp_path / "ssh config"
    config.write_text(f"Host box\n  {host_config}\n")
    target = Target("ssh", host="guest@box", port=2222, options=(("F", str(config)),))
    python = Road.to(target).prefix

    # Resolve the same file with OpenSSH in the controller. Record its first session locally.
    far = fakes(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_SSH_CONFIG_READER", ssh)
    far.fail(monkeypatch, "ssh", "session recorded")
    with controlled() as control, pytest.raises(RpcError):
        control.call("anchors.open", target=target.describe(), exports=[])
    calls = far.calls("ssh")
    assert calls
    for words in (python, *calls):
        assert ("ControlMaster=auto" in words) is not configured
        assert ("ControlPersist=120" in words) is not configured
        paths = [word for word in words if word.startswith("ControlPath=")]
        if configured:
            assert paths == []
        else:
            assert len(paths) == 1
            assert f"/hmz-ssh-{os.getuid()}/%C-" in paths[0]


def test_disabled_ssh_reuse_overrides_target_and_config_control_paths(
    tmp_path: Path,
) -> None:
    setting("ssh_reuse", value=False)
    config = tmp_path / "ssh config"
    config.write_text("Host box\n  ControlMaster auto\n  ControlPath /custom/%C\n")
    target = Target(
        "ssh", host="box", options=(("F", str(config)), ("ControlPath", "/target"))
    )
    prefix = Road.to(target).prefix
    assert prefix[:7] == (
        "ssh",
        "-o",
        "ControlPath=none",
        "-F",
        str(config),
        "-o",
        "ControlPath=/target",
    )

    dump = subprocess.run(
        [prefix[0], "-G", *prefix[1:]], check=True, capture_output=True, text=True
    )
    lines = dump.stdout.splitlines()
    assert "controlmaster auto" in lines
    assert all(
        line.lower() == "controlpath none"
        for line in lines
        if line.startswith("controlpath ")
    )


def test_the_shared_anchors_socket_is_reached_however_long_its_path(long: Path) -> None:
    try:
        program = binary.here()
    except FileNotFoundError as missing:
        pytest.skip(str(missing))
    environ = {k: v for k, v in os.environ.items() if k != "XDG_RUNTIME_DIR"}
    environ["TMPDIR"] = str(long)
    machine = long / f"hmz-{os.getuid()}"
    attached = subprocess.Popen(
        [str(program), "attach", "anchor", "--idle", "30"],
        env=environ,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert attached.stdin is not None
    assert attached.stdout is not None
    try:
        attached.stdin.write(
            b'{"jsonrpc": "2.0", "id": 1, "method": "node.hello",'
            b' "params": {"protocol": "3.0.0"}}\n'
        )
        attached.stdin.flush()
        said = json.loads(attached.stdout.readline())
        assert said["result"]["role"] == "anchor"
        assert len(str(machine / "anchor.sock").encode()) > LONGEST
        assert (machine / "anchor.sock").is_socket()
    finally:
        attached.stdin.close()
        attached.wait(timeout=30)
        record = json.loads((machine / "anchor.json").read_text())
        with contextlib.suppress(ProcessLookupError):
            os.kill(record["pid"], signal.SIGTERM)
