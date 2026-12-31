"""The programs of a release as `hmz` has them fetched, and what it says on the way.

That what comes is checked, whole, and nobody else's is what
`packages/hmz-sdk-python/tests/unit/test_programs.py` holds the SDK to, which does it.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.request
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.cli import main, programs
from tests.support import releases
from tests.support.releases import (
    BUILDS,
    KEPT,
    PLATFORM,
    PROGRAMS,
    VERSION,
    GitHub,
    packed,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path


@pytest.fixture(scope="module")
def certified(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    return releases.certified(tmp_path_factory.mktemp("certificates"))


@pytest.fixture
def github(certified: tuple[Path, Path]) -> Generator[GitHub]:
    with releases.serving(certified) as held:
        yield held


class Released(releases.Released):
    """An `hmz` of a release, on a machine of its own."""

    def starts(self, *argv: str) -> subprocess.Popen[str]:
        """The same hmz, in a process of its own."""
        line = (
            "import importlib, sys; from pathlib import Path; from hmz.cli import main; "
            "from hmz.sdk import programs; "
            f"programs.MANIFEST = Path({str(self.manifest)!r})\n"
            f"for one in {releases.CLIENTS!r}:\n"
            f" importlib.import_module(one).version = lambda: {self.version!r}\n"
            "sys.exit(main(sys.argv[1:]))"
        )
        return subprocess.Popen(
            [sys.executable, "-c", line, *argv],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )


@pytest.fixture
def nowhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Directories of its own, and a checkout that has built no `hmz-daemon`."""
    releases.nowhere(tmp_path, monkeypatch)


@pytest.fixture
def released(
    tmp_path: Path, github: GitHub, monkeypatch: pytest.MonkeyPatch, nowhere: None
) -> Released:
    del nowhere
    return Released(tmp_path, github, monkeypatch)


