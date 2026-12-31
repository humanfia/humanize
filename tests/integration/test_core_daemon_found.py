"""Which `hmz-daemon` a client starts: one of its own version, wherever that is.

REQ-CLI-016, REQ-SDK-010, REQ-TUI-006, REQ-WEB-007: the one in the programs directory of the
client's version, else the one its checkout built, else the one on `PATH` where that says it is
of this version. What lies beside the Python is some earlier release's, which pip put there.
A client keeps a copy of its own of how it is found, or takes the SDK's, and all of them say the
same.
"""

from __future__ import annotations

import importlib
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.support.core.copies import CLIENTS, copies

#: The clients that find the daemon, and that start it, by a copy of their own: every other that
#: starts this machine's daemon where none runs does by the SDK's.
FINDING = copies("reach/daemon")
STARTING = copies("reach/local")

#: What `hmz-daemon --version` writes for one of a version, as hmz-daemon(1) has it.
_SAYS = "echo 'hmz-daemon {} (protocol 4.16.0)'"


def _daemon(directory: Path, script: str = "exit 1") -> Path:
    """An `hmz-daemon` in a directory, which notes beside it that it was run, if it is."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "hmz-daemon"
    path.write_text(f"#!/bin/sh\n: > '{directory}/ran'\n{script}\n")
    path.chmod(0o755)
    return path


def _of(directory: Path, version: str) -> Path:
    """An `hmz-daemon` there that says it is of this version."""
    return _daemon(directory, _SAYS.format(version))


def _ran(daemon: Path) -> bool:
    return daemon.with_name("ran").exists()


def _packages(at: Path, version: str) -> Path:
    """What pip writes of the clients of a release, in a directory of the module path."""
    for client in CLIENTS:
        said = at / f"hmz_{client}-{version}.dist-info" / "METADATA"
        said.parent.mkdir(parents=True)
        said.write_text(
            f"Metadata-Version: 2.4\nName: hmz-{client}\nVersion: {version}\n"
        )
    return at


def _installs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    """Has every client here be of a release."""
    packages = _packages(tmp_path / "packages", version)
    monkeypatch.setattr(sys, "path", [str(packages), *sys.path])


@pytest.fixture(params=FINDING)
def finding(request: pytest.FixtureRequest) -> Any:
    return importlib.import_module(f"hmz.{request.param}._internal.reach.daemon")


@pytest.fixture
def programs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the programs of every release are, on a machine that has none anywhere yet."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "env" / "bin" / "python3"))
    return tmp_path / "data" / "hmz" / "programs"


@pytest.fixture
def released(programs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The programs directory of 0.6.0b1, which every client here is of."""
    _installs(tmp_path, monkeypatch, "0.6.0b1")
    return programs / "0.6.0-beta.1"


@pytest.mark.parametrize(
    ("version", "named"),
    [
        ("0.6.0a1", "0.6.0-alpha.1"),
        ("0.6.0b1", "0.6.0-beta.1"),
        ("0.6.0b12", "0.6.0-beta.12"),
        ("0.6.0", "0.6.0"),
        ("1.10.2", "1.10.2"),
        # What the packages of a checkout say, and its programs.
        ("0.0.0", "0.0.0"),
    ],
)
def test_the_one_in_the_programs_directory_is_before_any_other(
    finding: Any,
    programs: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    named: str,
) -> None:
    _installs(tmp_path, monkeypatch, version)
    beside = _of(tmp_path / "env" / "bin", named)
    on_path = _of(tmp_path / "path", named)
    ours = _of(programs / named, named)
    assert finding.found() == ours
    assert finding.here() == ours
    # It is there by its version, and so is not asked for it, nor is any other.
    assert not any(map(_ran, (ours, beside, on_path)))


