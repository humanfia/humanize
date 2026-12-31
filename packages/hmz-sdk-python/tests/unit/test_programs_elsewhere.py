"""`hmz.sdk.Programs` against `protocol/sdk/`: the programs of a release, put on another machine.

The machine is a directory of its own, and a channel runs each command in it with nothing of this
process's environment. What runs there is the real script, with the real `curl` and `tar`.
"""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any

import pytest

from hmz.sdk import (
    Programs,
    ProvisionError,
    Unfetched,
    Unreachable,
    Unsupported,
    Untrusted,
)
from hmz.sdk._internal.reach import script
from tests.support import releases
from tests.support.homes import THEIRS
from tests.support.releases import (
    KEPT,
    MACHINE,
    PROGRAMS,
    VERSION,
    GitHub,
    Released,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

#: What the script may start, by which a machine can be made that lacks one.
TOOLS = (
    *("cat", "chmod", "curl", "env", "getconf", "gzip", "head", "id", "ls", "mkdir"),
    *("mktemp", "mv", "ps", "readlink", "rm", "sed", "sh", "sha256sum", "shasum"),
    *("tail", "tar", "uname", "wget"),
)

#: The shells `/bin/sh` is somewhere, as each is started to be one.
POSIX = {
    "dash": "dash",
    "bash": "bash --posix",
    "ash": "busybox sh",
    "zsh": "zsh --emulate sh",
    "ksh": "ksh",
}


class Far:
    """Another machine, and the channel to it."""

    def __init__(self, at: Path, github: GitHub) -> None:
        self.home = at / "home"
        self.data = self.home / ".local" / "share"
        self.tools = at / "tools"
        self.run_dir = at / "run"
        for one in (self.home, self.tools, at / "tmp"):
            one.mkdir(parents=True)
        self.run_dir.mkdir(mode=0o700)
        for one in TOOLS:
            if (found := shutil.which(one)) is not None:
                (self.tools / one).symlink_to(found)
        # Whoever else is on this machine runs no daemon on that one.
        self.has("getconf", f'[ "$1" = PATH ] && echo {self.tools}:/usr/bin:/bin')
        self.has("id", '[ "$*" = -u ] && echo 4000000')
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.tools),
            "TMPDIR": str(at / "tmp"),
            "XDG_RUNTIME_DIR": str(self.run_dir),
            "HTTPS_PROXY": f"http://me:hunter2@127.0.0.1:{github.port}",
            "https_proxy": f"http://me:hunter2@127.0.0.1:{github.port}",
            "SSL_CERT_FILE": str(github.authority),
        }
        self.front: tuple[str, ...] = ()
        self.shell = "/bin/sh"
        #: Where it keeps what is in `/run/user`, where no test may write, if it has that.
        self.logins: Path | None = None
        self.asked: list[list[str]] = []
        self.said: list[str] = []
        self.cuts: Callable[[str], bool] = lambda _: False

    def has(self, name: str, does: str) -> Path:
        """Gives it a program."""
        at = self.tools / name
        at.unlink(missing_ok=True)
        at.write_text(f"#!/bin/sh\n{does}\n")
        at.chmod(0o755)
        return at

    def lacks(self, *names: str) -> None:
        for one in names:
            (self.tools / one).unlink(missing_ok=True)

    @property
    def programs(self) -> Path:
        return self.data / "hmz" / "programs"

    def left(self) -> list[str]:
        """Everything in its programs directory, whatever it is called."""
        if not self.programs.is_dir():
            return []
        return sorted(one.name for one in self.programs.iterdir())

    def unpacked(self, version: str, days: float = 0) -> Path:
        """The programs of a release, put there so many days ago."""
        at = self.programs / version
        for name in PROGRAMS:
            one = at / name
            umask = os.umask(0o022)
            one.parent.mkdir(parents=True, exist_ok=True)
            os.umask(umask)
            one.write_text(f"#!/bin/sh\necho {name} {version}\n")
            one.chmod(0o755)
        then = time.time() - days * 86400
        os.utime(at, (then, then))
        return at

    def run(
        self,
        argv: Sequence[str],
        *,
        stdin: IO[bytes] | None = None,
        heard: Callable[[str], None] | None = None,
    ) -> int:
        self.asked.append(list(argv))
        if self.cuts(argv[5]):
            raise OSError("the connection was reset")
        there = [one.replace("/bin/sh", self.shell) for one in argv]
        if self.logins is not None:
            there = [one.replace("/run/user/", f"{self.logins}/") for one in there]
        with subprocess.Popen(
            [*self.front, *there],
            stdin=stdin or subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=self.env,
        ) as child:
            assert child.stdout is not None
            for line in child.stdout:
                said = line.decode(errors="replace").rstrip("\n")
                self.said.append(said)
                if heard is not None:
                    heard(said)
        return child.returncode


@pytest.fixture(scope="module")
def certified(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    return releases.certified(tmp_path_factory.mktemp("certificates"))


@pytest.fixture
def github(certified: tuple[Path, Path]) -> Generator[GitHub]:
    with releases.serving(certified) as held:
        yield held


@pytest.fixture
def released(
    tmp_path: Path, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> Released:
    here = tmp_path / "here"
    here.mkdir()
    releases.nowhere(here, monkeypatch)
    return Released(here, github, monkeypatch)


@pytest.fixture
def far(tmp_path: Path, github: GitHub) -> Far:
    return Far(tmp_path / "far", github)


def _whole(far: Far, version: str = VERSION) -> None:
    """Every program of a release is there, as any user may run it, and nothing besides."""
    at = far.programs / version
    there = [one for one in at.rglob("*") if not one.is_dir()]
    assert sorted(str(one.relative_to(at)) for one in there) == sorted(PROGRAMS)
    for one in there:
        assert one.is_file(), one
        assert not one.is_symlink(), one
        assert one.stat().st_mode & 0o777 == 0o755, one
    for one in (far.programs, *far.programs.rglob("*")):
        assert not one.stat().st_mode & 0o022, one


def _with(archive: bytes, name: str, holds: bytes) -> bytes:
    """An archive as given, but that one program of it holds something else."""
    made = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(archive)) as was,
        tarfile.open(fileobj=made, mode="w:gz") as tar,
    ):
        for one in was:
            data = was.extractfile(one)
            assert data is not None
            body = holds if one.name == name else data.read()
            one.size = len(body)
            tar.addfile(one, io.BytesIO(body))
    return made.getvalue()


