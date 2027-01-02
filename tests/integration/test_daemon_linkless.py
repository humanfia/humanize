"""MiniMax Code under the daemon and its controller: a CLI that writes through no link.

It refuses a data directory with a link on the way to its sessions, or to what it noted of moving
them. The stand-in does so too: a turn ends well only where nothing it is given is a link, on a
machine that can answer a path with another and on one that cannot.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from tests.support.chatting import had
from tests.support.daemon.agents_helpers import MCODE
from tests.support.doubles_agents import Standins
from tests.support.doubles_core import install
from tests.support.homes import setting
from tests.support.unfenced import cannot_trace

if TYPE_CHECKING:
    from pathlib import Path

#: Every chat here is held by a daemon of the test's own.
pytestmark = [
    pytest.mark.usefixtures("daemon"),
    pytest.mark.skipif(sys.platform == "darwin", reason="the filter is Linux's"),
]

AGENT = "mcode/custom_provider:gateway/minimax-stand-in"

#: What is refused before a turn is taken: a link on the way to the note, which is then written in
#: place, as by 0.9.4.
STRICT = r"""
_data = pathlib.Path(os.environ["MINIMAX_DATA_DIR"])
_note = _data / "v2" / "migration" / "layout-receipt.json"
for _at in (_data / "v2", _note.parent, _note):
    if _at.is_symlink():
        sys.exit(f"a link is on the way: {_at}")
with open("noted", "a") as _noted:
    print(_note.read_text() if _note.exists() else "none", file=_noted)
flags.setdefault("--session", f"mvs_{os.getpid()}")
_note.parent.mkdir(parents=True, exist_ok=True)
_note.write_text("after")
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = install(tmp_path, monkeypatch)
    # Where its fence lets it write, as no other directory of the test's is.
    Standins(tmp_path / "bin", path / "calls.jsonl").install("mcode", STRICT + MCODE)
    return path


def _logs(data: Path) -> list[str]:
    """What each session in a data directory says."""
    logs = data.glob("v2/sessions/*/*/*/*/messages.jsonl")
    return [one.read_text() for one in logs]


@pytest.mark.parametrize("had_before", [True, False], ids=["used", "new"])
@pytest.mark.parametrize("in_epic", [True, False], ids=["kept", "not-kept"])
@pytest.mark.parametrize("answers", [True, False], ids=["answered", "copied"])
def test_a_cli_that_writes_through_no_link_is_carried_on(
    tmp_path: Path, project: Path, *, answers: bool, in_epic: bool, had_before: bool
) -> None:
    """Turn after turn, and another beside it, and nothing of its user's is lost or left out."""
    if not answers:
        cannot_trace()
    setting("sessions_in_epic", value=in_epic)
    users = tmp_path / "home" / ".minimax"
    if had_before:
        at = users / "v2/sessions/2026/12/10/00-00-01-000-session_b3Q"
        at.mkdir(parents=True)
        (at / "messages.jsonl").write_text("theirs\n")
        (users / "v2/migration").mkdir()
        (users / "v2/migration/layout-receipt.json").write_text("before")

    first = had(project, "one", "two", "three", agent=AGENT)
    assert first.why == ""
    assert first.shown == ["one", "two", "three"]
    other = had(project, "four", agent=AGENT)
    assert (other.shown, other.why) == (["four"], "")

    # Once moved, it is not moved again.
    was = "before" if had_before else "none"
    assert (project / "noted").read_text().split() == [was, *["after"] * 3]
    # Where no path is answered its run keeps none, whatever the settings say.
    own = ["theirs\n"] if had_before else []
    said = "one\ntwo\nthree\n"
    if in_epic and answers:
        assert _logs(first.at / "sessions" / "mcode") == [said]
        assert _logs(other.at / "sessions" / "mcode") == ["four\n"]
        assert _logs(users) == own
    else:
        assert sorted(_logs(users)) == sorted([said, "four\n", *own])
    assert not [one for one in users.rglob("*") if one.is_symlink()]