@pytest.mark.parametrize("said", [None, "", "share"])
def test_the_programs_are_in_the_users_data_directory_where_none_is_named(
    finding: Any,
    released: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    said: str | None,
) -> None:
    """A relative path names none, as for all else Humanize keeps there."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    if said is None:
        monkeypatch.delenv("XDG_DATA_HOME")
    else:
        monkeypatch.setenv("XDG_DATA_HOME", said)
    _daemon(tmp_path / "share" / "hmz" / "programs" / released.name)
    _daemon(tmp_path / "hmz" / "programs" / released.name)
    assert finding.found() is None
    share = tmp_path / "home" / ".local" / "share"
    ours = _daemon(share / "hmz" / "programs" / released.name)
    assert finding.found() == ours


def test_the_programs_of_another_release_are_passed_over(
    finding: Any, released: Path
) -> None:
    for other in ("0.5.0", "0.6.0", "0.6.0-beta.10", "0.6.0b1", "0.0.0"):
        _of(released.with_name(other), "0.6.0-beta.1")
    assert finding.found() is None


def test_one_on_path_is_started_where_it_is_of_this_version(
    finding: Any, released: Path, tmp_path: Path
) -> None:
    assert not released.exists()
    on_path = _of(tmp_path / "path", "0.6.0-beta.1")
    assert finding.found() == on_path


@pytest.mark.parametrize(
    "script",
    [
        pytest.param(_SAYS.format("0.5.0-beta.1"), id="earlier"),
        pytest.param(_SAYS.format("0.6.0-beta.10"), id="begins the same"),
        pytest.param(_SAYS.format("0.6.0"), id="the one after"),
        pytest.param(_SAYS.format("0.0.0"), id="a checkout's"),
        pytest.param("echo 'another-program 0.6.0-beta.1'", id="another program"),
        pytest.param("exit 0", id="says nothing"),
        pytest.param(r"printf '\377\376 \n'", id="says no text"),
        pytest.param(f"{_SAYS.format('0.6.0-beta.1')}; exit 2", id="fails"),
        pytest.param(f"{_SAYS.format('0.6.0-beta.1')}; exec sleep 60", id="hangs"),
        pytest.param(f"{_SAYS.format('0.6.0-beta.1')} >&2", id="says it elsewhere"),
    ],
)
def test_one_on_path_that_does_not_say_this_version_is_passed_over(
    finding: Any,
    released: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    script: str,
) -> None:
    monkeypatch.setattr(finding, "_PATIENCE", 0.5)
    on_path = _daemon(tmp_path / "path", f"PATH=/usr/bin:/bin\n{script}")
    assert finding.found() is None
    assert _ran(on_path)
    with pytest.raises(FileNotFoundError):
        finding.here()
    # Nor is it one that keeps this version's from being found.
    ours = _daemon(released)
    assert finding.found() == ours


def test_one_on_path_that_is_no_program_is_passed_over(
    finding: Any, released: Path, tmp_path: Path
) -> None:
    assert not released.exists()
    on_path = _daemon(tmp_path / "path")
    on_path.write_text("no program of this machine's\n")
    assert finding.found() is None


def test_one_of_another_version_hides_none_further_along_path(
    finding: Any, released: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As an environment in use has first the one that pip left in it."""
    assert not released.exists()
    left = _of(tmp_path / "path", "0.5.0-beta.1")
    first = _of(tmp_path / "local", "0.6.0-beta.1")
    after = _of(tmp_path / "opt", "0.6.0-beta.1")
    along = (left.parent, "", tmp_path / "nowhere", first.parent, after.parent)
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, along)))
    assert finding.found() == first
    assert _ran(left)
    assert not _ran(after)


def test_one_beside_the_python_is_never_run(
    finding: Any, released: Path, tmp_path: Path
) -> None:
    """What `pip install hmz==0.5.0b1` left there, which upgrading `hmz` does not remove."""
    beside = _of(tmp_path / "env" / "bin", "0.6.0-beta.1")
    assert finding.found() is None
    ours = _daemon(released)
    assert finding.found() == ours
    assert not _ran(beside)


def test_one_that_cannot_be_run_is_passed_over(
    finding: Any, released: Path, tmp_path: Path
) -> None:
    _daemon(released).chmod(0o644)
    on_path = _of(tmp_path / "path", "0.6.0-beta.1")
    assert finding.found() == on_path