def _shell(name: str) -> str:
    """A shell of this machine's, wherever its user has it."""
    if (found := shutil.which(name, path=THEIRS["PATH"])) is None:
        pytest.skip(f"{name} is not installed")
    return found


# --- what is put there


def test_a_machine_without_python_is_given_the_programs(
    released: Released, far: Far, github: GitHub
) -> None:
    """REQ-SDK-016, REQ-SDK-017, REQ-SDK-026."""
    steps: list[tuple[str, int]] = []

    def tells(one: Any) -> None:
        steps.append((one.step, threading.get_ident()))

    said = Programs(far).provision(heard=tells)
    at = far.programs / VERSION
    assert (said.version, said.at, said.how) == (VERSION, str(at), "fetched")
    assert github.asked == [released.url, f"https://{KEPT}/one?signed=yes"]
    assert [one for one, _ in steps] == ["probing", "fetching", "unpacking"]
    assert {one for _, one in steps} == {threading.get_ident()}
    _whole(far)
    assert (far.data / "hmz").stat().st_mode & 0o777 == 0o700
    assert far.left() == [VERSION]
    # Nor any link: what is on its `PATH` is its user's.
    assert not (far.home / ".local" / "bin").exists()
    # And nothing on this one.
    assert released.left() == []

    asked = len(github.asked)
    again = Programs(far).provision()
    assert (again.at, again.how) == (said.at, "there")
    assert len(github.asked) == asked


@pytest.mark.parametrize("shell", POSIX)
@pytest.mark.parametrize("source", ["fetch", "push"])
def test_any_sh_does(
    released: Released, far: Far, tmp_path: Path, shell: str, source: Any
) -> None:
    """REQ-SDK-016: the same on whatever `/bin/sh` is there."""
    name, *words = POSIX[shell].split()
    found = _shell(name)
    sh = tmp_path / "sh"
    if name == "zsh":
        # Which is `sh` by the name it is started as.
        sh.symlink_to(found)
    else:
        sh.write_text(f'#!{found}\nexec {" ".join([found, *words])} "$@"\n')
        sh.chmod(0o755)
    far.shell = str(sh)
    if name == "ksh":
        # The one that has none of its own.
        (far.tools / "printf").symlink_to(shutil.which("printf") or "")
    far.unpacked("0.5.9", 3)
    far.unpacked("0.5.10", 2)
    said = Programs(far).provision(source=source)
    assert said.how == {"fetch": "fetched", "push": "pushed"}[source]
    _whole(far)
    assert far.left() == ["0.5.10", VERSION]
    assert Programs(far).probe().versions == (VERSION, "0.5.10")
    assert Programs(far).remove(keep=1) == ["0.5.10"]


@pytest.mark.parametrize(
    "home", ["a home", 'it\'s "a" home', "$HOME `id` \\n", "-rf", "é*?[a]"]
)
def test_any_home_does(
    released: Released, tmp_path: Path, github: GitHub, home: str
) -> None:
    """REQ-SDK-016."""
    far = Far(tmp_path / home, github)
    said = Programs(far).provision()
    assert said.at == str(far.programs / VERSION)
    _whole(far)
    assert Programs(far).probe().ready


SHELLS = ["sh", "bash", "zsh", "fish", "csh", "tcsh", "ksh"]


@pytest.mark.parametrize("shell", SHELLS)
def test_the_login_shell_says_where_it_goes(
    released: Released, far: Far, tmp_path: Path, shell: str
) -> None:
    """REQ-SDK-012, REQ-SDK-016: `XDG_DATA_HOME` and `PATH` as its profile sets them."""
    found = _shell(shell)
    far.data = tmp_path / "the data"
    bins = tmp_path / "bin of the profile"
    bins.mkdir()
    (bins / "hmz").write_text("#!/bin/sh\necho hmz 0.5.1\n")
    (bins / "hmz").chmod(0o755)
    if shell in ("csh", "tcsh"):
        profile = (
            f'setenv XDG_DATA_HOME "{far.data}"\nsetenv PATH "{bins}:$PATH"\n'
            "echo -n Welcome\n"
        )
        (far.home / ".login").write_text(profile)
    elif shell == "fish":
        at = far.home / ".config" / "fish" / "config.fish"
        at.parent.mkdir(parents=True)
        at.write_text(
            f'set -x XDG_DATA_HOME "{far.data}"\nset -x PATH "{bins}" $PATH\n'
            "echo -n Welcome\n"
        )
    else:
        profile = (
            f'export XDG_DATA_HOME="{far.data}" PATH="{bins}:$PATH"\n'
            "printf Welcome; cat; echo Welcome >&2\n"
        )
        for name in (".profile", ".zprofile", ".bash_profile"):
            (far.home / name).write_text(profile)
    far.env |= {"SHELL": found, "PATH": f"{far.tools}:/usr/bin:/bin"}
    said = Programs(far).provision()
    assert said.at == str(far.data / "hmz" / "programs" / VERSION)
    _whole(far)
    found_there = Programs(far).probe()
    assert (found_there.ready, found_there.earlier) == (True, "0.5.1")
    assert any("Welcome" in one for one in far.said)


def test_two_callers_at_once(released: Released, far: Far) -> None:
    """REQ-SDK-019."""
    failed: list[BaseException] = []

    def provisions() -> None:
        try:
            Programs(far).provision()
        except BaseException as why:  # noqa: BLE001 -- said where it is looked at
            failed.append(why)

    for _ in range(3):
        shutil.rmtree(far.data, ignore_errors=True)
        every = [threading.Thread(target=provisions) for _ in range(4)]
        for one in every:
            one.start()
        for one in every:
            one.join()
        assert not failed
        _whole(far)
        assert far.left() == [VERSION]


