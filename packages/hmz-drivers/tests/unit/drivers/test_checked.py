"""Whether anything could hold an agent to a permission, asked before any session of it opens.

What this machine can fence is stood in for, so that each says the same wherever it runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import fence
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers.harnessdriving import params
from hmz.drivers.harnessdriving.checking import checked

from ...support.harness_owner import BUILTIN
from ...support.harness_talk import agent, allowed, homed
from .harness_here import ours, scripted, serving

if TYPE_CHECKING:
    from pathlib import Path

CLOSED = {"preset": "workspace-write", "network": False}
OPEN = {"preset": "workspace-write", "network": True}


@pytest.fixture(autouse=True)
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A machine that fences nothing, and supervises nothing either."""

    def none(**_: object) -> bool:
        return False

    monkeypatch.setattr(fence, "enforceable", none)
    monkeypatch.setattr(fence, "landlocked", none)
    return homed(tmp_path, monkeypatch)


def asks(
    harness: str,
    grant: dict[str, Any],
    *,
    dirs: tuple[str, ...] = ("/w/desk",),
    root: Path | None = None,
    said: dict[str, Any] | None = None,
    **over: bool,
) -> dict[str, Any]:
    known = {"harness": harness, "model": "m", "effort": "", **(said or {})}
    asked = {
        "agent": agent(**known),
        "permission": grant,
        "dirs": list(dirs),
        "elsewhere": False,
        "fenceless": False,
        "probe": True,
        **over,
    }
    with serving(root or BUILTIN / harness, harness) as host:
        return checked(
            host.served, params.AgentCheck.model_validate(asked), Cancelled()
        )


@pytest.fixture
def plain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A harness of Humanize's own, as far as is asked, that starts its CLI itself."""
    return ours(tmp_path / "ours", monkeypatch)


def starts(root: Path, grant: dict[str, Any], **over: Any) -> dict[str, Any]:
    """What is said of an agent of that one."""
    said = {"model": "counted-one"}
    return asks("scripted", grant, root=root, said=said, **over)


def test_a_grant_held_nowhere_here_is_said_to_be_so_only_where_it_matters(
    plain: Path,
) -> None:
    said = starts(plain, CLOSED)
    assert "cannot be held to its permission on this machine" in said["unheld"]
    assert said["prediction"] == {"holder": "start", "why": ""}
    # Nothing asks it to be held, or it was not to be found out.
    assert starts(plain, allowed())["unheld"] == ""
    assert starts(plain, CLOSED, probe=False)["unheld"] == ""
    # In one of the directories it may work in, its fence holds nothing.
    assert starts(plain, OPEN, dirs=("/w/desk", "/"))["unheld"] == ""


def test_a_grant_that_may_be_held_on_another_machine_waits_to_be_placed(
    plain: Path,
) -> None:
    said = starts(plain, CLOSED, elsewhere=True)
    assert said == {
        **said,
        "unheld": "",
        "prediction": {"holder": "placement", "why": ""},
    }

    nowhere = starts(plain, CLOSED, elsewhere=True, fenceless=True)
    here, elsewhere = nowhere["unheld"].split("; ", 1)[0], nowhere["unheld"]
    assert "on this machine" in here
    assert "every runtime it may be put on says its machines cannot fence" in elsewhere
    assert nowhere["prediction"]["holder"] == "start"


def test_a_harness_that_stays_here_is_asked_whether_it_could_be_supervised(
    plain: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that keeps its own memory out only here never runs natively on the work's machine."""
    from hmz.coganchor.agents import AgentBase

    monkeypatch.setattr(AgentBase, "forgets_afar", False)
    said = starts(plain, CLOSED, elsewhere=True)["unheld"]
    assert "cannot be held to its permission on this machine" in said
    assert "it is supervised on this machine" in said
    # With its memory left as it is, it may run natively there.
    known = {"model": "counted-one", "memory": True}
    left = asks("scripted", CLOSED, root=plain, elsewhere=True, said=known)
    assert left["unheld"] == ""


def test_a_grant_a_cli_refuses_anywhere_says_why(
    plain: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever machine fences it."""
    # Of one whose owner starts it, that owner says what holds it.
    said = asks("mcode", CLOSED, elsewhere=True, probe=False)
    assert said["unheld"]
    assert said["prediction"] is None

    from hmz.coganchor.agents import AgentBase

    def refuses(*_: object) -> str:
        return "It never does."

    monkeypatch.setattr(AgentBase, "refuses", refuses)
    said = starts(plain, CLOSED, elsewhere=True, probe=False)
    assert said["unheld"].endswith("It never does.")
    assert said["prediction"] == {"holder": "refused", "why": said["unheld"]}


def test_a_harness_that_starts_no_program_holds_a_grant_by_itself(plain: Path) -> None:
    said = asks("litellm", CLOSED)
    assert (said["unheld"], said["prediction"]["holder"]) == ("", "native")
    assert starts(plain, CLOSED)["prediction"]["holder"] == "start"


def test_a_grant_whose_fence_may_hold_nothing_somewhere_is_said_nothing_of(
    plain: Path,
) -> None:
    """It is found out where a session works."""
    rules = [{"path": "/", "access": "write"}, {"path": ".", "access": "read"}]
    assert starts(plain, {**OPEN, "granular": rules})["unheld"] == ""
    held = starts(plain, {**OPEN, "granular": rules[1:]})["unheld"]
    assert "cannot be held to its permission on this machine" in held


def test_a_harness_somebody_added_is_not_answered_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It may hold one grant and not another, which nothing here says before it opens."""
    package = scripted(tmp_path / "added", monkeypatch)
    said = asks("scripted", CLOSED, root=package, said={"model": "counted-one"})
    assert said["unheld"] == ""
    assert said["counting"] == "exact"


def test_an_agent_no_fence_can_be_drawn_for_is_predicted_nothing_of(
    plain: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Which is said as its session opens."""

    def refuses(**_: object) -> object:
        raise ValueError("no such scope")

    monkeypatch.setattr(fence.Fence, "of", refuses)
    said = starts(plain, CLOSED)
    assert (said["unheld"], said["prediction"]) == ("", None)
    assert said["counting"]


def test_a_narrower_grant_that_would_hold_says_nothing_of_a_wider_one(
    plain: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Where the network can be cut here and paths cannot be held, say."""

    def nets(*, net: bool) -> bool:
        return net

    monkeypatch.setattr(fence, "enforceable", nets)
    assert starts(plain, OPEN)["unheld"] == ""