def test_a_checkout_starts_the_one_it_built_before_one_on_path(
    finding: Any, programs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "target"
    monkeypatch.setattr(finding, "_target", lambda: target)
    on_path = _of(tmp_path / "path", "0.0.0")
    assert finding.found() == on_path
    on_path.with_name("ran").unlink()
    debug = _daemon(target / "debug")
    assert finding.found() == debug
    release = _daemon(target / "release")
    assert finding.found() == release
    ours = _daemon(programs / "0.0.0")
    assert finding.found() == ours
    assert not any(map(_ran, (on_path, debug, release, ours)))


def test_a_released_client_does_not_start_what_a_checkout_it_is_in_built(
    finding: Any, released: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One installed in a virtual environment of a checkout is of no version built there."""
    assert not released.exists()
    monkeypatch.setattr(finding, "_target", lambda: tmp_path / "target")
    _daemon(tmp_path / "target" / "release")
    assert finding.found() is None


@pytest.mark.parametrize(
    ("version", "named"), [("0.6.0b1", "0.6.0-beta.1"), ("0.6.0", "0.6.0")]
)
@pytest.mark.parametrize(
    ("system", "machine", "built"),
    [
        ("Linux", "x86_64", "linux-x86_64"),
        ("Linux", "aarch64", "linux-aarch64"),
        ("Darwin", "x86_64", "darwin-x86_64"),
        ("Darwin", "arm64", "darwin-aarch64"),
    ],
)
def test_none_at_all_is_said_with_how_to_get_it(
    finding: Any,
    programs: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    named: str,
    system: str,
    machine: str,
    built: str,
) -> None:
    """hmz-ctl(1): the hint is one that can be followed, on a machine with a network or none.

    It is of the client's own release: any other speaks another protocol.
    """
    _installs(tmp_path, monkeypatch, version)
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    with pytest.raises(FileNotFoundError) as refused:
        finding.here()
    assert str(refused.value) == (
        "hmz-daemon is not installed; get it with: hmz update --programs, or unpack "
        f"https://github.com/humanfia/humanize/releases/download/v{named}/"
        f"hmz-daemon-{named}-{built}.tar.gz in {programs / named}"
    )


@pytest.mark.parametrize(
    ("system", "machine"),
    [("Windows", "AMD64"), ("FreeBSD", "amd64"), ("Linux", "riscv64"), ("", "")],
)
def test_none_at_all_is_said_where_none_is_built(
    finding: Any,
    released: Path,
    monkeypatch: pytest.MonkeyPatch,
    system: str,
    machine: str,
) -> None:
    assert not released.exists()
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    with pytest.raises(FileNotFoundError) as refused:
        finding.here()
    said = str(refused.value)
    assert said.startswith("hmz-daemon is not installed; no release has it for this ")
    assert "hmz update" not in said
    assert "https://" not in said


def test_none_at_all_is_said_with_what_builds_it_in_a_checkout(
    finding: Any, programs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not programs.exists()
    monkeypatch.setattr(finding, "_target", lambda: None)
    with pytest.raises(FileNotFoundError, match=r"cargo build --locked -p hmz-daemon$"):
        finding.here()


def test_every_client_finds_it_the_same_way() -> None:
    said = set[str]()
    for client in FINDING:
        at = importlib.import_module(f"hmz.{client}._internal.reach.daemon").__file__
        assert at is not None
        said.add(Path(at).read_text())
    assert len(said) == 1


#: A daemon that says which Python it was handed as the user's and which as filled in, and is up.
_SAYS_WHICH = """#!{python}
import os, pathlib, sys
if sys.argv[1:] == ["--version"]:
    sys.exit(print("hmz-daemon {version} (protocol 4.16.0)"))
said = [os.environ.get(name) for name in ("HMZ_PYTHON", "HMZ_PYTHON_FOUND")]
pathlib.Path(os.environ["HOME"], "handed").write_text(repr([__file__, *said]))
os.write(int(sys.argv[3]), b"listening\\n")
"""


def _starts(
    at: Path, client: str, *, runs: str = "python3", without: str = "", **told: str
) -> tuple[Path, subprocess.CompletedProcess[str]]:
    """Has a client of 0.6.0b1 start the daemon of the machine whose home is `at`.

    Args:
      at: The home.
      client: The client.
      runs: What the program it runs on is called.
      without: A package of this checkout that is not installed there.
      told: What its environment has besides.

    Returns:
      The program it ran on, and how it ended.
    """
    program = at / "bin" / runs
    program.parent.mkdir(exist_ok=True)
    program.symlink_to(sys.executable)
    modules = [one for one in sys.path if not without or without not in Path(one).parts]
    script = f"from hmz.{client}._internal.reach import local; local._spawns(['daemon'], 20.0)"
    ended = subprocess.run(
        [program, "-c", script],
        env={
            "HOME": str(at),
            "PATH": f"{at / 'path'}:/usr/bin:/bin",
            "PYTHONPATH": os.pathsep.join(
                [str(_packages(at / "packages", "0.6.0b1")), *modules]
            ),
            "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"],
            "TMPDIR": str(at),
        }
        | told,
        capture_output=True,
        text=True,
        check=False,
    )
    return program, ended


def _put(directory: Path, version: str) -> Path:
    """A daemon that says what it was handed, in a directory."""
    directory.mkdir(parents=True, exist_ok=True)
    daemon = directory / "hmz-daemon"
    daemon.write_text(_SAYS_WHICH.format(python=sys.executable, version=version))
    daemon.chmod(0o755)
    return daemon


#: Where the programs of 0.6.0b1 are in a home, and where `PATH` finds one.
_PROGRAMS = ".local/share/hmz/programs/0.6.0-beta.1"
_ON_PATH = "path"


@pytest.mark.parametrize("client", STARTING)
@pytest.mark.parametrize("where", [_PROGRAMS, _ON_PATH])
@pytest.mark.parametrize(
    ("named", "runs", "without", "told"),
    [
        pytest.param("", "python3", "", True, id="named by nobody"),
        pytest.param("/opt/python3", "python3", "", False, id="named by the user"),
        # A program with Python inside it, which can run nothing for the daemon.
        pytest.param("", "serves-apps", "", False, id="no Python"),
        # Nor can one with no flows or no drivers: the daemon looks for another.
        pytest.param("", "python3", "hmz-flowrt", False, id="no flows"),
        pytest.param("", "python3", "hmz-drivers", False, id="no drivers"),
    ],
)
def test_the_daemon_is_handed_the_python_its_client_runs_on(
    tmp_path: Path,
    client: str,
    where: str,
    named: str,
    runs: str,
    without: str,
    told: bool,
) -> None:
    """No `python3` is beside it, wherever it is: it is told of one.

    REQ-CLI-011, REQ-SDK-007, REQ-TUI-003 and REQ-WEB-005.
    """
    daemon = _put(tmp_path / where, "0.6.0-beta.1")
    python, ended = _starts(
        tmp_path,
        client,
        runs=runs,
        without=without,
        **({"HMZ_PYTHON": named} if named else {}),
    )
    assert ended.returncode == 0, ended.stderr
    said = [str(daemon), named or None, str(python) if told else None]
    assert (tmp_path / "handed").read_text() == repr(said)


@pytest.mark.parametrize("client", STARTING)
def test_the_daemon_of_another_version_on_path_is_not_the_one_started(
    tmp_path: Path, client: str
) -> None:
    """REQ-CLI-016, REQ-SDK-010, REQ-TUI-006 and REQ-WEB-007, first scenario."""
    _put(tmp_path / _ON_PATH, "0.5.0-beta.1")
    ours = _put(tmp_path / _PROGRAMS, "0.6.0-beta.1")
    python, ended = _starts(tmp_path, client)
    assert ended.returncode == 0, ended.stderr
    said = [str(ours), None, str(python)]
    assert (tmp_path / "handed").read_text() == repr(said)


@pytest.mark.parametrize("client", STARTING)
def test_the_daemon_of_another_version_alone_is_not_started(
    tmp_path: Path, client: str
) -> None:
    """REQ-CLI-016, REQ-SDK-010, REQ-TUI-006 and REQ-WEB-007, second scenario."""
    _put(tmp_path / _ON_PATH, "0.5.0-beta.1")
    _put(tmp_path / "bin", "0.5.0-beta.1")
    _, ended = _starts(tmp_path, client)
    assert ended.returncode == 1
    assert "FileNotFoundError: hmz-daemon is not installed; " in ended.stderr
    assert not (tmp_path / "handed").exists()