@pytest.mark.parametrize("source", ["fetch", "push"])
def test_a_connection_that_ends_halfway(
    released: Released, far: Far, source: Any
) -> None:
    """REQ-SDK-019."""
    far.cuts = lambda mode: mode == "place"
    for _ in range(3):
        with pytest.raises(Unreachable, match="the connection was reset"):
            Programs(far).provision(source=source)
        assert not (far.programs / VERSION).exists()
    # What waits for a caller that is gone goes too, if not at once: another may be about to come.
    waits = far.left()
    assert len(waits) == 3
    for at, name in enumerate(waits[:2]):
        made, _, rest = name.removeprefix(".new-").partition("x")
        assert abs(int(made) - time.time()) < 600
        then = f".new-{int(made) - 86400 * (at + 2)}x{rest}"
        (far.programs / name).rename(far.programs / then)
    far.cuts = lambda _: False
    Programs(far).provision(source=source)
    _whole(far)
    assert far.left() == [waits[2], VERSION]


def test_what_is_left_there_goes_with_time(released: Released, far: Far) -> None:
    """REQ-SDK-019: that of a process that is gone at once, and what cannot be told a day later."""
    with subprocess.Popen(["true"]) as gone:
        pass
    node, now = os.uname().nodename, int(time.time())
    far.programs.mkdir(parents=True)

    def leaves(ago: int, name: str, owner: str = "", *, ready: bool = False) -> str:
        at = far.programs / f".new-{now - ago}x{name}"
        at.mkdir()
        (at / "archive").write_text("half of one")
        if owner:
            (at / "owner").write_text(f"{owner}\n")
        if ready:
            (at / "ready").touch()
        return at.name

    leaves(5, "killed", f"{node} {gone.pid}")
    leaves(90000, "never-placed", f"{node} {gone.pid}", ready=True)
    leaves(90000, "elsewhere", f"another {gone.pid}")
    leaves(90000, "removed-0.5.1")
    kept = [
        leaves(5, "waits", f"{node} {gone.pid}", ready=True),
        leaves(90000, "at-work", f"{node} {os.getpid()}"),
        leaves(5, "other-machine", f"another {gone.pid}"),
        leaves(5, "going-0.5.1"),
    ]
    # And what is no command's of this script.
    (far.programs / ".new-mine").mkdir()
    Programs(far).provision()
    assert far.left() == sorted([*kept, ".new-mine", VERSION])


def test_what_nobody_hears_end_is_taken_away(released: Released, far: Far) -> None:
    """REQ-SDK-019: a machine goes on with what it runs as its connection ends."""
    with subprocess.Popen(
        script.asks("fetch", "mine", VERSION, released.url),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=far.env,
    ) as child:
        assert child.stdout is not None
        released.github.halts.clear()
        assert released.github.halfway.wait(30)
        assert far.left() == [".new-mine"]
        child.stdout.close()
        released.github.halts.set()
    assert child.returncode != 0
    assert far.left() == []


# --- what is not the release's


