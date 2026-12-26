"""The host of a harness driver whose own code exits, or does not come back, over the wire."""

from __future__ import annotations

import shutil
import sys
import textwrap
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from tests.support.harness_owner import SCRIPTED, Owner
from tests.support.harness_talk import Talk, agent, allowed, homed, opening

if TYPE_CHECKING:
    from pathlib import Path

#: How soon a call given up on is answered, whatever its driver is at: well short of any wait
#: of the host's own.
SOON = 10

CHECKING: dict[str, Any] = {
    "agent": agent(),
    "permission": allowed(),
    "dirs": [],
    "elsewhere": False,
    "fenceless": False,
    "probe": False,
}


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return homed(tmp_path, monkeypatch, "scripted")


def changed(work: Path, was: str, now: str, needs: str = "") -> Path:
    """A package of the scripted harness with something else in place of a part of it."""
    package = work.parent / "package"
    shutil.copytree(SCRIPTED, package)
    source = package / "scripted.py"
    whole = source.read_text(encoding="utf-8")
    assert whole.count(was) == 1
    source.write_text(whole.replace(was, now), encoding="utf-8")
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    manifest.write_text(f"{needs}\n{said}", encoding="utf-8")
    return package


def waits_for(gate: Path, comes: Path) -> str:
    """Python that says it was reached, and waits until a file is there."""
    return (
        f"pathlib.Path({str(comes)!r}).touch()\n"
        f"while not pathlib.Path({str(gate)!r}).exists():\n"
        "    time.sleep(0.02)\n"
    )


# -------------------------------------------------------------------------------- exiting


def test_a_driver_that_exits_as_it_is_imported_is_refused(work: Path) -> None:
    """INV-HRNDRV-004."""
    package = changed(
        work,
        "\nPROFILE = Profile(",
        "\nraise SystemExit('no licence')\nPROFILE = Profile(",
    )
    with Owner(package) as owner:
        for ask in (
            owner.start("driver.info"),
            owner.start("agent.check", **CHECKING),
            owner.start("session.open", **opening(work)),
        ):
            why = ask.refused(SOON)
            assert why.kind == "HarnessUnrecoverable"
            assert why.message.startswith(
                "the harness driver scripted cannot be loaded: "
            )
            assert "SystemExit: no licence" in why.message


def test_a_driver_that_exits_as_it_is_asked_answers_its_call(work: Path) -> None:
    """INV-HRNDRV-004."""
    package = changed(
        work,
        "        return Conversation(self, cwd)\n",
        "        raise SystemExit(3)\n",
    )
    with Owner(package) as owner:
        assert owner.call("agent.check", **CHECKING)["counting"] == "exact"
        why = owner.start("session.open", **opening(work)).refused(SOON)
        assert why.kind == "HarnessUnrecoverable"
        assert "SystemExit: 3" in why.message
        # Nothing is left of the session, whose id may be used.
        assert owner.refused("session.natives", session_id="s1").kind == "NotFound"


# ------------------------------------------------------------------------ not coming back


def test_what_a_blocked_driver_is_asked_can_be_given_up(work: Path) -> None:
    """REQ-HRNDRV-014, INV-HRNDRV-004."""
    gate, comes = work.parent / "gate", work.parent / "comes"
    package = changed(
        work,
        "\nPROFILE = Profile(",
        "\n" + waits_for(gate, comes) + "PROFILE = Profile(",
    )
    at = str(work)
    calls: list[tuple[str, dict[str, Any]]] = [
        ("driver.info", {}),
        ("agent.check", CHECKING),
        ("install.check", {"workspace": at}),
        ("skills.list", {"workspace": at}),
        ("models.list", {"account": None}),
        ("mirror.programs", {"program": "x", "shebang": []}),
        ("tally.parse", {"rows": []}),
        ("sessions.adopt.list", {"home": at, "workspace": at}),
        ("session.open", opening(work)),
    ]
    with Owner(package) as owner:
        asked = [owner.start(method, **params) for method, params in calls]
        owner.waits(comes.exists)
        for one in asked:
            one.cancel()
        for one in asked:
            assert one.refused(SOON).kind == "Cancelled", one.method
        # A session closed as it is opened is let go of as soon.
        opens = owner.start("session.open", **opening(work, "s2"))
        assert owner.start("session.close", session_id="s2").result(SOON) == {}
        assert opens.refused(SOON).kind == "Cancelled"
        gate.touch()
        assert owner.call("driver.info")["profile"]["name"] == "scripted"
        assert Talk(owner, work, "s3").turn(prompt="hi")["text"] == "did: hi"


def test_a_session_whose_driver_does_not_let_go_of_it_is_closed_all_the_same(
    work: Path,
) -> None:
    """REQ-HRNDRV-014, INV-HRNDRV-004."""
    gate, comes = work.parent / "gate", work.parent / "comes"
    waits = textwrap.indent(waits_for(gate, comes), " " * 8)
    package = changed(
        work,
        "    def _shut(self) -> None:\n",
        f"    def _shut(self) -> None:\n{waits}",
    )
    with Owner(package) as owner:
        Talk(owner, work).turn(prompt="hi")
        closes = owner.start("session.close", session_id="s1")
        owner.waits(comes.exists)
        closes.cancel()
        assert closes.refused(SOON).kind == "Cancelled"
        assert owner.refused("session.natives", session_id="s1").kind == "NotFound"
        gate.touch()


