"""The host of a harness driver whose own code exits, over the wire."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING, Any

import pytest

from tests.support.harness_owner import SCRIPTED, Owner
from tests.support.harness_talk import agent, allowed, homed, opening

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
