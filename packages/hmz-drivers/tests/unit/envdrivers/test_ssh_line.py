"""How the ssh driver shares its connections: `ssh_driver.line`, with `ssh -G` stood in for."""

from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest

from tests.support.homes import setting

SOURCE = Path(__file__).parents[3] / "ssh" / "ssh_driver" / "line.py"

#: The longest path a Unix socket is bound by on any machine: a Mac's.
LONGEST = 103

type Line = Callable[..., list[str]]


@pytest.fixture
def configured() -> list[str]:
    """What the user's ssh config says of the host, as `ssh -G` prints it; a test adds to it."""
    return ["hostname h", "controlmaster false"]


@pytest.fixture
def over_there(monkeypatch: pytest.MonkeyPatch, configured: list[str]) -> Line:
    """The driver's own, of a process that has reached no host yet."""
    spec = importlib.util.spec_from_file_location("ssh_line_alone", SOURCE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def dumped(argv: Sequence[str], **_: object) -> bytes:
        assert argv[:2] == ["ssh", "-G"]
        if not configured:
            raise subprocess.CalledProcessError(255, list(argv))
        return "\n".join(configured).encode()

    monkeypatch.setattr(module, "check_output", dumped)
    return module.over_there


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A runtime directory short enough for a socket, which the test's own is not."""
    with tempfile.TemporaryDirectory(dir="/tmp") as under:
        monkeypatch.setenv("XDG_RUNTIME_DIR", under)
        yield Path(under)


def _controls(line: Sequence[str]) -> list[str]:
    """The control paths a line tells ssh, in order: it keeps the first."""
    said = "ControlPath="
    return [one.removeprefix(said) for one in line if one.startswith(said)]


def test_connections_are_shared_in_a_directory_of_this_users_alone(
    over_there: Line, runtime: Path
) -> None:
    control = runtime / f"hmz-ssh-{os.getuid()}"

    line = over_there("me@h", 2222, (), ["true"])

    assert _controls(line) == [f"{control}/%C"]
    assert {"ControlMaster=auto", "ControlPersist=120"} <= set(line)
    assert line[-4:] == ["-p", "2222", "me@h", "exec true"]
    assert control.stat().st_mode & 0o777 == 0o700
    # One reached otherwise has a socket of its own.
    (keyed,) = _controls(over_there("me@h", 0, (("IdentityFile", "/k"),), ["true"]))
    (jumped,) = _controls(over_there("me@h", 0, (("ProxyJump", "j"),), ["true"]))
    assert keyed.startswith(f"{control}/%C-")
    assert jumped.startswith(f"{control}/%C-")
    assert keyed != jumped


def test_a_control_socket_fits_however_long_the_runtime_directory_is(
    over_there: Line, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = tmp_path / ("t" * LONGEST)
    long.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(long))

    (path,) = _controls(over_there("h", 0, (("IdentityFile", "/k"),), ["true"]))

    control = Path(path).parent
    assert control.name == f"hmz-ssh-{os.getuid()}"
    assert not control.is_relative_to(long)
    assert control.stat().st_mode & 0o777 == 0o700
    # What ssh binds first, before renaming it to the path it was told: `%C` and 16 digits.
    bound = path.replace("%C", "c" * 40) + "." + "0" * 16
    assert len(bound.encode()) <= LONGEST
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as held:
        held.bind(bound)
    Path(bound).unlink()


@pytest.mark.parametrize("mode", [0o755, 0o710, 0o701, 0o777])
def test_a_control_directory_others_may_enter_is_not_used(
    over_there: Line, runtime: Path, mode: int
) -> None:
    control = runtime / f"hmz-ssh-{os.getuid()}"
    control.mkdir()
    control.chmod(mode)

    line = over_there("h", 0, (), ["true"])

    assert _controls(line) == []
    assert "ControlMaster=auto" not in line


def test_a_control_directory_of_another_user_is_not_used(
    over_there: Line, runtime: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    another = os.getuid() + 1
    (runtime / f"hmz-ssh-{another}").mkdir(mode=0o700)
    monkeypatch.setattr(os, "getuid", lambda: another)

    line = over_there("h", 0, (), ["true"])

    assert _controls(line) == []
    assert "ControlMaster=auto" not in line


def test_a_control_directory_that_is_a_link_is_not_used(
    over_there: Line, runtime: Path
) -> None:
    (runtime / "there").mkdir(mode=0o700)
    (runtime / f"hmz-ssh-{os.getuid()}").symlink_to("there")

    assert _controls(over_there("h", 0, (), ["true"])) == []


@pytest.mark.parametrize(
    ("says", "shares"),
    [
        (["controlpath /custom/%C"], False),
        (["controlpath none"], True),
        ([], True),
        (None, True),
    ],
    ids=["a path", "none", "nothing", "unread"],
)
def test_the_hosts_own_control_path_is_followed(
    over_there: Line,
    configured: list[str],
    runtime: Path,
    says: list[str] | None,
    shares: bool,
) -> None:
    if says is None:
        configured.clear()
    configured += says or []

    line = over_there("h", 0, (), ["true"])

    assert (_controls(line) != []) is shares
    assert ("ControlMaster=auto" in line) is shares
    assert ("ControlPersist=120" in line) is shares


@pytest.mark.parametrize(
    "option",
    [("ControlPath", "/target"), ("controlmaster", "no"), ("ControlMaster", "false")],
)
def test_what_a_machine_says_of_sharing_is_followed(
    over_there: Line, runtime: Path, option: tuple[str, str]
) -> None:
    line = over_there("h", 0, (option,), ["true"])

    assert _controls(line) == [
        value for key, value in (option,) if key == "ControlPath"
    ]
    assert "ControlMaster=auto" not in line


def test_nothing_is_shared_once_the_settings_say_so_whatever_the_machine_says(
    over_there: Line, runtime: Path
) -> None:
    setting("ssh_reuse", value=False)

    line = over_there("h", 0, (("F", "/cfg"), ("ControlPath", "/target")), ["true"])

    # Ahead of any other: ssh keeps the first it is told.
    assert line[:7] == [
        "ssh",
        "-o",
        "ControlPath=none",
        "-F",
        "/cfg",
        "-o",
        "ControlPath=/target",
    ]
    assert "ControlMaster=auto" not in line
    assert list(runtime.iterdir()) == []
