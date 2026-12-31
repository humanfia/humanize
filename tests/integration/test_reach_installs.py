"""The programs of a release, put on the host of an `ssh` route by each client that does so.

The host is the one of `doubles_ssh`, whose `curl` has the release. Humanize Desktop, which is
built on no Linux, is held to the one script here, and to what it does with it by its own tests.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import ClassVar

import pytest

from hmz.sdk import Client
from hmz.sdk._internal.reach import Route, script
from hmz.sdk._internal.reach import connector as connector_bin
from hmz.sdk._internal.reach.daemons import Dialing
from hmz.sdk.programs import Programs, ProvisionError, Untrusted
from tests.support.doubles_ssh import Host, faked, written
from tests.support.releases import PROGRAMS

pytestmark = pytest.mark.timeout(120)

ROOT = Path(__file__).resolve().parents[2]

BOX = "ssh://me@box.example"

VERSION = "1.2.3"


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    """A host with nothing of Humanize, reached by the SDK of a release."""
    found = faked(tmp_path, monkeypatch)
    found.installs(None)
    found.releases(monkeypatch, VERSION)
    written({"name": "box", "routes": [BOX]})
    return found


def _reached(route: str = BOX) -> list[tuple[str, str]]:
    """Every state a route is said to be in as one that is asked says yes."""
    said: list[tuple[str, str]] = []
    dialing = None

    def told(state: str, detail: str) -> None:
        said.append((state, detail))
        if state == "asking" and dialing is not None:
            dialing.answer(True)

    dialing = Dialing(Route.parse(route), "", told)
    try:
        dialing.opens()
    except Exception as why:  # noqa: BLE001 -- what a client says of any of them
        said.append(("failed", str(why)))
    finally:
        dialing.close()
    return said


def _whole(host: Host) -> None:
    at = host.programs / VERSION
    held = {str(one.relative_to(at)) for one in at.rglob("*") if one.is_file()}
    assert held == set(PROGRAMS)
    assert all((at / one).stat().st_mode & 0o777 == 0o755 for one in held)


def test_every_step_is_told(host: Host) -> None:
    """REQ-SDK-014: asked first, and told as it goes."""
    said = _reached()

    _whole(host)
    assert said[0] == ("connecting", "")
    assert [one for one in said if one[0] != "connecting"] == [
        ("asking", "hmz is not installed on box.example."),
        ("installing", "hmz 1.2.3"),
        ("installing", "Fetching hmz 1.2.3"),
        ("installing", "Unpacking hmz 1.2.3"),
    ]
    # And nothing is put there a second time.
    assert not {"asking", "installing"} & {state for state, _ in _reached()}
    assert len(host.fetched()) == 1


def test_a_machine_is_provisioned_by_its_route(host: Host) -> None:
    """REQ-SDK-015: the caller of `Programs` said so."""
    programs = Programs(BOX)

    assert programs.probe().versions == ()
    done = programs.provision()
    assert (done.version, done.how) == (VERSION, "fetched")
    assert done.at == str(host.programs / VERSION)
    _whole(host)
    assert programs.probe().versions == (VERSION,)
    assert programs.provision().how == "there"
    # Where `XDG_RUNTIME_DIR` there names nothing, a daemon that runs might not be seen.
    (host.home / ".profile").write_text("export XDG_RUNTIME_DIR=/nowhere\n")
    with pytest.raises(ProvisionError, match="XDG_RUNTIME_DIR"):
        programs.remove(keep=1)
    assert host.held() == [VERSION]


def test_one_byte_changed_is_refused(host: Host) -> None:
    """REQ-SDK-018: what was there stays, and nothing else is left behind."""
    archive = host.home.parent / "archive"
    held = bytearray(archive.read_bytes())
    held[len(held) // 2] ^= 1
    archive.write_bytes(held)

    with pytest.raises(Untrusted, match=re.escape("is not the archive")):
        Programs(BOX).provision()
    assert host.held() == []
    assert "is not the archive" in _reached()[-1][1]
    assert host.held() == []


def test_nobody_said_to_install(host: Host) -> None:
    """REQ-SDK-014: `Client.named` puts nothing on a machine that has nothing."""
    with pytest.raises(OSError, match=re.escape("hmz is not installed on box.")):
        Client.named("box")
    assert not host.programs.exists()
    assert host.fetched() == []


@pytest.mark.parametrize(
    ("version", "said"), [(VERSION, VERSION), ("1.2.3-beta.4", "1.2.3b4")]
)
def test_an_hmz_of_this_release_alone_carries_no_route(
    host: Host, monkeypatch: pytest.MonkeyPatch, version: str, said: str
) -> None:
    """REQ-SDK-013, REQ-SDK-022: with nothing put there, a beta neither, and named by its tag."""
    host.releases(monkeypatch, version)
    host.has_hmz(said)
    why = f"hmz {version} on box has no hmz-connector, which a connection needs."
    with pytest.raises(OSError, match=re.escape(why)):
        Client.named("box", update=False)
    assert (host.fetched(), host.held()) == ([], [])
    assert host.asked_of_hmz() == {"--version"}


@pytest.mark.parametrize(
    ("version", "said"), [(VERSION, VERSION), ("1.2.3-beta.4", "1.2.3b4")]
)
def test_an_hmz_of_this_release_alone_is_joined_by_its_programs(
    host: Host, monkeypatch: pytest.MonkeyPatch, version: str, said: str
) -> None:
    """REQ-SDK-015 (Its own release's hmz alone), REQ-SDK-022: put there, and nobody is asked."""
    host.releases(monkeypatch, version)
    host.has_hmz(said)
    with contextlib.suppress(OSError):
        Client.named("box").close()
    assert host.held() == [version]
    assert host.ran()[-1][0] == "connect"
    assert host.asked_of_hmz() == {"--version"}


def test_a_download_here_ends_with_who_waits_for_it(
    host: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-SDK-019: an archive this machine fetches for one that cannot."""
    host.cannot_fetch(monkeypatch)
    read: list[int] = []
    going = threading.Event()

    class Slow(io.BytesIO):
        headers: ClassVar[dict[str, str]] = {"Content-Length": str(1 << 28)}

        def read1(self, size: int | None = -1, /) -> bytes:
            time.sleep(0.02)
            read.append(1)
            if len(read) == 5:
                going.set()
            return b"x" * 1024

    def opened(_: str) -> Slow:
        return Slow()

    monkeypatch.setattr("hmz.sdk.programs._opened", opened)
    failed: list[str] = []
    dialing: Dialing | None = None

    def told(state: str, detail: str) -> None:
        if state == "asking" and dialing is not None:
            dialing.answer(True)

    dialing = Dialing(Route.parse(BOX), "", told)

    def opens() -> None:
        try:
            dialing.opens()
        except Exception as why:  # noqa: BLE001 -- said where it is looked at
            failed.append(str(why))

    opening = threading.Thread(target=opens)
    opening.start()
    assert going.wait(60)
    here = Path(os.environ["XDG_DATA_HOME"]) / "hmz" / "programs"
    assert [one.name[:5] for one in here.iterdir()] == [".new-"]
    dialing.close()
    opening.join(5)
    assert not opening.is_alive()
    assert failed == ["Closed."]
    assert list(here.iterdir()) == []


@pytest.mark.parametrize("route", ["wsl", "wsl:Ubuntu"])
def test_a_distribution_is_asked_about_by_its_name(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """REQ-SDK-014."""
    wsl = tmp_path / "bin" / "wsl.exe"
    wsl.write_text(
        '#!/bin/sh\nwhile [ "$1" != --exec ]; do shift; done; shift\n'
        f'exec env -i HOME={host.home} PATH=/usr/bin:/bin SHELL=/bin/sh "$@"\n'
    )
    wsl.chmod(0o755)
    monkeypatch.setattr("hmz.sdk._internal.reach.daemons.sys.platform", "win32")
    said: list[tuple[str, str]] = []
    dialing: Dialing | None = None

    def told(state: str, detail: str) -> None:
        said.append((state, detail))
        if state == "asking" and dialing is not None:
            dialing.answer(False)

    dialing = Dialing(Route.parse(route), "", told)
    missing = f"hmz is not installed on {route}."
    with pytest.raises(Exception, match=re.escape(missing)):
        dialing.opens()
    assert ("asking", missing) in said


@pytest.mark.parametrize("user", ["-oProxyCommand=touch owned", "me\nowned"])
def test_no_address_becomes_an_option_of_ssh(host: Host, user: str) -> None:
    from urllib.parse import quote

    route = f"ssh://{quote(user, safe='')}@box.example"
    with pytest.raises(ValueError, match="cannot be reached"):
        Programs(route)
    assert _reached(route)[-1][1].endswith("cannot be reached from here.")
    assert host.told() == []


def test_one_script_is_in_every_client() -> None:
    """The SDK's own file is what `hmz-connector` and Humanize Desktop are built with."""
    at = ROOT / "packages/hmz-sdk-python/src/hmz/sdk/programs.sh"
    assert at == script.SCRIPT
    module = ROOT / "packages/hmz-connector/src/script.rs"
    (named,) = re.findall(r'include_str!\("([^"]+)"\)', module.read_text("utf-8"))
    assert (module.parent / named).resolve() == at
    desktop = ROOT / "packages/hmz-desktop/src-tauri/src/programs.rs"
    (named,) = re.findall(
        r'#\[path = "([^"]+)"\]\npub mod script;', desktop.read_text("utf-8")
    )
    assert (desktop.parent / named).resolve() == module


def test_every_client_sends_the_same_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-CON-011: what a mode takes of the script is chosen alike in Python and in Rust."""
    host = faked(tmp_path, monkeypatch)
    subprocess.run(
        [connector_bin.here(), "stdio", "--route", BOX],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    ((mode, version),) = host.ran()
    assert mode == "connect"
    assert host.runs() == [script.asks(mode, version)]


def test_no_client_installs_uv_or_a_package() -> None:
    """REQ-DESKTOP-003, REQ-SDK-017: neither uv nor a Python package is put anywhere."""
    listed = subprocess.run(
        [
            *("git", "grep", "-lE", "astral\\.sh|UV_NO_MODIFY_PATH|uv tool install"),
            *(
                "--",
                "packages/*/src",
                "packages/hmz-desktop/src-tauri",
                "packages/*/ui",
            ),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    # What `hmz update` does of itself, and says how to, is another matter.
    assert [one for one in listed.stdout.split() if "/hmz/src/" not in one] == []


def test_the_script_is_plain_sh() -> None:
    """Any POSIX shell reads it: each there is here says so."""
    shells = [one for one in ("dash", "bash", "busybox") if shutil.which(one)]
    for one in shells:
        argv = [one, "sh"] if one == "busybox" else [one]
        ran = subprocess.run(
            [*argv, "-n"],
            input=script.SCRIPT.read_text("utf-8"),
            text=True,
            capture_output=True,
            check=False,
        )
        assert (ran.returncode, ran.stderr) == (0, ""), one