def installer(work: Path, does: str) -> Path:
    """A stand-in `uv` that writes down each start of it, and does what a test has it do."""
    starts = work.parent / "starts"
    uv = work.parent / "bin" / "uv"
    uv.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, sys, time\n"
        f"with open({str(starts)!r}, 'a') as at:\n"
        "    at.write(f'{os.getpid()}\\n')\n"
        f"{does}\n",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    return starts


NEEDS = 'dependencies = ["toy-needs>=1.5"]'
INSTALLS = "pathlib.Path(sys.argv[sys.argv.index('--target') + 1]).mkdir(parents=True)"


def test_an_install_runs_for_as_long_as_anything_waits_for_it(work: Path) -> None:
    """REQ-HRNDRV-014."""
    package = changed(work, "PROFILE = Profile(", "PROFILE = Profile(", NEEDS)
    starts, joined = installer(work, "time.sleep(600)"), work.parent / "joined"
    # Each call says that it waits, which it does as one of those the install runs for.
    before = (
        "from hmz.drivers.harnessdriving import served\n"
        "waited = served.waited\n"
        "def waits(*asked):\n"
        f"    with open({str(joined)!r}, 'a') as at:\n"
        "        at.write('.')\n"
        "    return waited(*asked)\n"
        "served.waited = waits\n"
    )
    with Owner(package, before=before) as owner:
        prepares = owner.start("driver.prepare")
        opens = owner.start("session.open", **opening(work))
        owner.waits(lambda: joined.exists() and joined.read_text() == "..")
        owner.waits(starts.exists)
        owner.waits(starts.read_text)
        (pid,) = map(int, starts.read_text().split())
        prepares.cancel()
        assert prepares.refused(SOON).kind == "Cancelled"
        assert psutil.pid_exists(pid)
        opens.cancel()
        assert opens.refused(SOON).kind == "Cancelled"
        assert not psutil.pid_exists(pid)
        # The next is another install, whose end is waited for by all who ask meanwhile.
        installer(work, INSTALLS)
        assert owner.call("driver.prepare") == {}
        assert owner.call("driver.info")["profile"]["name"] == "scripted"
        assert len(starts.read_text().split()) == 2


def test_a_driver_that_is_loaded_is_asked_with_nothing_installed_again(
    work: Path,
) -> None:
    """REQ-HRNDRV-008."""
    package = changed(work, "PROFILE = Profile(", "PROFILE = Profile(", NEEDS)
    starts = installer(work, INSTALLS)
    with Owner(package) as owner:
        assert owner.call("driver.info")["profile"]["name"] == "scripted"
        (site,) = (work.parent).rglob("site")
        shutil.rmtree(site)
        installer(work, "sys.exit('there is no toy-needs')")
        assert owner.call("driver.info")["profile"]["name"] == "scripted"
        assert owner.call("agent.check", **CHECKING)["counting"] == "exact"
        assert Talk(owner, work).turn(prompt="hi")["text"] == "did: hi"
        assert len(starts.read_text().split()) == 1
        # Asked for by name, it is installed again, or said not to be.
        assert "there is no toy-needs" in owner.refused("driver.prepare").message
        installer(work, INSTALLS)
        assert owner.call("driver.prepare") == {}
        assert site.is_dir()


def test_an_install_that_fails_says_why(work: Path) -> None:
    """REQ-HRNDRV-008."""
    package = changed(work, "PROFILE = Profile(", "PROFILE = Profile(", NEEDS)
    installer(work, "sys.exit('there is no toy-needs')")
    with Owner(package) as owner:
        failed = "uv could not install what scripted depends on: there is no toy-needs"
        unloaded = f"the harness driver scripted cannot be loaded: {failed}"
        for method, said in (("driver.prepare", failed), ("driver.info", unloaded)):
            why = owner.refused(method)
            assert why.kind == "HarnessUnrecoverable"
            assert why.message == said


@pytest.mark.parametrize("late", [False, True])
def test_models_asked_of_a_cli_can_be_given_up(work: Path, late: bool) -> None:
    """REQ-HRNDRV-014, REQ-HRNDRV-026."""
    asked = work.parent / "asked"
    cli = work.parent / "bin" / "scripted"
    cli.write_text(f"#!/bin/sh\necho $$ >> {asked}\nexec sleep 600\n")
    package = changed(work, "    del run\n", '    run(["models"])\n')
    # A call answered only once its CLI is gone is given up on all the same.
    before = (
        "from hmz.drivers.harnessdriving import serving\n"
        "if hasattr(serving, 'waited'):\n"
        "    serving.waited = lambda does, *_, **__: does()"
        if late
        else ""
    )
    with Owner(package, before=before) as owner:
        lists = owner.start("models.list", account=None)
        owner.waits(asked.exists)
        owner.waits(asked.read_text)
        pid = int(asked.read_text())
        lists.cancel()
        assert lists.refused(SOON).kind == "Cancelled"
        owner.waits(lambda: not psutil.pid_exists(pid))