@pytest.mark.parametrize("source", ["auto", "fetch", "push"])
def test_one_byte_changed_is_not_unpacked(
    released: Released, far: Far, github: GitHub, source: Any
) -> None:
    """REQ-SDK-018, INV-SDK-004."""
    body = bytearray(github.body)
    body[len(body) // 2] ^= 1
    github.body = bytes(body)
    with pytest.raises(Untrusted, match=re.escape(released.url)):
        Programs(far).provision(source=source)
    assert far.left() == []
    assert released.left() == []


def test_an_archive_changed_on_its_way_there(
    released: Released, far: Far, tmp_path: Path
) -> None:
    """REQ-SDK-018, INV-SDK-004: checked on the machine that unpacks it too."""
    real = shutil.which("cat")
    far.has("cat", f"{real}; [ $# -gt 0 ] || echo more")
    with pytest.raises(Untrusted):
        Programs(far).provision(source="push")
    assert far.left() == []


def _wget(far: Far, github: GitHub) -> None:
    """Leaves it `wget` alone, which trusts whom it is told to."""
    wget = _shell("wget")
    said = subprocess.run([wget, "--version"], capture_output=True, check=False)
    if b"GNU Wget" not in said.stdout:
        pytest.skip("GNU wget is not installed")
    far.lacks("curl")
    far.has("wget", f'exec {wget} --ca-certificate={github.authority} "$@"')


@pytest.mark.parametrize("by", ["curl", "wget"])
def test_nothing_is_asked_for_in_the_clear(
    released: Released, far: Far, github: GitHub, by: str
) -> None:
    """REQ-SDK-016."""
    if by == "wget":
        _wget(far, github)
    # What it is told besides is not read: it might say to trust anybody.
    (far.home / ".curlrc").write_text("proto-redir = =http,https\ninsecure\n")
    github.leads = f"http://127.0.0.1:{github.direct}/one"
    with pytest.raises(Unfetched, match=re.escape(released.url)):
        Programs(far).provision(source="fetch")
    assert github.asked == [released.url]
    assert far.left() == []


def test_a_machine_with_wget_alone(
    released: Released, far: Far, github: GitHub
) -> None:
    """REQ-SDK-016."""
    _wget(far, github)
    assert Programs(far).provision(source="fetch").how == "fetched"
    assert github.asked == [released.url, f"https://{KEPT}/one?signed=yes"]
    _whole(far)
    # Nor does it leave there what it keeps for itself.
    assert [one.name for one in far.home.iterdir()] == [".local"]


def test_a_proxy_s_password_is_on_no_command_line(
    released: Released, far: Far, github: GitHub, tmp_path: Path
) -> None:
    """INV-SDK-001: nor in what is said of it."""
    log = tmp_path / "curl.log"
    far.has("curl", f'echo "$@" >>{log}; exec {shutil.which("curl")} "$@"')
    Programs(far).provision(source="fetch")
    assert VERSION in log.read_text()
    assert "hunter2" not in log.read_text() + json.dumps(far.asked) + str(far.said)
    shutil.rmtree(far.data)
    github.status = 404
    with pytest.raises(Unfetched) as failed:
        Programs(far).provision(source="fetch")
    assert "hunter2" not in str(failed.value) + str(far.said)


# --- a machine that cannot


@pytest.mark.parametrize(
    "gone",
    [("curl", "wget"), ("sha256sum", "shasum")],
    ids=["no download", "no hash"],
)
def test_a_machine_that_cannot_download_is_sent_it(
    released: Released, far: Far, gone: tuple[str, ...]
) -> None:
    """REQ-SDK-025."""
    far.lacks(*gone)
    steps: list[Any] = []
    said = Programs(far).provision(heard=steps.append)
    assert said.how == "pushed"
    _whole(far)
    assert far.left() == [VERSION]
    sent = [one for one in steps if one.step == "sending"]
    size = len(released.github.body)
    assert (sent[0].done, sent[-1].done, sent[-1].size) == (0, size, size)
    assert released.left() == []
    shutil.rmtree(far.data)
    with pytest.raises(Unsupported, match=" or ".join(gone)):
        Programs(far).provision(source="fetch")
    assert far.left() == []


def test_a_machine_with_no_way_out(
    released: Released, far: Far, github: GitHub
) -> None:
    """REQ-SDK-025."""
    far.env |= dict.fromkeys(("HTTPS_PROXY", "https_proxy"), "http://127.0.0.1:1")
    with pytest.raises(Unfetched, match=re.escape(released.url)):
        Programs(far).provision(source="fetch")
    assert not any(one[5] == "send" for one in far.asked)
    assert far.left() == []
    assert Programs(far).provision().how == "pushed"
    _whole(far)


def test_a_machine_whose_programs_that_hash_do_not_run_is_sent_it(
    released: Released, far: Far
) -> None:
    """REQ-SDK-025."""
    far.lacks("sha256sum")
    far.has("shasum", "echo no perl here >&2; exit 2")
    assert Programs(far).provision().how == "pushed"
    _whole(far)


def test_what_a_profile_says_of_tar_is_not_heard(released: Released, far: Far) -> None:
    """REQ-SDK-016."""
    (far.home / ".profile").write_text("export TAR_OPTIONS=--no-such-option\n")
    assert Programs(far).provision().how == "fetched"
    _whole(far)


@pytest.mark.parametrize("gone", ["tar", "gzip"])
def test_a_machine_without_what_unpacks_it(
    released: Released, far: Far, gone: str
) -> None:
    """REQ-SDK-016."""
    far.lacks(gone)
    with pytest.raises(Unsupported, match=f"has no {gone}"):
        Programs(far).provision()
    assert far.left() == []


def test_a_machine_without_sh(released: Released, far: Far) -> None:
    """REQ-SDK-016."""
    far.front = ("/usr/bin/env",)
    far.shell = "/nowhere/sh"
    with pytest.raises(Unsupported, match="has no sh"):
        Programs(far).provision()


def test_a_machine_no_build_is_for(released: Released, far: Far) -> None:
    """REQ-SDK-023."""
    far.has("uname", "case $1 in -s) echo FreeBSD;; -m) echo riscv64;; esac")
    found = Programs(far).probe()
    assert (found.system, found.arch) == ("freebsd", "riscv64")
    with pytest.raises(Unsupported, match="freebsd-riscv64"):
        Programs(far).provision()
    assert far.left() == []


def test_a_home_nothing_can_be_written_in(released: Released, far: Far) -> None:
    """REQ-SDK-016."""
    if not os.getuid():
        pytest.skip("root may write anywhere")
    far.home.chmod(0o500)
    try:
        with pytest.raises(ProvisionError, match="could not be put in"):
            Programs(far).provision()
    finally:
        far.home.chmod(0o700)
    assert not (far.home / ".local").exists()


@pytest.mark.parametrize("source", ["fetch", "push"])
@pytest.mark.parametrize("blocks", [16, 700])
def test_a_disk_that_fills_up(
    released: Released, far: Far, github: GitHub, source: Any, blocks: int
) -> None:
    """REQ-SDK-016, REQ-SDK-019: as the archive is written, or as it is unpacked."""
    github.body = _with(github.body, "hmz-daemon", b"#!/bin/sh\n" + b"\n" * (1 << 20))
    if blocks == 16:
        github.body += os.urandom(1 << 16)
    released.becomes(VERSION)
    # Nothing written there is longer than so many blocks of half a kilobyte.
    far.front = ("/bin/sh", "-c", f'ulimit -f {blocks}; exec "$@"', "sh")
    with pytest.raises(ProvisionError):
        Programs(far).provision(source=source)
    assert far.left() == []


def test_the_programs_of_another_platform(released: Released, far: Far) -> None:
    """REQ-SDK-028."""
    at = far.unpacked(VERSION)
    (at / "hmz-daemon").write_bytes(b"\x7fELF of another machine")
    with pytest.raises(Unsupported, match="another platform"):
        Programs(far).provision()
    assert far.left() == [VERSION]


def test_programs_that_do_not_run_there_are_not_put_there(
    released: Released, far: Far, github: GitHub
) -> None:
    """REQ-SDK-016."""
    github.body = _with(github.body, "hmz-daemon", b"\x7fELF of another machine")
    released.becomes(VERSION)
    with pytest.raises(Unsupported, match="does not run"):
        Programs(far).provision()
    assert far.left() == []


# --- what is there besides


def test_what_is_there_in_part_is_made_whole(released: Released, far: Far) -> None:
    """REQ-SDK-019."""
    at = far.unpacked(VERSION)
    (at / "hmz-connector").unlink()
    assert Programs(far).provision().how == "fetched"
    _whole(far)
    assert far.left() == [VERSION]


@pytest.mark.parametrize("name", ["hmz-daemon", "hmz-connector"])
def test_what_a_full_disk_left_empty_is_made_whole(
    released: Released, far: Far, name: str
) -> None:
    """REQ-SDK-019: a machine that went down may have files of no length."""
    at = far.unpacked(VERSION)
    (at / name).write_bytes(b"")
    assert Programs(far).provision().how == "fetched"
    _whole(far)


def test_one_put_there_in_the_same_breath_is_kept(released: Released, far: Far) -> None:
    """REQ-SDK-019: what was in part as it was looked at, and is whole as it is taken away."""
    at = far.unpacked(VERSION)
    (at / "hmz-connector").unlink()
    ours = far.home / "ours"
    shutil.copytree(at, ours)
    (ours / "hmz-connector").write_text(f"#!/bin/sh\necho hmz-connector {VERSION}\n")
    (ours / "hmz-connector").chmod(0o755)
    real = shutil.which("mv")
    far.has(
        "mv",
        f'case "$2" in */was-1) rm -rf "$1"; {real} "{ours}" "$1" ;; esac\n'
        f'exec {real} "$@"',
    )
    Programs(far).provision()
    assert not ours.exists()
    _whole(far)
    # Theirs, and not the one that was fetched.
    said = (far.programs / VERSION / "hmz-connector").read_text()
    assert said == f"#!/bin/sh\necho hmz-connector {VERSION}\n"
    assert far.left() == [VERSION]


def _daemon(far: Far, at: Path, record: str = "daemon.json") -> subprocess.Popen[bytes]:
    """Runs a program there as this user's daemon, or runner, that was started from `at`."""
    then = at.stat().st_mtime
    program = at / "hmz-daemon"
    program.unlink()
    shutil.copy(shutil.which("bash") or "", program)
    program.chmod(0o755)
    os.utime(at, (then, then))
    child = subprocess.Popen([program, "-c", "read _"], stdin=subprocess.PIPE)
    kept = far.run_dir / "hmz" / record
    umask = os.umask(0o077)
    kept.parent.mkdir(parents=True, exist_ok=True)
    os.umask(umask)
    kept.write_text(json.dumps({"version": 1, "pid": child.pid}, indent=2))
    return child


@pytest.mark.parametrize("record", ["daemon.json", "hosts/one.json"])
def test_a_daemon_of_an_earlier_release_is_let_be(
    released: Released, far: Far, record: str
) -> None:
    """REQ-SDK-020."""
    for days, version in enumerate(("0.5.3", "0.5.2", "0.5.1"), 1):
        far.unpacked(version, days)
    child = _daemon(far, far.programs / "0.5.1", record)
    try:
        assert Programs(far).provision().how == "fetched"
        assert far.left() == ["0.5.1", "0.5.3", VERSION]
        assert child.poll() is None
        assert Programs(far).remove(keep=1) == ["0.5.3"]
        assert far.left() == ["0.5.1", VERSION]
        want = "running" if record == "daemon.json" else "none"
        assert Programs(far).probe().daemon == want
    finally:
        child.kill()
        child.communicate()


def test_programs_in_part_that_a_daemon_runs_from_are_not_replaced(
    released: Released, far: Far
) -> None:
    """REQ-SDK-020."""
    at = far.unpacked(VERSION)
    (at / "hmz-connector").unlink()
    child = _daemon(far, at)
    # What it says its version with is what it was started from.
    try:
        with pytest.raises(ProvisionError, match="stop it, and try again"):
            Programs(far).provision()
        assert far.left() == [VERSION]
        assert not (at / "hmz-connector").exists()
    finally:
        child.kill()
        child.communicate()


@pytest.mark.parametrize(
    "names",
    [
        "ExecStart={programs}/0.5.1/hmz-daemon run",
        'ExecStart="{home}/.local/bin/hmz-daemon" run',
        "ExecStart=/opt/bin/hmz-daemon run",
    ],
    ids=["whole", "link", "unknown"],
)
def test_a_login_service_that_names_them(
    released: Released, far: Far, names: str
) -> None:
    """REQ-SDK-021."""
    for days, version in enumerate(("0.5.3", "0.5.2", "0.5.1"), 1):
        far.unpacked(version, days)
    unit = far.home / ".config" / "systemd" / "user" / "hmz-daemon.service"
    unit.parent.mkdir(parents=True)
    said = names.format(programs=far.programs, home=far.home)
    unit.write_text(f"[Service]\n{said}\nRestart=on-failure\n")
    link = far.home / ".local" / "bin" / "hmz-daemon"
    link.parent.mkdir(parents=True)
    link.symlink_to(far.programs / "0.5.1" / "hmz-daemon")
    Programs(far).provision()
    if "/opt/" in names:
        assert far.left() == ["0.5.1", "0.5.2", "0.5.3", VERSION]
        with pytest.raises(ProvisionError, match="cannot be told"):
            Programs(far).remove()
    else:
        assert far.left() == ["0.5.1", "0.5.3", VERSION]


@pytest.mark.parametrize("name", ["hmz-daemon", "hmz-connector"])
def test_the_release_a_link_of_the_user_s_leads_to_stays(
    released: Released, far: Far, name: str
) -> None:
    """REQ-SDK-021: on another machine, whatever the login service there names."""
    for days, version in enumerate(("0.5.3", "0.5.2", "0.5.1"), 1):
        far.unpacked(version, days)
    link = far.home / ".local" / "bin" / name
    link.parent.mkdir(parents=True)
    link.symlink_to(far.programs / "0.5.1" / name)
    # Here with one that names the other of them.
    other = {"hmz-daemon": "hmz-connector", "hmz-connector": "hmz-daemon"}[name]
    unit = far.home / ".config" / "systemd" / "user" / "hmz-daemon.service"
    unit.parent.mkdir(parents=True)
    unit.write_text(f"[Service]\nExecStart={far.home}/.local/bin/{other} run\n")
    Programs(far).provision()
    assert far.left() == ["0.5.1", "0.5.3", VERSION]
    unit.unlink()
    assert Programs(far).remove(keep=1) == ["0.5.3"]
    assert far.left() == ["0.5.1", VERSION]
    # What leads nowhere, or to something else, keeps nothing.
    link.unlink()
    link.write_text("#!/bin/sh\n")
    assert Programs(far).remove(keep=1) == ["0.5.1"]


@pytest.mark.parametrize(
    "way", ["relative", "folded", "chained", "directory", "dangling", "round"]
)
def test_a_login_service_s_link_is_followed_to_its_end(
    released: Released, far: Far, way: str
) -> None:
    """REQ-SDK-021: as `Path.resolve` does on this machine."""
    for days, version in enumerate(("0.5.3", "0.5.2", "0.5.1"), 1):
        far.unpacked(version, days)
    unit = far.home / ".config" / "systemd" / "user" / "hmz-daemon.service"
    unit.parent.mkdir(parents=True)
    link = far.home / ".local" / "bin" / "hmz-daemon"
    if way == "folded":
        # As `stow` does: a relative link is read from where the directory is, not its link. The
        # bash that some systems have as `sh` would find it from either.
        far.shell = _shell("dash")
        kept = far.home / "dotfiles" / "cli" / ".local" / "bin"
        kept.mkdir(parents=True)
        link.parent.symlink_to(kept)
    else:
        link.parent.mkdir(parents=True)
    unit.write_text(f"[Service]\nExecStart={link} run\n")
    led = far.programs / "0.5.1" / "hmz-daemon"
    if way == "relative":
        link.symlink_to("../share/hmz/programs/0.5.1/hmz-daemon")
    elif way == "folded":
        link.symlink_to("../../../../.local/share/hmz/programs/0.5.1/hmz-daemon")
    elif way == "chained":
        (far.home / "opt").mkdir()
        (far.home / "opt" / "one").symlink_to(led)
        link.symlink_to("../../opt/one")
    elif way == "directory":
        (far.home / "opt").symlink_to(far.programs / "0.5.1")
        link.symlink_to(far.home / "opt" / "hmz-daemon")
    elif way == "dangling":
        link.symlink_to(far.programs / "0.5.0" / "hmz-daemon")
    else:
        link.symlink_to(link)
    Programs(far).provision()
    if way == "round":
        assert far.left() == ["0.5.1", "0.5.2", "0.5.3", VERSION]
        with pytest.raises(ProvisionError, match="leads cannot be told"):
            Programs(far).remove()
    elif way == "dangling":
        assert far.left() == ["0.5.3", VERSION]
    else:
        assert far.left() == ["0.5.1", "0.5.3", VERSION]


@pytest.mark.parametrize("what", ["fifo", "shared"])
def test_a_record_another_user_could_have_made_is_not_read(
    released: Released, far: Far, what: str
) -> None:
    """REQ-SDK-026: it could hold the probe, or say that a daemon runs."""
    at = far.home.parent / "tmp" / "hmz-4000000"
    at.mkdir()
    if what == "fifo":
        os.mkfifo(at / "daemon.json")
    else:
        at.chmod(0o777)
        (at / "daemon.json").write_text(json.dumps({"pid": os.getpid()}))
    began = time.monotonic()
    assert Programs(far).probe().daemon == "none"
    assert time.monotonic() - began < 20
    if what == "shared":
        at.chmod(0o700)
        assert Programs(far).probe().daemon == "running"


def test_a_daemon_of_0_3_is_not_looked_for(released: Released, far: Far) -> None:
    """effects.yaml: its record is in a directory of another name."""
    at = far.home.parent / "tmp" / "humanize-4000000"
    at.mkdir(mode=0o700)
    (at / "daemon.json").write_text(json.dumps({"pid": os.getpid()}))
    assert Programs(far).probe().daemon == "none"


@pytest.mark.skipif(sys.platform != "linux", reason="macOS sets no XDG_RUNTIME_DIR")
@pytest.mark.parametrize("said", [None, ""], ids=["unset", "empty"])
@pytest.mark.parametrize("record", ["daemon.json", "hosts/one.json"])
def test_a_shell_without_a_runtime_directory_sees_a_login_s_daemon(
    released: Released,
    far: Far,
    said: str | None,
    record: str,
) -> None:
    """REQ-SDK-020, REQ-SDK-021: what it keeps in `/run/user/<uid>/hmz` is read."""
    far.logins = far.home.parent / "logins"
    far.logins.mkdir()
    far.run_dir = far.run_dir.rename(far.logins / "4000000")
    del far.env["XDG_RUNTIME_DIR"]
    if said is not None:
        far.env["XDG_RUNTIME_DIR"] = said
    for days, version in enumerate(("0.5.4", "0.5.3", "0.5.2", "0.5.1"), 1):
        far.unpacked(version, days)
    child = _daemon(far, far.programs / "0.5.1", record)
    try:
        Programs(far).provision()
        assert far.left() == ["0.5.1", "0.5.4", VERSION]
    finally:
        child.kill()
        child.communicate()
    assert Programs(far).remove(keep=1) == ["0.5.4", "0.5.1"]


def test_a_shell_that_does_not_know_where_a_daemon_is_has_nothing_removed(
    released: Released, far: Far
) -> None:
    """REQ-SDK-020: there is no `/run/user/<uid>` either."""
    if not Path("/proc/self/exe").exists():
        pytest.skip("a Mac has the one place")
    del far.env["XDG_RUNTIME_DIR"]
    for days, version in enumerate(("0.5.3", "0.5.2", "0.5.1"), 1):
        far.unpacked(version, days)
    Programs(far).provision()
    assert far.left() == ["0.5.1", "0.5.2", "0.5.3", VERSION]
    with pytest.raises(ProvisionError, match="XDG_RUNTIME_DIR"):
        Programs(far).remove(keep=1)


def test_what_is_there_is_said(released: Released, far: Far) -> None:
    """REQ-SDK-001."""
    found = Programs(far).probe()
    assert (found.versions, found.ready, found.earlier) == ((), False, "")
    assert (found.arch, found.daemon) == (MACHINE, "none")
    assert not far.data.exists()
    far.unpacked("0.6.0-beta.0", 1)
    far.unpacked("0.5.9", 2)
    far.unpacked("0.5.10", 3)
    far.unpacked("not-a-release", 0)
    far.has("hmz", "echo hmz 0.5.1")
    found = Programs(far).probe()
    assert found.versions == ("0.6.0-beta.0", "0.5.9", "0.5.10")
    assert (found.ready, found.earlier) == (False, "0.5.1")
    far.unpacked(VERSION)
    assert Programs(far).probe().ready


# --- a machine that is not reached


def test_a_channel_that_does_not_reach_it(released: Released, far: Far) -> None:
    """REQ-SDK-026."""
    far.cuts = lambda _: True
    for does in (Programs(far).probe, Programs(far).provision, Programs(far).remove):
        with pytest.raises(Unreachable, match="the connection was reset"):
            does()


def test_a_machine_that_does_not_answer(
    released: Released, far: Far, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-026."""
    monkeypatch.setattr("hmz.sdk._internal.reach.elsewhere._ASKING", 0.5)
    far.front = ("/bin/sh", "-c", "exec /bin/sleep 3")
    began = time.monotonic()
    with pytest.raises(Unreachable, match="did not answer in time"):
        Programs(far).probe()
    assert time.monotonic() - began < 2.5


def _ssh(far: Far, monkeypatch: pytest.MonkeyPatch, does: str = "") -> str:
    """The route to it by a stand-in `ssh`, or by one that `does` something else."""
    at = far.home.parent / "ssh"
    at.mkdir()
    given = " ".join(shlex.quote(f"{one}={said}") for one, said in far.env.items())
    does = does or f'for told; do :; done; exec env -i {given} /bin/sh -c "$told"'
    for one in ("ssh", "wsl.exe"):
        (at / one).write_text(f"#!/bin/sh\n{does}\n")
        (at / one).chmod(0o755)
    monkeypatch.setenv("PATH", f"{at}{os.pathsep}{os.environ['PATH']}")
    return "ssh://box"


@pytest.mark.parametrize("by", ["channel", "ssh"])
@pytest.mark.parametrize("source", ["fetch", "push"])
def test_what_a_profile_leaves_running_is_not_waited_for(
    released: Released, far: Far, monkeypatch: pytest.MonkeyPatch, by: str, source: Any
) -> None:
    """REQ-SDK-026: though it holds open what the command writes to."""
    pids = far.home.parent / "pids"
    (far.home / ".profile").write_text(
        f"(/bin/sleep 45 >/dev/null 2>&1 & echo $! >>'{pids}')\n"
    )
    at: Any = far if by == "channel" else _ssh(far, monkeypatch)
    began = time.monotonic()
    try:
        assert Programs(at).provision(source=source).how in {"fetched", "pushed"}
        assert Programs(at).probe().ready
        assert Programs(at).remove() == []
        assert time.monotonic() - began < 30
        _whole(far)
        assert far.left() == [VERSION]
    finally:
        every = [int(one) for one in pids.read_text().split()]
        gone = 0
        for pid in every:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                gone += 1
    # Nor ended: it is the user's.
    assert (len(every), gone) == (5, 0)


def test_a_machine_that_says_nothing_whole_is_let_go_of(
    released: Released, far: Far, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-026: what a command left behind is waited for no longer than one that ended."""
    pid = far.home.parent / "pid"
    does = f"/bin/sleep 45 & echo $! >'{pid}'; echo Not today.; exit 3"
    route = _ssh(far, monkeypatch, does)
    began = time.monotonic()
    try:
        with pytest.raises(Unreachable, match="Not today"):
            Programs(route).probe()
        assert time.monotonic() - began < 10
    finally:
        os.kill(int(pid.read_text()), signal.SIGKILL)


def test_a_caller_slow_to_be_told_hears_that_the_archive_came(
    released: Released, far: Far, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-019: whoever is told of it may take longer than the end is waited for."""
    # The end of `send` comes while the caller is still told how much was taken.
    route = _ssh(far, monkeypatch)
    far.has("cat", f'{shutil.which("cat")} "$@"; exec {shutil.which("sleep")} 1')
    sent = 0

    def heard(one: Any) -> None:
        nonlocal sent
        if one.step == "sending":
            sent += 1
            if sent == 2:
                time.sleep(2.5)

    assert Programs(route).provision(source="push", heard=heard).how == "pushed"
    assert sent > 1
    assert far.left() == [VERSION]


def test_a_beta_s_hmz_is_called_as_its_release_is(released: Released, far: Far) -> None:
    """REQ-SDK-001: Python writes the version of a pre-release in a way of its own."""
    for said, tag in (
        ("0.6.0b1", "0.6.0-beta.1"),
        ("0.6.0a12", "0.6.0-alpha.12"),
        ("0.5.1", "0.5.1"),
    ):
        far.has("hmz", f"echo hmz {said}")
        assert Programs(far).probe().earlier == tag


@pytest.mark.parametrize("does", ["exec cat /dev/zero", "exec yes 'Welcome to box'"])
def test_a_machine_that_prints_without_end_is_let_go_of(
    released: Released, far: Far, monkeypatch: pytest.MonkeyPatch, does: str
) -> None:
    """REQ-SDK-026."""
    began = time.monotonic()
    with pytest.raises(Unreachable, match="printed too much"):
        Programs(_ssh(far, monkeypatch, does)).probe()
    assert time.monotonic() - began < 20


def test_a_channel_that_prints_without_end_is_let_go_of(
    released: Released, far: Far
) -> None:
    """REQ-SDK-026."""
    far.front = ("/bin/sh", "-c", "/usr/bin/yes 'Welcome to box' | head -c 3000000")
    with pytest.raises(Unreachable, match="printed too much"):
        Programs(far).probe()


@pytest.mark.parametrize("ends", ["\r\n", "\r\n\r\n"])
def test_what_wsl_says_of_itself_is_said(
    released: Released, far: Far, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    """REQ-SDK-026: in UTF-16, as it does."""
    said = far.home.parent / "said"
    said.write_bytes(
        f"There is no distribution with the supplied name.\r\nError: Wsl/Näme{ends}".encode(
            "utf-16-le"
        )
    )
    _ssh(far, monkeypatch, f"cat '{said}'; exit 255")
    with pytest.raises(Unreachable) as failed:
        Programs("wsl:Nope").probe()
    assert str(failed.value) == "wsl:Nope could not be reached: Error: Wsl/Näme"


def test_a_user_who_may_not_log_in(released: Released, far: Far) -> None:
    """REQ-SDK-026."""
    far.env["SHELL"] = str(
        far.has("nologin", "echo This account is not available.; exit 1")
    )
    with pytest.raises(Unreachable, match="This account is not available"):
        Programs(far).probe()


@pytest.mark.parametrize(
    "at",
    [
        *("", "somewhere", "unix:", "tcp://host:1", "p2p", "ssh://", "LOCAL"),
        "ssh://-oProxyCommand=touch%20pwned",
        "ssh://-oProxyCommand=touch%20pwned@host",
        "ssh://host%0A-oProxyCommand=x",
        *(3, None),
    ],
)
def test_what_is_no_machine_is_refused(at: Any) -> None:
    """REQ-SDK-026: and reached for nothing."""
    with pytest.raises(ValueError):  # noqa: PT011 -- each says which it is
        Programs(at)


def test_a_checkout_puts_nothing_there(released: Released, far: Far) -> None:
    """REQ-SDK-024."""
    released.becomes("0.0.0")
    with pytest.raises(Unfetched, match="source"):
        Programs(far).provision()
    assert far.asked == []


# --- the script


def test_every_word_reaches_the_machine_as_it_is(tmp_path: Path) -> None:
    """REQ-SDK-012: through whatever login shell reads the one line `ssh` has."""
    said = "it's $HOME `id` !! \\n \\\\ \"\n* ~ =ls %s \\0101 é" * 60
    for shell in SHELLS:
        if (found := shutil.which(shell, path=THEIRS["PATH"])) is None:
            continue
        ran = subprocess.run(
            [found, "-c", script.told(["printf", "%s", said])],
            capture_output=True,
            check=True,
            env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        )
        assert ran.stdout.decode() == said, shell


@pytest.mark.parametrize(
    "mode", ["connect", "probe", "fetch", "send", "place", "remove"]
)
def test_the_command_for_ssh_is_short_enough(mode: str) -> None:
    """REQ-SDK-016: Dropbear, as OpenWrt has it, takes none of 9000 characters."""
    version, token = "0." + "9" * 58, "1" * 12 + "x" + "f" * 16
    archive = f"hmz-{version}-linux-aarch64.tar.gz"
    url = f"https://github.com/humanfia/humanize/releases/download/v{version}/{archive}"
    last = {"fetch": [url], "place": ["f" * 64], "remove": ["1000"]}.get(mode, [])
    first = [] if mode == "connect" else [token]
    argv = script.asks(mode, *first, version, *last)
    assert len(script.told(argv)) < 9000
    # And no less than what it says: nothing that is called is left out.
    text = argv[4]
    named = r"^(\w+)\(\) *\{"
    every = set(re.findall(named, script.SCRIPT.read_text("utf-8"), re.MULTILINE))
    held = set(re.findall(named, text, re.MULTILINE))
    bare = re.sub(r"\"[^\"$]*\"", "", text)
    said = r"(?:^|[;&|({!] ?|\b(?:then|do|if|machines) )(\w+)\b(?!\()"
    called = every & set(re.findall(said, bare, re.MULTILINE))
    assert called
    assert called <= held


def test_an_hmz_alone_carries_nothing(released: Released, far: Far) -> None:
    """REQ-SDK-013, REQ-CON-011, INV-SDK-001: whichever it is, it is asked its version alone."""
    asked = far.home / "asked"
    far.has("hmz", f"echo \"$*\" >>'{asked}'; echo hmz 0.5.1")
    assert far.run(script.asks("connect", "9.9.9")) == 1
    assert not asked.exists()
    assert far.said[-1:] == ["hmz-connector is not installed on this machine."]
    assert Programs(far).probe().earlier == "0.5.1"
    assert asked.read_text() == "--version\n"


def test_a_connector_of_another_platform_carries_nothing(far: Far) -> None:
    """REQ-SDK-013."""
    (far.unpacked("9.9.9") / "hmz-connector").write_bytes(b"\x7fELF of another machine")
    at = far.unpacked("0.5.9") / "hmz-connector"
    at.write_text('#!/bin/sh\necho "$@" by 0.5.9\n')
    assert far.run(script.asks("connect", "9.9.9")) == 0
    assert far.said[-1:] == ["stdio by 0.5.9"]


@pytest.mark.parametrize(
    "newer",
    [
        ("0.6.0", "0.5.9"),
        ("0.10.0", "0.9.0"),
        ("0.6.0", "0.6.0-rc.1"),
        ("0.6.0-rc.1", "0.6.0-beta.9"),
        ("0.6.0-beta.10", "0.6.0-beta.9"),
        ("0.6.0-beta.1", "0.6.0-beta"),
        ("0.6.0-beta", "0.6.0-alpha.9"),
        ("0.6.0-beta.x", "0.6.0-beta.9"),
        ("1.0.0", "0.99.99"),
    ],
)
def test_the_newest_release_there_carries_a_session(
    far: Far, newer: tuple[str, str]
) -> None:
    """REQ-SDK-013."""
    for one in newer:
        at = far.unpacked(one) / "hmz-connector"
        at.write_text(f'#!/bin/sh\necho "$@" by {one}\n')
    assert far.run(script.asks("connect", "9.9.9")) == 0
    assert far.said[-1:] == [f"stdio by {newer[0]}"]
