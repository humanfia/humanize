"""What a harness can say of whether an agent could be held, before any session of it opens.

What else could hold one is its owner's to say, which starts its CLI.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor import fence
from hmz.coganchor.agents import AgentBase
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers.harnessdriving import params
from hmz.drivers.harnessdriving.checking import checked
from tests.support.homes import setting

from ...support.harness_owner import BUILTIN, SCRIPTED
from ...support.harness_talk import agent, allowed, homed
from .harness_here import serving

if TYPE_CHECKING:
    from pathlib import Path

CLOSED = {"preset": "workspace-write", "network": False}
NATIVE = {"holder": "native", "why": ""}


@pytest.fixture(autouse=True)
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
        **over,
    }
    with serving(root or BUILTIN / harness, harness) as host:
        return checked(
            host.served, params.AgentCheck.model_validate(asked), Cancelled()
        )


def scripted(grant: dict[str, Any], **over: Any) -> dict[str, Any]:
    """What is said of an agent of the scripted harness."""
    said = {"model": "counted-one"}
    return asks("scripted", grant, root=SCRIPTED, said=said, **over)


@pytest.mark.parametrize(
    "over",
    [{}, {"elsewhere": True}, {"elsewhere": True, "fenceless": True}],
)
def test_what_a_machine_can_fence_is_no_word_of_a_harness(
    monkeypatch: pytest.MonkeyPatch, over: dict[str, bool]
) -> None:
    """It is asked of none, and nothing is said of it: its owner knows, which puts the fence up."""

    def asked(**_: object) -> bool:
        raise AssertionError("a machine was asked what it can fence")

    monkeypatch.setattr(fence, "enforceable", asked)
    monkeypatch.setattr(fence, "landlocked", asked)
    for grant in (CLOSED, allowed()):
        said = scripted(grant, **over)
        assert (said["unheld"], said["prediction"]) == ("", None)
        assert said["counting"] == "exact"


@pytest.mark.parametrize("elsewhere", [False, True])
def test_an_added_cli_is_cut_off_the_network_only_where_its_hosts_are_declared(
    elsewhere: bool,
) -> None:
    """Nothing else says where its model is, and one that cannot reach it takes no turn."""
    entry = {"command": ["roofer-acp", "--acp"]}
    setting("clis", "roofer", value=entry)
    said = {"harness": "roofer", "model": "", "command": entry["command"]}

    def unheld(grant: dict[str, Any]) -> str:
        return asks("acp", grant, said=said, elsewhere=elsewhere)["unheld"]

    assert "nothing says which hosts roofer's model is at" in unheld(CLOSED)
    assert unheld(allowed()) == ""
    setting("clis", "roofer", value={**entry, "hosts": ["api.example.com"]})
    assert unheld(CLOSED) == ""


def test_a_grant_a_cli_refuses_anywhere_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whatever machine fences it."""
    said = asks("mcode", CLOSED, elsewhere=True)
    assert said["unheld"]
    assert said["prediction"] is None

    def refuses(*_: object) -> str:
        return "It never does."

    monkeypatch.setattr(AgentBase, "refuses", refuses)
    said = scripted(CLOSED, elsewhere=True)
    assert (said["unheld"], said["prediction"]) == ("It never does.", None)


def test_a_harness_whose_own_sandbox_holds_a_grant_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """And nothing where there is nothing to hold."""
    # One that starts no program, and so holds its own.
    assert asks("litellm", CLOSED)["prediction"] == NATIVE
    assert asks("litellm", allowed())["prediction"] is None

    def natively(*_: object) -> fence.Fence:
        return fence.Fence.of(
            rules=(("/", "write"),), online=True, workdir="/", home="/"
        )

    monkeypatch.setattr(AgentBase, "natively", natively)
    assert scripted(CLOSED)["prediction"] == NATIVE
    assert scripted(allowed())["prediction"] is None


def test_an_agent_no_fence_can_be_drawn_for_is_predicted_nothing_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Which is said as its session opens."""

    def refuses(**_: object) -> object:
        raise ValueError("no such scope")

    monkeypatch.setattr(fence.Fence, "of", refuses)
    said = scripted(CLOSED)
    assert (said["unheld"], said["prediction"]) == ("", None)
    assert said["counting"]
