"""`hmz` installed on the host of an `ssh` route, by each client that installs it there.

Opening a route has a limit that fetching the programs of a release may outlast, so whoever
installs `hmz` on a host has it fetch them there as well. The host is the one of `doubles_ssh`;
Humanize Desktop, which is built on no Linux, has its script read out of its source and run
there as its `ssh` would run it.
"""

from __future__ import annotations

import importlib
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from tests.support.core.copies import copies
from tests.support.doubles_ssh import Host, faked

pytestmark = pytest.mark.timeout(120)

ROOT = Path(__file__).resolve().parents[2]
#: The clients that reach a daemon by a copy of their own: every other by the SDK's.
CLIENTS = copies("reach/daemons")

#: What installing says of a release that no route can be opened to, up to what each client
#: names the command it lacks.
TOO_OLD = "The latest release of hmz is too old to be reached: it has no "

#: What an `hmz` older than the option says of it.
UNKNOWN = "hmz update: error: unrecognized arguments: --programs"


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    """A host whose `hmz` is another version, and starts no daemon."""
    found = faked(tmp_path, monkeypatch, "1.0.0")
    found.cannot_connect("this one starts none")
    return found


def _reached(client: str, version: str) -> list[tuple[str, str]]:
    """Every state a route is said to be in as one client opens it."""
    reach = importlib.import_module(f"hmz.{client}._internal.reach")
    daemons = importlib.import_module(f"hmz.{client}._internal.reach.daemons")
    said: list[tuple[str, str]] = []
    dialing = None

    def told(state: str, detail: str) -> None:
        said.append((state, detail))
        if state == "asking" and dialing is not None:
            dialing.answer(True)

    route = reach.Route.parse("ssh://me@box.example")
    dialing = daemons.Dialing(route, "", told, version)
    try:
        dialing.opens()
    except Exception as why:  # noqa: BLE001 -- what a client says of any of them
        said.append(("failed", str(why)))
    finally:
        dialing.close()
    return said


def _text(source: str, before: str) -> str:
    """A text of a Rust source, by a pattern of what stands before it."""
    found = re.search(before + r'\s*"((?:[^"\\]|\\.)*)"', source, re.DOTALL)
    assert found is not None, before
    text = re.sub(r"\\\n\s*", "", found[1])
    return re.sub(r"\\(.)", r"\1", text)


def _desktop(wanted: str | None) -> str:
    """The script Humanize Desktop installs with, as its `format!` writes it."""
    at = ROOT / "packages/hmz-desktop/src-tauri/src/pipes/stdio.rs"
    source = at.read_text("utf-8")
    held = {
        "hmz": f"hmz=={wanted}" if wanted else "hmz",
        "checked": "" if wanted else _text(source, "const CHECKED: &str ="),
    }

    def filled(one: re.Match[str]) -> str:
        if one[1] in held:
            return held[one[1]]
        return _text(source, f"const {one[1]}: &str =")

    script = _text(source, r'format!\((?=\s*"export UV_)')
    return re.sub(r"\{(\w+)\}", filled, script)


def _runs(wanted: str | None) -> tuple[int, list[str]]:
    """How Humanize Desktop's install ends on the host, and each line it says."""
    path = 'export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"; '
    ran = subprocess.run(
        ["ssh", "box.example", f"sh -c {shlex.quote(path + _desktop(wanted))}"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
        check=False,
    )
    return ran.returncode, ran.stdout.splitlines()


@pytest.mark.parametrize("client", CLIENTS)
def test_the_programs_are_fetched_where_hmz_is_installed(
    host: Host, client: str
) -> None:
    said = _reached(client, "1.2.3")

    assert host.installed().split()[-1] == "hmz==1.2.3"
    assert host.updated() == "update --programs\n"
    # Told as the install is, and followed by the carrier.
    assert said[-3:] == [
        ("installing", "Installed 1 executable: hmz"),
        ("installing", "Fetching hmz-daemon"),
        ("connecting", ""),
    ]


@pytest.mark.parametrize("client", CLIENTS)
@pytest.mark.parametrize("why", ["No space left on device", UNKNOWN])
def test_programs_that_are_not_fetched_fail_no_install(
    host: Host, client: str, why: str
) -> None:
    host.cannot_fetch(why)

    said = _reached(client, "1.2.3")

    # What is said is told, and the route gone on with.
    assert said[-2:] == [("installing", why), ("connecting", "")]


@pytest.mark.parametrize("client", CLIENTS)
def test_a_release_too_old_is_removed_whatever_its_programs_did(
    host: Host, client: str
) -> None:
    host.installs(None)
    host.predates_daemons()
    host.cannot_fetch(UNKNOWN)

    said = _reached(client, "0.0.0")

    # Fetched before the check, which may remove it again and says why.
    assert ("installing", UNKNOWN) in said
    assert said[-1][1].startswith(TOO_OLD)
    assert host.updated() == "update --programs\n"
    assert host.installed().splitlines()[-1] == "tool uninstall hmz"


@pytest.mark.parametrize("client", CLIENTS)
def test_no_programs_are_fetched_where_hmz_is_not_installed(
    host: Host, client: str
) -> None:
    host.cannot_install("error: No solution found")

    assert _reached(client, "1.2.3")[-1] == ("failed", "error: No solution found")
    assert host.updated() == ""


@pytest.mark.parametrize("client", CLIENTS)
def test_nothing_is_fetched_where_nothing_is_installed(host: Host, client: str) -> None:
    host.installs("1.2.3")

    _reached(client, "1.2.3")

    assert host.installed() == host.updated() == ""


def test_humanize_desktop_has_the_programs_fetched_too(host: Host) -> None:
    status, said = _runs("1.2.3")

    assert status == 0, said
    assert said[-1] == "Fetching hmz-daemon"
    assert host.updated() == "update --programs\n"
    assert _runs(None)[0] == 0


@pytest.mark.parametrize("why", ["No space left on device", UNKNOWN])
def test_programs_that_are_not_fetched_fail_no_install_of_humanize_desktop(
    host: Host, why: str
) -> None:
    host.cannot_fetch(why)

    assert _runs("1.2.3")[1][-1] == why
    assert [_runs(wanted)[0] for wanted in ("1.2.3", None)] == [0, 0]


def test_humanize_desktop_removes_a_release_too_old_whatever_its_programs_did(
    host: Host,
) -> None:
    host.predates_daemons()
    host.cannot_fetch(UNKNOWN)

    status, said = _runs(None)

    assert status == 1
    assert UNKNOWN in said
    assert said[-1].startswith(TOO_OLD)
    assert host.updated() == "update --programs\n"
    assert host.installed().splitlines()[-1] == "tool uninstall hmz"


def test_humanize_desktop_fetches_none_where_hmz_is_not_installed(host: Host) -> None:
    host.cannot_install("error: No solution found")

    status, said = _runs("1.2.3")

    assert status != 0
    assert said[-1] == "error: No solution found"
    assert host.updated() == ""
