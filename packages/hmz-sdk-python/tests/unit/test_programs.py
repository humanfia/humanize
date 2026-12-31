"""`hmz.sdk.Programs` against `protocol/sdk/`: the programs of a release, put on this machine."""

from __future__ import annotations

import errno
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from typing import TYPE_CHECKING, Any

import pytest

import hmz.sdk.programs as module
from hmz.sdk import (
    Client,
    Programs,
    ProvisionError,
    Unfetched,
    Unreachable,
    Unsupported,
    Untrusted,
)
from tests.support import releases
from tests.support.releases import (
    KEPT,
    MACHINE,
    PLATFORM,
    PROGRAMS,
    VERSION,
    GitHub,
    Released,
    packed,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

LINKED = ("hmz-daemon", "hmz-connector")


@pytest.fixture(scope="module")
def certified(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    return releases.certified(tmp_path_factory.mktemp("certificates"))


@pytest.fixture
def github(certified: tuple[Path, Path]) -> Generator[GitHub]:
    with releases.serving(certified) as held:
        yield held


@pytest.fixture
def nowhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    releases.nowhere(tmp_path, monkeypatch)
    return tmp_path


@pytest.fixture
def released(
    nowhere: Path, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> Released:
    return Released(nowhere, github, monkeypatch)


@pytest.fixture
def machine(nowhere: Path) -> Path:
    """The directory this machine's processes find each other in."""
    at = nowhere / "run" / "hmz"
    (at / "hosts").mkdir(mode=0o700, parents=True)
    at.chmod(0o700)
    return at


@pytest.fixture
def started() -> Generator[Callable[[Path], int]]:
    """Runs a program that stays, from a file put where one of a release's is."""
    every: list[subprocess.Popen[bytes]] = []

    def starts(at: Path) -> int:
        named, at = at, at.resolve()
        then = at.parent.stat().st_mtime
        at.unlink()
        shutil.copy(shutil.which("bash") or "", at)
        at.chmod(0o755)
        os.utime(at.parent, (then, then))
        every.append(subprocess.Popen([named, "-c", "read _"], stdin=subprocess.PIPE))
        return every[-1].pid

    yield starts
    for one in every:
        one.kill()
        one.communicate()


def _puts(released: Released, *versions: str) -> None:
    """Puts the programs of these releases here, one after the other."""
    for one in versions:
        released.becomes(one)
        assert Programs().provision().how == "fetched"
        time.sleep(0.02)


def _contents(at: Path) -> dict[str, bytes]:
    return {
        str(one.relative_to(at)): one.read_bytes()
        for one in sorted(at.rglob("*"))
        if one.is_file()
    }


# --- what is put there


def test_a_release_is_put_there_once(released: Released, github: GitHub) -> None:
    """REQ-SDK-016."""
    umask = os.umask(0o002)
    said = Programs("local").provision()
    os.umask(umask)
    assert (said.version, said.at, said.how) == (VERSION, str(released.at), "fetched")
    assert github.asked == [released.url, f"https://{KEPT}/one?signed=yes"]
    there = _contents(released.at)
    assert sorted(there) == sorted(PROGRAMS)
    for name in there:
        assert (released.at / name).stat().st_mode & 0o777 == 0o755
        ran = subprocess.run([released.at / name], capture_output=True, check=True)
        assert ran.stdout.decode().strip() == name
    for one in (released.programs, *released.programs.rglob("*")):
        assert not one.stat().st_mode & 0o022, one
    assert released.programs.parent.stat().st_mode & 0o777 == 0o700
    assert released.left() == [VERSION]

    again = Programs().provision(source="push")
    assert (again.version, again.at, again.how) == (VERSION, said.at, "there")
    assert len(github.asked) == 2


def test_each_step_is_told_on_the_calling_thread(
    released: Released, github: GitHub, capfd: pytest.CaptureFixture[str]
) -> None:
    """`heard` of `Programs.provision`: and nothing is written to any stream."""
    heard: list[Any] = []
    threads: set[int] = set()

    def hears(one: Any) -> None:
        heard.append(one)
        threads.add(threading.get_ident())

    Programs().provision(heard=hears)
    steps = [one.step for one in heard]
    assert list(dict.fromkeys(steps)) == ["probing", "fetching", "unpacking"]
    assert threads == {threading.get_ident()}
    came = [(one.done, one.size) for one in heard if one.step == "fetching"]
    assert came[0] == (0, 0)
    assert came[-1] == (len(github.body), len(github.body))
    assert came == sorted(came)
    assert capfd.readouterr() == ("", "")


def test_no_python_is_put_there(released: Released, nowhere: Path) -> None:
    """REQ-SDK-017."""
    Programs().provision()
    every = [one.name.lower() for one in nowhere.rglob("*") if released.at.exists()]
    assert not [one for one in every if one.startswith(("python", "pip", "uv"))]
    assert not [one for one in every if one.endswith((".py", ".whl", ".pth"))]


# --- what is not taken


def test_one_byte_changed_is_not_unpacked(released: Released, github: GitHub) -> None:
    """REQ-SDK-018, INV-SDK-004."""
    released.unpacked("0.5.0")
    before = _contents(released.programs)
    half = len(github.body) // 2
    changed = bytes([github.body[half] ^ 1])
    github.body = github.body[:half] + changed + github.body[half + 1 :]
    with pytest.raises(Untrusted, match="SHA-256") as raised:
        Programs().provision()
    assert released.url in str(raised.value)
    assert released.left() == ["0.5.0"]
    assert _contents(released.programs) == before
    assert not (released.programs.parents[2] / "home/.local").exists()


def test_nothing_is_asked_for_in_the_clear(released: Released, github: GitHub) -> None:
    """INV-SDK-004: a redirect to `http` is not followed, whatever it would give."""
    github.leads = f"http://{KEPT}/one"
    with pytest.raises(Unfetched, match="https"):
        Programs().provision()
    assert github.asked == [released.url]
    assert released.left() == []


def test_whoever_no_authority_vouches_for_is_not_github(
    released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-SDK-004."""
    monkeypatch.delenv("SSL_CERT_FILE")
    with pytest.raises(Unfetched, match="certificate"):
        Programs().provision()
    assert github.asked == []
    assert released.left() == []


@pytest.mark.parametrize("fault", ["gone", "short", "long", "nobody", "proxy"])
def test_an_archive_that_does_not_come(
    fault: str, released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`Unfetched` names the archive, and never a proxy's address."""
    if fault == "gone":
        github.status = 404
    elif fault == "short":
        github.length = len(github.body) + 1
    elif fault == "long":
        github.length = 1 << 40
    elif fault == "nobody":
        monkeypatch.setenv("HTTPS_PROXY", "http://me:word@127.0.0.1:1")
    else:
        monkeypatch.setenv("HTTPS_PROXY", "http://me:pass:word@x:y")
    with pytest.raises(Unfetched) as raised:
        Programs().provision()
    assert released.url in str(raised.value)
    assert "word" not in str(raised.value)
    assert "\n" not in str(raised.value)
    assert released.left() == []


def _entry(name: str, kind: bytes, leads: str = "") -> tarfile.TarInfo:
    one = tarfile.TarInfo(name)
    one.type, one.linkname, one.mode = kind, leads, 0o777
    return one


@pytest.mark.parametrize("fault", ["link", "hard", "device", "less", "twice", "none"])
def test_an_archive_laid_out_otherwise_is_not_taken(
    fault: str, released: Released, github: GitHub
) -> None:
    others = [one for one in PROGRAMS if one != "hmz-connector"]
    github.body = {
        "link": lambda: packed(
            _entry("hmz-connector", tarfile.SYMTYPE, "/bin/sh"), *others
        ),
        "hard": lambda: packed(
            *others, _entry("hmz-connector", tarfile.LNKTYPE, "hmz-daemon")
        ),
        "device": lambda: packed(_entry("hmz-connector", tarfile.FIFOTYPE), *others),
        "less": lambda: packed(*others),
        "twice": lambda: packed(*PROGRAMS, "hmz-connector"),
        "none": lambda: b"not an archive",
    }[fault]()
    released.becomes(VERSION)
    with pytest.raises(ProvisionError):
        Programs().provision()
    assert released.left() == []


def test_nothing_is_written_outside_or_by_another_name(
    released: Released, github: GitHub, nowhere: Path
) -> None:
    whole = str(nowhere / "whole")
    github.body = packed(
        "../beside",
        "bin/../../beside",
        whole,
        "README",
        _entry("bin", tarfile.SYMTYPE, str(nowhere)),
        _entry("other", tarfile.SYMTYPE, "/bin/sh"),
        *PROGRAMS,
    )
    released.becomes(VERSION)
    Programs().provision()
    assert sorted(_contents(released.at)) == sorted(PROGRAMS)
    assert not any(one.is_symlink() for one in released.programs.rglob("*"))
    assert released.left() == [VERSION]
    assert not (nowhere / "whole").exists()
    assert not (nowhere / "linux-x86_64").exists()


def test_programs_that_cannot_be_written(released: Released) -> None:
    """`ProvisionError`, of a machine and not of the network."""
    released.programs.parent.mkdir(parents=True)
    released.programs.write_text("a file of somebody's")
    with pytest.raises(ProvisionError) as raised:
        Programs().provision()
    assert type(raised.value) is ProvisionError
    assert released.programs.read_text() == "a file of somebody's"


def test_a_disk_that_fills_up_at_the_end_is_said(released: Released) -> None:
    """`ProvisionError`, where the last of what came is written as the file is closed."""
    import resource

    kind = resource.RLIMIT_FSIZE
    before = resource.getrlimit(kind)
    resource.setrlimit(kind, (100, before[1]))
    try:
        with pytest.raises(ProvisionError) as raised:
            Programs().provision()
    finally:
        resource.setrlimit(kind, before)
    assert type(raised.value) is ProvisionError
    assert str(released.at) in str(raised.value)
    assert released.left() == []


def test_a_proxy_s_password_is_for_the_proxy_alone(
    released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """INV-SDK-004: where GitHub leads is met without the proxy that github.com is met by."""
    import socket

    real = socket.getaddrinfo

    def finds(host: Any, *rest: Any, **named: Any) -> Any:
        return real("127.0.0.1" if host == KEPT else host, *rest, **named)

    monkeypatch.setattr(socket, "getaddrinfo", finds)
    monkeypatch.setenv("HTTPS_PROXY", f"http://me:word@127.0.0.1:{github.port}")
    monkeypatch.setenv("NO_PROXY", KEPT)
    github.leads = f"https://{KEPT}:{github.direct}/one"
    assert Programs().provision().how == "fetched"
    told = [
        (whom, any("authorization" in one.lower() for one in said))
        for whom, said in github.told
    ]
    assert told == [("proxy", True), ("github.com", False), (KEPT, False)]

    # And where it is met by the proxy too, that is told it again.
    monkeypatch.delenv("NO_PROXY")
    github.leads = f"https://{KEPT}/one"
    github.told.clear()
    released.becomes("0.6.0")
    assert Programs().provision().how == "fetched"
    assert ["Proxy-Authorization" in said for _, said in github.told] == [
        *(True, False),
        *(True, False),
    ]


def test_what_leads_to_the_archive_is_not_read(
    released: Released, github: GitHub
) -> None:
    """However much a redirect says of itself, it is held to no less than the archive is."""
    github.ends.clear()
    assert Programs().provision().how == "fetched"
    assert not github.ends.is_set()
    assert released.left() == [VERSION]


def test_a_fetch_that_never_ends_is_given_up(
    released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`Unreachable`: however little of it comes at a time, 900 seconds are all it has."""
    ahead = 0.0
    real = time.monotonic

    def hears(one: Any) -> None:
        nonlocal ahead
        if one.done:
            ahead = 901.0

    monkeypatch.setattr(time, "monotonic", lambda: real() + ahead)
    with pytest.raises(Unreachable, match="900 seconds"):
        Programs().provision(heard=hears)
    assert released.left() == []


# --- whole or not there


@pytest.mark.parametrize("call", ["mkdir", "rmdir"])
def test_an_interrupt_at_any_moment_leaves_nothing(
    call: str, released: Released, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As the directory it works in is made, and as that is taken away."""
    real, came = getattr(os, call), 0

    def ends(at: Any, *rest: Any, **named: Any) -> None:
        nonlocal came
        first = not came and os.path.basename(os.fsdecode(at)).startswith(  # noqa: PTH119
            ".new-"
        )
        if call == "rmdir" and first:
            came += 1
            raise KeyboardInterrupt
        real(at, *rest, **named)
        if first:
            came += 1
            raise KeyboardInterrupt

    monkeypatch.setattr(os, call, ends)
    with pytest.raises(KeyboardInterrupt) as raised:
        Programs().provision()
    # Not once whatever holds the frames of it has let go: a signal ends a process before that.
    assert [one for one in released.left() if one.startswith(".")] == []
    assert raised.value.__traceback__ is not None


def test_two_callers_at_once(released: Released, github: GitHub) -> None:
    """REQ-SDK-019."""
    github.halts.clear()
    said: list[Any] = []

    def provisions() -> None:
        said.append(Programs().provision())

    both = [threading.Thread(target=provisions) for _ in range(2)]
    for one in both:
        one.start()
    ending = time.monotonic() + 30
    while len(released.left()) < 2:
        assert time.monotonic() < ending
        time.sleep(0.01)
    # Half of each is here, and nothing by the name of the release.
    assert not released.at.exists()
    github.halts.set()
    for one in both:
        one.join(30)
    assert [one.at for one in said] == [str(released.at)] * 2
    assert sorted(_contents(released.at)) == sorted(PROGRAMS)
    assert released.left() == [VERSION]


def test_what_is_there_in_part_is_made_whole(released: Released) -> None:
    (released.unpacked(VERSION) / "hmz-connector").unlink()
    assert Programs().provision().how == "fetched"
    assert sorted(_contents(released.at)) == sorted(PROGRAMS)
    assert released.left() == [VERSION]


# --- what runs


def test_a_daemon_of_an_earlier_release_is_let_be(
    released: Released, machine: Path, started: Callable[[Path], int]
) -> None:
    """REQ-SDK-020."""
    pid = started(released.unpacked("0.5.0", days=9) / "hmz-daemon")
    (machine / "daemon.json").write_text(json.dumps({"pid": pid}))
    released.unpacked("0.5.1", days=8)
    released.unpacked("0.5.2", days=7)
    before = _contents(released.programs / "0.5.0")

    assert Programs().provision().how == "fetched"
    assert released.left() == ["0.5.0", "0.5.2", VERSION]
    assert Programs().remove(keep=1) == ["0.5.2"]
    assert released.left() == ["0.5.0", VERSION]
    assert _contents(released.programs / "0.5.0") == before
    os.kill(pid, 0)
    assert Programs().probe().daemon == "none"  # it does not listen, as one would


def test_a_daemon_started_by_its_link_is_let_be(
    released: Released,
    nowhere: Path,
    machine: Path,
    started: Callable[[Path], int],
) -> None:
    """REQ-SDK-020: the link leads elsewhere by the time what it was started from is looked for."""
    link = nowhere / "home/.local/bin/hmz-daemon"
    link.parent.mkdir(parents=True)
    link.symlink_to(released.unpacked("0.5.0", days=9) / "hmz-daemon")
    (machine / "daemon.json").write_text(json.dumps({"pid": started(link)}))
    _puts(released, "0.6.0", "0.6.1")
    assert link.readlink() == released.programs / "0.6.1/hmz-daemon"
    assert "0.5.0" in released.left()


def test_programs_in_part_that_a_daemon_runs_from_are_not_replaced(
    released: Released,
    github: GitHub,
    machine: Path,
    started: Callable[[Path], int],
) -> None:
    """REQ-SDK-020."""
    at = released.unpacked(VERSION)
    pid = started(at / "hmz-daemon")
    (at / "hmz-connector").unlink()
    (machine / "daemon.json").write_text(json.dumps({"pid": pid}))
    before = _contents(at)
    with pytest.raises(ProvisionError):
        Programs().provision()
    assert _contents(at) == before
    assert github.asked == []


def test_a_runner_that_outlived_its_daemon(
    released: Released, machine: Path, started: Callable[[Path], int]
) -> None:
    """REQ-SDK-021."""
    pid = started(released.unpacked("0.5.0", days=9) / "hmz-daemon")
    (machine / "hosts/0123456789abcdef.json").write_text(json.dumps({"pid": pid}))
    _puts(released, "0.6.0", "0.6.1")
    assert released.left() == ["0.5.0", "0.6.0", "0.6.1"]


@pytest.mark.parametrize(
    "said", ["not json", '{"pid": "one"}', "[]"], ids=["text", "pid", "list"]
)
def test_a_record_that_cannot_be_read_has_nothing_removed(
    said: str, released: Released, machine: Path
) -> None:
    """REQ-SDK-021: what runs is not known, so all of it may be in use."""
    released.unpacked("0.5.0", days=9)
    (machine / "hosts/0123456789abcdef.json").write_text(said)
    _puts(released, "0.6.0", "0.6.1")
    assert released.left() == ["0.5.0", "0.6.0", "0.6.1"]
    with pytest.raises(ProvisionError):
        Programs().remove(keep=1)
    assert released.left() == ["0.5.0", "0.6.0", "0.6.1"]


@pytest.mark.skipif(sys.platform != "linux", reason="macOS sets no XDG_RUNTIME_DIR")
@pytest.mark.parametrize("said", [None, "", "/"], ids=["unset", "empty", "root's"])
def test_a_shell_that_does_not_know_where_a_daemon_is_has_nothing_removed(
    said: str | None,
    released: Released,
    machine: Path,
    started: Callable[[Path], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REQ-SDK-020: it names no directory of the user's, and `/run/user` has none either."""
    monkeypatch.setattr("hmz.sdk.programs._LOGINS", machine.parent / "none")
    pid = started(released.unpacked("0.5.0", days=9) / "hmz-daemon")
    (machine / "daemon.json").write_text(json.dumps({"pid": pid}))
    released.unpacked("0.5.1", days=8)
    run = str(machine.parent)
    if said is None:
        monkeypatch.delenv("XDG_RUNTIME_DIR")
    else:
        monkeypatch.setenv("XDG_RUNTIME_DIR", said)
    _puts(released, "0.6.0", "0.6.1")
    assert released.left() == ["0.5.0", "0.5.1", "0.6.0", "0.6.1"]
    with pytest.raises(ProvisionError, match="XDG_RUNTIME_DIR"):
        Programs().remove(keep=1)
    monkeypatch.setenv("XDG_RUNTIME_DIR", run)
    _puts(released, "0.6.2")
    assert released.left() == ["0.5.0", "0.6.1", "0.6.2"]


@pytest.mark.skipif(sys.platform != "linux", reason="macOS sets no XDG_RUNTIME_DIR")
@pytest.mark.parametrize("record", ["daemon.json", "hosts/0123456789abcdef.json"])
@pytest.mark.parametrize("said", [None, ""], ids=["unset", "empty"])
def test_a_shell_without_a_runtime_directory_sees_a_login_s_daemon(
    said: str | None,
    record: str,
    released: Released,
    machine: Path,
    started: Callable[[Path], int],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """REQ-SDK-020, REQ-SDK-021: cron and `su` set no `XDG_RUNTIME_DIR`; a login does."""
    logins = tmp_path / "logins"
    logins.mkdir()
    (logins / str(os.getuid())).symlink_to(machine.parent)
    monkeypatch.setattr("hmz.sdk.programs._LOGINS", logins)
    pid = started(released.unpacked("0.5.0", days=9) / "hmz-daemon")
    (machine / record).write_text(json.dumps({"pid": pid}))
    released.unpacked("0.5.1", days=8)
    if said is None:
        monkeypatch.delenv("XDG_RUNTIME_DIR")
    else:
        monkeypatch.setenv("XDG_RUNTIME_DIR", said)
    _puts(released, "0.6.0", "0.6.1")
    assert released.left() == ["0.5.0", "0.6.0", "0.6.1"]


@pytest.mark.skipif(sys.platform != "linux", reason="macOS sets no XDG_RUNTIME_DIR")
def test_such_a_shell_puts_programs_in_an_empty_directory(
    released: Released, machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-020: nothing runs from what holds nothing."""
    monkeypatch.setattr("hmz.sdk.programs._LOGINS", machine.parent / "none")
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    released.at.mkdir(parents=True)
    assert Programs().provision().how == "fetched"
    assert sorted(_contents(released.at)) == sorted(PROGRAMS)


@pytest.mark.skipif(sys.platform != "linux", reason="macOS sets no XDG_RUNTIME_DIR")
def test_such_a_shell_says_which_programs_in_part_to_remove(
    released: Released, github: GitHub, machine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-020: a daemon it does not see may run from them, which the user can tell."""
    monkeypatch.setattr("hmz.sdk.programs._LOGINS", machine.parent / "none")
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    (released.unpacked(VERSION) / "hmz-connector").unlink()
    before = _contents(released.at)
    with pytest.raises(ProvisionError) as raised:
        Programs().provision()
    for told in ("XDG_RUNTIME_DIR", f"remove {released.at} ", "no daemon"):
        assert told in str(raised.value)
    assert _contents(released.at) == before
    assert github.asked == []
    shutil.rmtree(released.at)
    assert Programs().provision().how == "fetched"


def _service(nowhere: Path, monkeypatch: pytest.MonkeyPatch, *words: str) -> None:
    """The user's login service, as `hmz service install` writes one that runs these words."""
    if sys.platform == "darwin":
        at = nowhere / "home/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist"
        said = plistlib.dumps({"ProgramArguments": list(words)})
    else:
        at = nowhere / "config/systemd/user/hmz-daemon.service"
        start = " ".join(
            json.dumps(one.replace("$", "$$").replace("%", "%%")) for one in words
        )
        said = f"[Unit]\n\n[Service]\nExecStart={start}\nRestart=always\n".encode()
    at.parent.mkdir(parents=True)
    at.write_bytes(said)


@pytest.mark.parametrize("linked", [False, True])
def test_a_login_service_that_names_them(
    linked: bool, released: Released, nowhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-021, of a service that names the program, or a link of the user's to it."""
    named = released.unpacked("0.5.0", days=9) / "hmz-daemon"
    if linked:
        link = nowhere / "a 100% $link"
        link.symlink_to(named)
        named = link
    _service(
        nowhere, monkeypatch, "/bin/sh", "-c", 'exec "$0" "$@"', str(named), "serve"
    )
    _puts(released, "0.6.0", "0.6.1")
    assert released.left() == ["0.5.0", "0.6.0", "0.6.1"]


def test_a_login_service_that_cannot_be_read_has_nothing_removed(
    released: Released, nowhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _service(nowhere, monkeypatch, "/bin/sh")
    for one in nowhere.rglob("*hmz.daemon.plist"):
        one.write_bytes(b"not a plist")
    for one in nowhere.rglob("hmz-daemon.service"):
        one.write_text('[Service]\nExecStart="/bin/sh\n')
    released.unpacked("0.5.0", days=9)
    _puts(released, "0.6.0", "0.6.1")
    assert released.left() == ["0.5.0", "0.6.0", "0.6.1"]


def test_the_third_release(released: Released) -> None:
    """REQ-SDK-021."""
    _puts(released, "0.6.0", "0.6.1", "0.7.0")
    assert released.left() == ["0.6.1", "0.7.0"]
    # The one put there last, and not the latest one there is.
    _puts(released, "0.6.0")
    assert released.left() == ["0.6.0", "0.7.0"]


# --- nothing unasked


@pytest.mark.usefixtures("released")
def test_a_client_that_finds_no_daemon_fetches_none(github: GitHub) -> None:
    """REQ-SDK-022."""
    with pytest.raises(OSError, match="hmz-daemon") as raised:
        Client.local()
    assert f"hmz-daemon-{VERSION}-{PLATFORM}.tar.gz" in str(raised.value)
    assert f"programs/{VERSION}" in str(raised.value)
    assert Programs().probe().ready is False
    assert github.asked == []


def test_a_machine_no_build_is_for(
    released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-023."""
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr("platform.machine", lambda: "riscv64")
    with pytest.raises(Unsupported) as raised:
        Programs().provision()
    assert "linux" in str(raised.value)
    assert "riscv64" in str(raised.value)
    assert github.asked == []
    assert not released.programs.parent.exists()


@pytest.mark.parametrize("states", [False, True])
def test_a_checkout(
    states: bool, released: Released, github: GitHub, nowhere: Path
) -> None:
    """REQ-SDK-024, whatever lies beside the module."""
    released.becomes("0.0.0")
    if not states:
        released.manifest.unlink()
    with pytest.raises(Unfetched, match="source"):
        Programs().provision()
    assert github.asked == []
    assert not (nowhere / "data").exists()


@pytest.mark.parametrize("how", ["other platform", "exits"])
def test_the_programs_of_another_platform(
    how: str, released: Released, github: GitHub
) -> None:
    """REQ-SDK-028."""
    at = released.unpacked(VERSION)
    said = b"\x7fELF of another machine" if how != "exits" else b"#!/bin/sh\nexit 126\n"
    (at / "hmz-daemon").write_bytes(said)
    (at / "hmz-connector").unlink()
    before = _contents(released.programs)
    with pytest.raises(Unsupported, match="another platform") as raised:
        Programs().provision()
    assert str(at) in str(raised.value)
    assert _contents(released.programs) == before
    assert github.asked == []


# --- probe and remove


def test_what_is_on_this_machine(
    released: Released, nowhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    released.unpacked("0.5.0", days=2)
    released.unpacked("0.4.9", days=1)
    (released.programs / "mine").mkdir()
    (released.programs / "0.4.0").mkdir()
    on_path = nowhere / "path"
    on_path.mkdir()
    (on_path / "hmz").write_text("#!/bin/sh\necho hmz 0.5.3b2\n")
    (on_path / "hmz").chmod(0o755)
    monkeypatch.setenv("PATH", str(on_path), prepend=os.pathsep)
    before = _contents(nowhere)
    said = Programs().probe()
    assert said.system == PLATFORM.partition("-")[0]
    assert said.arch == MACHINE
    assert said.versions == ("0.4.9", "0.5.0")
    assert (said.ready, said.earlier, said.daemon) == (False, "0.5.3-beta.2", "none")
    assert _contents(nowhere) == before
    assert not (nowhere / "run/hmz").exists()

    Programs().provision()
    (on_path / "hmz").write_text("#!/bin/sh\nexit 1\n")
    said = Programs().probe()
    assert said.versions == (VERSION, "0.4.9")
    assert (said.ready, said.earlier) == (True, "")


def test_what_is_removed_is_said(released: Released) -> None:
    for days, one in enumerate(("0.6.9", "0.5.2", "0.5.1", "0.5.0"), 1):
        released.unpacked(one, days=days)
    released.unpacked(VERSION, days=9)
    (released.programs / "mine").mkdir()
    assert Programs().remove(keep=3) == ["0.5.1", "0.5.0"]
    assert Programs().remove() == ["0.5.2"]
    assert Programs().remove() == []
    assert Programs().remove(keep=1) == ["0.6.9"]
    assert released.left() == [VERSION, "mine"]
    for keep in (0, -1):
        with pytest.raises(ValueError, match="keep"):
            Programs().remove(keep=keep)


# --- the links to them


def test_the_links_lead_to_the_release_put_there_last(
    released: Released, nowhere: Path
) -> None:
    links = nowhere / "home/.local/bin"
    for version in ("0.6.0", "0.6.1"):
        _puts(released, version)
        for name in LINKED:
            assert (links / name).readlink() == released.programs / version / name


def test_the_links_of_programs_that_are_there(
    released: Released, nowhere: Path
) -> None:
    """Those of a fetch that was killed before it made them, and of an earlier release again."""
    links = nowhere / "home/.local/bin"
    released.unpacked("0.6.0", days=1)
    released.becomes("0.6.0")
    for one in ("0.6.0", "0.6.1", "0.6.0"):
        released.becomes(one)
        Programs().provision()
        for name in LINKED:
            assert (links / name).readlink() == released.programs / one / name


@pytest.mark.parametrize("apart", [False, True])
def test_a_link_is_never_away_as_it_is_made_anew(
    apart: bool, released: Released, nowhere: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """But where the programs are on another file system than it is."""
    link = nowhere / "home/.local/bin/hmz-daemon"
    _puts(released, "0.6.0", "0.6.1")
    away = 0
    done = threading.Event()

    def watches() -> None:
        nonlocal away
        while not done.is_set():
            away += not link.is_symlink()

    if apart:

        def replaces(*_: object) -> None:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

        monkeypatch.setattr(os, "replace", replaces)
    watching = threading.Thread(target=watches)
    watching.start()
    try:
        for one in ("0.6.0", "0.6.1") * 100:
            released.becomes(one)
            assert Programs().provision().how == "there"
            assert link.readlink() == released.programs / one / "hmz-daemon"
    finally:
        done.set()
        watching.join()
    assert apart or not away
    assert released.left() == ["0.6.0", "0.6.1"]


def test_a_link_to_what_is_removed_leads_to_what_is_kept(
    released: Released, nowhere: Path
) -> None:
    links = nowhere / "home/.local/bin"
    _puts(released, "0.6.0", "0.6.1")
    released.unpacked(VERSION, days=9)
    (links / "hmz-connector").unlink()
    released.becomes(VERSION)
    assert Programs().remove() == ["0.6.0"]
    assert (links / "hmz-daemon").readlink() == released.programs / "0.6.1/hmz-daemon"
    assert Programs().remove(keep=1) == ["0.6.1"]
    assert (links / "hmz-daemon").readlink() == released.at / "hmz-daemon"
    assert not (links / "hmz-connector").is_symlink()


def test_what_is_there_by_those_names_and_is_no_such_link_stays(
    released: Released, nowhere: Path
) -> None:
    links = nowhere / "home/.local/bin"
    links.mkdir(parents=True)
    (links / "hmz-daemon").write_text("the user's own")
    (links / "hmz-connector").symlink_to("/usr/bin/true")
    _puts(released, "0.6.0")
    assert (links / "hmz-daemon").read_text() == "the user's own"
    assert str((links / "hmz-connector").readlink()) == "/usr/bin/true"


def test_the_manifest_is_the_one_beside_the_module() -> None:
    assert module.__file__ is not None
    assert str(module.MANIFEST) == module.__file__.removesuffix(".py") + ".json"