def _said(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


# --- `hmz update --programs`


def test_the_programs_of_the_release_are_fetched_once(
    released: Released, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-017, and hmz-update(1): `version`, `path` and `fetched`."""
    umask = os.umask(0o002)
    assert main(["update", "--programs", "--json"]) == 0
    said = capsys.readouterr()
    os.umask(umask)
    fields = {"version": VERSION, "path": str(released.at)}
    assert json.loads(said.out) == {**fields, "fetched": True}
    assert said.err == ""
    assert github.asked == [released.url, f"https://{KEPT}/one?signed=yes"]
    files = [one for one in released.at.rglob("*") if one.is_file()]
    assert sorted(str(one.relative_to(released.at)) for one in files) == sorted(
        PROGRAMS
    )
    for one in files:
        assert one.stat().st_mode & 0o777 == 0o755
        ran = subprocess.run([one], capture_output=True, text=True, check=True)
        assert ran.stdout.strip() == str(one.relative_to(released.at))
    # Nobody else is to put a program there, whatever the umask leaves them.
    for one in (released.programs, *released.programs.rglob("*")):
        assert not one.stat().st_mode & 0o022, one
    assert released.programs.parent.stat().st_mode & 0o777 == 0o700
    assert released.left() == [VERSION]

    assert main(["update", "--programs", "--json"]) == 0
    assert _said(capsys) == {**fields, "fetched": False}
    assert len(github.asked) == 2


def test_the_mode_of_a_data_directory_already_there_is_left(
    released: Released, github: GitHub
) -> None:
    """The fetch makes that directory its user's alone only where it makes it at all."""
    data = released.programs.parent
    data.mkdir(parents=True)
    data.chmod(0o750)
    assert main(["update", "--programs"]) == 0
    assert github.asked
    assert data.stat().st_mode & 0o777 == 0o750


def test_the_place_of_the_programs_is_said_to_a_reader(
    released: Released, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["update", "--programs"]) == 0
    said = capsys.readouterr()
    assert str(released.at) in said.out

    # And nothing else, once they are there: an app shows a line on standard error as it comes.
    asked = len(released.github.asked)
    assert main(["update", "--programs"]) == 0
    again = capsys.readouterr()
    assert (again.out, again.err) == (said.out, "")
    assert len(released.github.asked) == asked


def test_an_archive_unpacked_by_hand_is_used_as_it_is(
    released: Released, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    released.unpacked(VERSION)
    assert main(["update", "--programs", "--json"]) == 0
    assert _said(capsys)["fetched"] is False
    assert github.asked == []


def test_what_is_there_and_cannot_be_run_is_put_right(
    released: Released, capsys: pytest.CaptureFixture[str]
) -> None:
    (released.unpacked(VERSION) / "hmz-daemon").chmod(0o644)
    assert main(["update", "--programs", "--json"]) == 0
    assert _said(capsys)["fetched"] is True
    assert (released.at / BUILDS[0]).is_file()
    assert released.left() == [VERSION]


@pytest.mark.usefixtures("nowhere")
def test_a_checkout_has_no_programs_to_fetch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-017, of `hmz` run from a checkout: this one."""
    assert main(["update", "--programs", "--json"]) == 1
    error = _said(capsys)["error"]
    assert error["code"] == 0
    assert "source" in error["message"]
    assert main(["ctl", "run"]) == 4
    assert not (tmp_path / "data").exists()


def test_a_machine_nothing_is_built_for_is_said(
    released: Released, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    released.becomes(VERSION, builds="plan9-mips")
    assert main(["update", "--programs"]) == 1
    assert PLATFORM in capsys.readouterr().err
    assert github.asked == []


def test_an_archive_with_one_byte_changed_is_not_unpacked(
    released: Released, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-018."""
    released.unpacked("0.5.0")
    half = len(github.body) // 2
    changed = bytes([github.body[half] ^ 1])
    github.body = github.body[:half] + changed + github.body[half + 1 :]
    assert main(["update", "--programs", "--json"]) == 1
    assert "SHA-256" in _said(capsys)["error"]["message"]
    assert released.left() == ["0.5.0"]


@pytest.mark.parametrize("fault", ["gone", "plain", "short", "long", "nobody", "proxy"])
def test_an_archive_that_does_not_come_is_said_with_what_to_do(
    fault: str,
    released: Released,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    released.unpacked("0.5.0")
    if fault == "gone":
        github.status, why = 404, "404"
    elif fault == "plain":
        github.leads, why = f"http://{KEPT}/one", "http"
    elif fault == "short":
        github.length, why = len(github.body) + 1, "ended"
    elif fault == "long":
        github.length, why = 1 << 40, "large"
    elif fault == "nobody":
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            port = taken.getsockname()[1]
        monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{port}")
        why = "refused"
    else:
        monkeypatch.setenv("HTTPS_PROXY", "http://me:pass:word@x:y")
        why = "proxy"
    assert main(["update", "--programs"]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    # The last line says it all: what comes before is how far it was.
    last = said.err.splitlines()[-1]
    assert last.startswith("hmz update: ")
    assert said.err.count("hmz update: ") == 1
    for told in (released.url, why, "`hmz update --programs`", str(released.at)):
        assert told in last
    assert "word" not in said.err
    assert not any(one.startswith("http://") for one in github.asked)
    assert released.left() == ["0.5.0"]


def test_nobody_else_is_taken_for_github(
    released: Released,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("SSL_CERT_FILE")
    assert main(["update", "--programs"]) == 1
    assert "certificate" in capsys.readouterr().err
    assert released.left() == []


@pytest.fixture
def another(tmp_path: Path) -> str:
    """The file of an authority that did not sign for GitHub here."""
    (tmp_path / "another").mkdir()
    return str(releases.certified(tmp_path / "another")[0])


@pytest.mark.parametrize(
    ("file", "bundle", "shipped"),
    [
        pytest.param("github", "another", "another", id="SSL_CERT_FILE"),
        pytest.param(None, "github", "another", id="REQUESTS_CA_BUNDLE"),
        pytest.param("", "github", "another", id="REQUESTS_CA_BUNDLE, the other empty"),
        pytest.param(None, None, "github", id="certifi"),
        pytest.param("", "", "github", id="certifi, both empty"),
        # The first there is, and no other beside it.
        pytest.param("another", "github", "github", id="not after SSL_CERT_FILE"),
        pytest.param(None, "another", "github", id="not after REQUESTS_CA_BUNDLE"),
    ],
)
def test_one_file_alone_says_who_is_trusted(
    file: str | None,
    bundle: str | None,
    shipped: str,
    another: str,
    released: Released,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-017, and `{tls:ca}` of protocol/cli/effects.yaml, as sentry-sdk chooses it."""
    files = {"github": str(github.authority), "another": another, "": ""}
    for name, one in (("SSL_CERT_FILE", file), ("REQUESTS_CA_BUNDLE", bundle)):
        if one is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, files[one])
    monkeypatch.setattr("certifi.where", lambda: files[shipped])
    trusted = (file or bundle or shipped) == "github"
    assert main(["update", "--programs", "-q"]) == (0 if trusted else 1)
    assert released.left() == ([VERSION] if trusted else [])
    assert ("certificate" in capsys.readouterr().err) is not trusted


def test_the_certificates_of_the_system_are_not_read(
    released: Released,
    github: GitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """protocol/cli/effects.yaml: neither those nor `SSL_CERT_DIR` is on its lists."""
    from cryptography import x509

    # OpenSSL looks for an authority there by the hash of its name: of the DER of it, but for
    # the head of the sequence it is.
    pem = github.authority.read_bytes()
    name = x509.load_pem_x509_certificate(pem).subject.public_bytes()[2:]
    hashed = int.from_bytes(
        hashlib.sha1(name, usedforsecurity=False).digest()[:4], "little"
    )
    (tmp_path / "certs").mkdir()
    (tmp_path / "certs" / f"{hashed:08x}.0").write_bytes(pem)
    monkeypatch.delenv("SSL_CERT_FILE")
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path / "certs"))
    # What does read them takes GitHub for itself by that.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    with urllib.request.urlopen(released.url, context=context) as answer:  # noqa: S310 -- https
        assert answer.read() == github.body
    assert main(["update", "--programs"]) == 1
    assert "certificate" in capsys.readouterr().err
    assert released.left() == []


@pytest.mark.parametrize("name", ["SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"])
@pytest.mark.parametrize("holds", [None, ""])
def test_certificates_that_cannot_be_read_are_said_by_their_file(
    name: str,
    holds: str | None,
    released: Released,
    github: GitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """And no others are taken in their place."""
    named = tmp_path / "named.pem"
    if holds is not None:
        named.write_text(holds)
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(github.authority))
    monkeypatch.delenv("SSL_CERT_FILE")
    monkeypatch.setenv(name, str(named))
    monkeypatch.setattr("certifi.where", lambda: str(github.authority))
    assert main(["update", "--programs"]) == 1
    assert str(named) in capsys.readouterr().err.splitlines()[-1]
    assert github.asked == []
    assert released.left() == []


def test_only_the_programs_agreed_on_are_taken(
    released: Released, github: GitHub, tmp_path: Path
) -> None:
    others = ["../beside", str(tmp_path / "whole"), "bin/linux-x86_64/other", "README"]
    github.body = packed(*others, *(f"./{one}" for one in PROGRAMS))
    released.becomes(VERSION)
    assert main(["update", "--programs", "-q"]) == 0
    files = [one for one in released.at.rglob("*") if not one.is_dir()]
    assert sorted(str(one.relative_to(released.at)) for one in files) == sorted(
        PROGRAMS
    )
    assert released.left() == [VERSION]
    assert not (tmp_path / "whole").exists()


@pytest.mark.parametrize("fault", ["link", "less", "twice", "no archive"])
def test_an_archive_laid_out_otherwise_is_not_taken(
    fault: str,
    released: Released,
    github: GitHub,
    capsys: pytest.CaptureFixture[str],
) -> None:
    link = tarfile.TarInfo("hmz-daemon")
    link.type, link.linkname = tarfile.SYMTYPE, "/bin/sh"
    github.body = {
        "link": lambda: packed(link, *PROGRAMS[1:]),
        "less": lambda: packed(*PROGRAMS[:1], *PROGRAMS[2:]),
        "twice": lambda: packed("hmz-daemon", *PROGRAMS),
        "no archive": lambda: b"not an archive",
    }[fault]()
    released.becomes(VERSION)
    assert main(["update", "--programs"]) == 1
    assert released.url in capsys.readouterr().err
    assert released.left() == []


def test_the_programs_of_two_releases_are_kept(
    released: Released, github: GitHub
) -> None:
    """REQ-CLI-019."""
    for number in ("0.6.0-beta.1", "0.6.0-beta.2", "0.6.0"):
        github.body = packed(*PROGRAMS, number)
        released.becomes(number)
        assert main(["update", "--programs", "-q"]) == 0
        time.sleep(0.02)
    assert released.left() == ["0.6.0", "0.6.0-beta.2"]
    # Which was fetched last is what counts, and not which is the newer.
    github.body = packed(*PROGRAMS, "again")
    released.becomes("0.6.0-beta.1")
    assert main(["update", "--programs", "-q"]) == 0
    assert released.left() == ["0.6.0", "0.6.0-beta.1"]


def test_the_programs_are_there_by_their_names(
    released: Released, github: GitHub, tmp_path: Path
) -> None:
    """REQ-CLI-025, of a later release."""
    links = [tmp_path / "home/.local/bin" / one for one in PROGRAMS[:2]]
    for number in ("0.6.0", "0.6.1"):
        github.body = packed(*PROGRAMS, number)
        released.becomes(number)
        assert main(["update", "--programs", "-q"]) == 0
        assert [one.readlink() for one in links] == [
            released.programs / number / one.name for one in links
        ]


@pytest.mark.parametrize("name", PROGRAMS[:2])
@pytest.mark.parametrize("is_link", [False, True], ids=["file", "link"])
def test_a_program_of_the_users_own_stays_as_it_is(
    is_link: bool, name: str, released: Released, github: GitHub, tmp_path: Path
) -> None:
    """REQ-CLI-025, of what is there by that name and leads to none of the programs."""
    links = tmp_path / "home/.local/bin"
    links.mkdir(parents=True)
    mine = tmp_path / "mine" if is_link else links / name
    mine.write_text("my own")
    if is_link:
        (links / name).symlink_to(mine)
    (other,) = {*PROGRAMS[:2]} - {name}
    for number in ("0.6.0", "0.6.1"):
        github.body = packed(*PROGRAMS, number)
        released.becomes(number)
        assert main(["update", "--programs", "-q"]) == 0
        assert (links / name).is_symlink() is is_link
        assert not is_link or (links / name).readlink() == mine
        assert mine.read_text() == "my own"
        assert (links / other).readlink() == released.programs / number / other


def test_what_a_fetch_going_on_has_is_let_be(released: Released) -> None:
    """And what one that was killed left goes, as nothing else there does."""
    released.unpacked("0.4.0", days=3)
    released.unpacked("0.5.0", days=2)
    main(["update", "--programs", "-q"])
    (name,) = {
        one.name[:5]
        for one in _while_fetching(released)
        if one.name not in ("0.5.0", VERSION)
    }
    for one, days in ((f"{name}now", 0.0), (f"{name}ago", 3.0)):
        (released.programs / one).mkdir()
        then = time.time() - days * 86400
        os.utime(released.programs / one, (then, then))
    (released.programs / "mine").mkdir()
    assert main(["update", "--programs", "-q"]) == 0
    assert released.left() == sorted([f"{name}now", "0.5.0", VERSION, "mine"])


def _while_fetching(released: Released) -> list[Path]:
    """What is there half-way through a fetch, which is then stopped."""
    shutil.rmtree(released.at)
    released.github.halfway.clear()
    released.github.halts.clear()
    going = released.starts("update", "--programs")
    assert released.github.halfway.wait(30)
    _until(lambda: any(one.startswith(".") for one in released.left()))
    held = list(released.programs.iterdir())
    going.send_signal(signal.SIGINT)
    going.communicate(timeout=30)
    released.github.halts.set()
    return held


def _until(holds: Callable[[], object]) -> None:
    ending = time.monotonic() + 30
    while not holds():
        assert time.monotonic() < ending
        time.sleep(0.01)


@pytest.mark.parametrize(
    ("by", "status"),
    [
        ([signal.SIGINT], 130),
        ([signal.SIGHUP], -signal.SIGHUP),
        ([signal.SIGTERM], -signal.SIGTERM),
        # As an app that quits sends them, the second while the first is seen to.
        ([signal.SIGHUP, signal.SIGTERM], -signal.SIGHUP),
    ],
    ids=str,
)
def test_what_ends_a_fetch_leaves_nothing_behind(
    by: list[signal.Signals], status: int, released: Released, github: GitHub
) -> None:
    github.halts.clear()
    going = released.starts("update", "--programs", "-q")
    assert github.halfway.wait(30)
    _until(released.left)
    for one in by:
        going.send_signal(one)
    out, err = going.communicate(timeout=30)
    assert (going.returncode, out, err) == (status, "", "")
    assert released.left() == []


def test_a_hangup_that_is_ignored_does_not_end_a_fetch(
    released: Released, github: GitHub
) -> None:
    """As under `nohup`."""
    github.halts.clear()
    old = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        going = released.starts("update", "--programs", "-q")
    finally:
        signal.signal(signal.SIGHUP, old)
    assert github.halfway.wait(30)
    _until(released.left)
    going.send_signal(signal.SIGHUP)
    github.halts.set()
    going.communicate(timeout=30)
    assert going.returncode == 0
    assert released.left() == [VERSION]


def test_two_at_once_both_end_well(released: Released, github: GitHub) -> None:
    github.halts.clear()
    both = [released.starts("update", "--programs", "--json") for _ in range(2)]
    _until(lambda: len(released.left()) == 2)
    github.halts.set()
    for one in both:
        out, err = one.communicate(timeout=30)
        assert (one.returncode, err) == (0, "")
        assert json.loads(out)["path"] == str(released.at)
    assert released.left() == [VERSION]
    assert len([one for one in released.at.rglob("*") if one.is_file()]) == 6


@pytest.mark.parametrize("fails", [False, True])
def test_how_far_it_is_is_said_in_whole_lines_off_a_terminal(
    fails: bool, released: Released, github: GitHub
) -> None:
    """For what reads them one by one, as Humanize Desktop does; why it failed is the last."""
    large = tarfile.TarInfo("large")
    large.size = 8 << 20
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz", compresslevel=0) as tar:
        tar.addfile(large, io.BytesIO(bytes(large.size)))
        with tarfile.open(fileobj=io.BytesIO(github.body)) as programs_of_it:
            for one in programs_of_it:
                tar.addfile(one, programs_of_it.extractfile(one))
    github.body = held.getvalue()
    released.becomes(VERSION)
    if fails:
        github.body = github.body[:-1] + bytes([github.body[-1] ^ 1])
    going = released.starts("update", "--programs")
    out, err = going.communicate(timeout=60)
    assert going.returncode == (1 if fails else 0)
    assert err.endswith("\n")
    assert "\r" not in err
    assert "\x1b" not in err
    said = err.splitlines()
    if fails:
        assert out == ""
        why = said.pop()
        assert why.startswith("hmz update: ")
        assert released.url in why
        assert "SHA-256" in why
    start = f"fetching hmz-daemon {VERSION}"
    assert said[0] == start
    assert len(said) == 11
    assert said[-1] == f"{start} · 8 of 8 MB"
    assert all(one.startswith(start) for one in said)


@pytest.mark.parametrize("given", [[], ["-q"], ["--json"], ["--no-color"]])
def test_how_far_it_is_is_shown_on_a_terminal(
    given: list[str], released: Released, capsys: pytest.CaptureFixture[str]
) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    shown = Terminal()
    with mock.patch.object(sys, "stderr", shown):
        assert main(["update", "--programs", *given]) == 0
    said = shown.getvalue()
    if given in (["-q"], ["--json"]):
        assert said == ""
    else:
        assert f"hmz-daemon {VERSION}" in said
    assert ("\x1b" in said) is (given == [])
    assert "fetching" not in capsys.readouterr().out
    assert released.left() == [VERSION]


# --- the commands that start this machine's daemon

#: Each line that starts it, and what it ends with where there is none to start.
STARTS = [
    (["workspace", "list"], 3),
    (["workspace", "list", "--json"], 3),
    (["remote", "ping", "local"], 3),
    (["run", "-f", "demo", "-p", "budget.cost=1", "do it"], 3),
    (["run", "-f", "demo", "-a", "a=claude/M:low", "-p", "budget.cost=1", "it"], 3),
    (["run", "list"], 3),
    (["tui"], 3),
    (["web", "--no-open", "--port", "0"], 3),
    (["update"], 3),
    (["ctl", "run"], 4),
    (["serve"], 4),
    (["service", "install"], 4),
    (["service", "install", "--json"], 4),
]


def _ends(*argv: str) -> int:
    try:
        return main(list(argv))
    except SystemExit as ended:
        return ended.code if isinstance(ended.code, int) else 1


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What `hmz update` needs to know who installed hmz."""
    import hmz.cli.update

    made = mock.Mock(requires=[])
    made.read_text.return_value = None
    monkeypatch.setattr(hmz.cli.update, "distribution", mock.Mock(return_value=made))
    monkeypatch.setattr(hmz.cli.update, "_running", mock.Mock(return_value="0.6.0b1"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    (tmp_path / "uv-receipt.toml").touch()
    uv = tmp_path / "path" / "uv"
    uv.parent.mkdir()
    uv.write_text("#!/bin/sh\n")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", str(uv.parent), prepend=os.pathsep)


@pytest.mark.usefixtures("installed")
@pytest.mark.parametrize(("argv", "status"), STARTS, ids=str)
def test_a_command_that_needs_the_daemon_says_why_there_is_none(
    argv: list[str],
    status: int,
    released: Released,
    github: GitHub,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-017: it tries to fetch one, and ends as the page of the command says."""
    github.status = 404
    assert _ends(*argv) == status
    assert github.asked == [released.url]
    said = capfd.readouterr()
    told = json.loads(said.out)["error"]["message"] if "--json" in argv else said.err
    for one in (released.url, "404", "`hmz update --programs`", str(released.at)):
        assert one in told
    assert "--json" in argv or said.out == ""


@pytest.mark.parametrize(
    "argv", [one for one, status in STARTS if status == 3 and one != ["update"]]
)
def test_a_command_fetches_the_daemon_before_it_starts_one(
    argv: list[str], released: Released, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CLI-017. What starts it is stood in for, and looks at what is there by then."""
    there: list[bool] = []

    def starts(*_: Any, **__: Any) -> None:
        there.append((released.at / "hmz-daemon").is_file())
        if not there[-1]:
            raise FileNotFoundError("hmz-daemon is not installed")
        raise ConnectionRefusedError("no further than this")

    monkeypatch.setattr("hmz.sdk.client.Client.local", starts)
    monkeypatch.setattr("hmz.cli._internal.reach.local.start", starts)
    monkeypatch.setattr("time.sleep", mock.Mock())
    assert _ends(*argv) == 3
    assert there[-1]
    assert released.left() == [VERSION]


def test_connector_stdio_fetches_the_daemon_it_bridges_to(
    released: Released,
    github: GitHub,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from hmz.sdk._internal.reach import connector as connector_bin

    monkeypatch.setattr(connector_bin, "found", lambda: tmp_path / "hmz-connector")
    github.status = 404
    assert main(["connector", "stdio"]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert released.url in said.err
    github.status = 200
    starts = mock.Mock(side_effect=OSError("no further than this"))
    monkeypatch.setattr("hmz.cli._internal.reach.local.start", starts)
    assert main(["connector", "stdio"]) == 1
    assert released.left() == [VERSION]


def test_ctl_run_runs_what_it_fetched(
    released: Released, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = mock.Mock()
    monkeypatch.setattr(os, "execve", ran)
    assert main(["ctl", "run"]) == 0
    assert ran.call_args.args[:2] == (
        str(released.at / "hmz-daemon"),
        [str(released.at / "hmz-daemon"), "run"],
    )


def test_service_install_has_the_daemon_there_first(
    released: Released, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.cli import service

    there: list[list[str]] = []

    def manage(**_: object) -> int:
        there.append(released.left())
        return 0

    monkeypatch.setattr(service, "_manage", manage)
    assert main(["service", "install"]) == 0
    assert there == [[VERSION]]


@pytest.mark.parametrize(
    "argv",
    [
        ["ctl", "status"],
        ["ctl", "stop"],
        ["ctl", "runners"],
        ["service", "uninstall"],
        ["service", "status"],
        ["doctor"],
        ["version"],
        ["run", "--help"],
        ["run", "-f", "demo", "--nonsense", "do it"],
        ["workspace", "list", "--help"],
        ["ctl", "run", "--help"],
        ["update", "--programs", "--help"],
    ],
    ids=" ".join,
)
def test_a_command_that_starts_none_fetches_nothing(
    argv: list[str], released: Released, github: GitHub
) -> None:
    _ends(*argv)
    assert github.asked == []
    assert released.left() == []


def test_nothing_is_fetched_where_a_daemon_runs(
    released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One whose program has gone since is reached as ever."""
    from hmz.cli._internal import where

    client = mock.MagicMock()
    client.call.return_value = {}
    monkeypatch.setattr("hmz.sdk.client.Client.local", mock.Mock(return_value=client))
    with (
        socket.socket(socket.AF_UNIX) as listens,
        where.reached(where.at()) as reaching,
    ):
        listens.bind(reaching)
        listens.listen()
        main(["remote", "ping", "local"])
        assert github.asked == []
    main(["remote", "ping", "local"])
    assert github.asked[:1] == [released.url]


def test_nothing_is_fetched_where_a_daemon_takes_nobody_yet(
    released: Released, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One with more clients waiting than it has room for is there all the same."""
    from hmz.sdk import frontend

    def busy(*_: object) -> None:
        raise BlockingIOError

    monkeypatch.setattr("hmz.sdk._internal.where.connects", busy)
    frontend.directories().machine.mkdir(mode=0o700, parents=True, exist_ok=True)
    assert not programs.brings()
    assert (github.asked, released.left()) == ([], [])


@pytest.mark.usefixtures("released")
@pytest.mark.parametrize("kind", ["stdio", "tcp", "p2p"])
@pytest.mark.parametrize("asked", ["-h", "--help"])
def test_the_help_of_a_connector_is_not_waited_for(
    asked: str, kind: str, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-connector(1). A client asks a machine so whether its `hmz` has the command."""
    assert main(["connector", kind, asked]) == 0
    said = capsys.readouterr()
    assert said.out.startswith(f"usage: hmz connector {kind}")
    assert ("--route" in said.out) == (kind == "stdio")
    assert (said.err, github.asked) == ("", [])


@pytest.mark.parametrize(
    ("routes", "fetches"),
    [(["p2p"], True), (["ssh://far", "p2p"], True), (["ssh://far"], False)],
)
def test_a_daemon_met_by_p2p_has_the_connector_fetched(
    routes: list[str],
    fetches: bool,
    released: Released,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REQ-CLI-017."""
    from hmz.cli._internal.reach.daemons import Daemons

    Daemons().write("far", {"routes": routes})
    client = mock.MagicMock()
    client.call.return_value = {}
    named = mock.Mock(return_value=client)
    monkeypatch.setattr("hmz.sdk.client.Client.named", named)
    github.status = 404
    # Another route may lead there still.
    assert main(["remote", "ping", "far"]) == (3 if routes == ["p2p"] else 0)
    said = capsys.readouterr().err
    assert (released.url in said) == (routes == ["p2p"])
    github.status = 200
    main(["remote", "ping", "far"])
    assert released.left() == ([VERSION] if fetches else [])


# --- `hmz update`, and `hmz doctor`


@pytest.mark.usefixtures("installed")
def test_the_newest_release_has_its_programs_fetched(
    released: Released,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = mock.MagicMock(newer="")
    client.__enter__.return_value = client
    monkeypatch.setattr("hmz.sdk.client.Client.local", mock.Mock(return_value=client))
    # The daemon that runs is asked for the newest release, and none is fetched to ask.
    monkeypatch.setattr(programs, "brings", mock.Mock())
    github.status = 404
    assert main(["update", "--json"]) == 1
    assert released.url in _said(capsys)["error"]["message"]
    github.status = 200
    assert main(["update", "--json"]) == 0
    assert _said(capsys) == {
        "previous": "0.6.0b1",
        "current": "0.6.0b1",
        "updated": False,
        "installer": "uv tool",
    }
    assert released.left() == [VERSION]


def test_doctor_says_whether_the_daemon_of_this_release_is_there(
    released: Released, github: GitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    """hmz-doctor(1). One not fetched yet is no fault: what starts it first fetches it."""

    def says() -> tuple[int, dict[str, Any]]:
        status = main(["doctor", "--json"])
        checks = {one["name"]: one for one in _said(capsys)["checks"]}
        return status, checks

    status, checks = says()
    assert status == 0
    assert checks["daemon"]["status"] == "warn"
    assert "hmz update --programs" in checks["daemon"]["hint"]
    assert checks["controller"]["status"] == "warn"
    assert (github.asked, released.left()) == ([], [])
    released.unpacked(VERSION)
    checks = says()[1]
    assert checks["daemon"]["status"] == "ok"
    assert str(released.at / "hmz-daemon") in checks["daemon"]["summary"]


@pytest.mark.usefixtures("nowhere")
def test_doctor_of_a_checkout_says_how_to_build_the_daemon(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["doctor", "--json"]) == 1
    checks = {one["name"]: one for one in _said(capsys)["checks"]}
    assert checks["daemon"]["status"] == "warn"
    assert "cargo build" in checks["daemon"]["hint"]
    assert checks["controller"]["status"] == "fail"
