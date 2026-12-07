"""The flow's sockets, carried to the machine an agent's CLI runs on."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor.agents.carried import Carried, Uncarried, elsewhere
from hmz.coganchor.agents.tools import Toolbox
from hmz.coganchor.anchor import AnchorConfig
from hmz.rpc.errors import RpcError

if TYPE_CHECKING:
    from hmz.coganchor.controller import Controller


class Controlling:
    """A controller that opens anchors and listens, keeping count; `gone` anchors have ended."""

    def __init__(self) -> None:
        self.opened: list[tuple[str, str | None]] = []
        self.closed: list[str] = []
        self.listened: list[tuple[str, str, str]] = []
        self.stocked: list[tuple[str, dict[str, list[str]]]] = []
        self.gone: set[str] = set()
        self.unreachable = False
        self.busy: set[str] = set()

    def anchors_open(
        self, target: str, exports: list[Any], *, token: str | None = None
    ) -> str:
        assert exports == []
        if self.unreachable:
            raise OSError(f"{target} cannot be reached from here")
        self.opened.append((target, token))
        return f"anchor-{len(self.opened)}"

    def anchors_close(self, anchor: str) -> None:
        self.closed.append(anchor)

    def _alive(self, anchor: str) -> None:
        if anchor in self.gone:
            raise RpcError(404, f"There is no anchor {anchor}.")
        if anchor in self.busy:
            raise RpcError(503, "Try again.")

    def tunnel_listen(self, anchor: str, name: str, local: str) -> dict[str, Any]:
        self._alive(anchor)
        self.listened.append((anchor, name, local))
        at = f"/tmp/hmz.{anchor}"
        return {"path": f"{at}/{name}", "dir": at, "exe": "/there/coganchor"}

    def tunnel_programs(
        self, anchor: str, programs: dict[str, list[str]]
    ) -> dict[str, Any]:
        self._alive(anchor)
        self.stocked.append((anchor, dict(programs)))
        return {"dir": f"/tmp/hmz.{anchor}"}


@pytest.fixture
def controlling() -> Controlling:
    return Controlling()


def _carried(controlling: Controlling, token: str | None = None) -> Carried:
    return Carried(
        "ssh://box", token, controller=lambda: cast("Controller", controlling)
    )


@pytest.mark.parametrize(
    ("anchor", "there"),
    [
        (None, None),
        (AnchorConfig(target="ssh://box"), None),
        (AnchorConfig(target="local:/srv", native=True), None),
        (AnchorConfig(target="ssh://box", native=True), ("ssh://box", None)),
        (
            AnchorConfig(target="tcp://box:7", token="s", native=True),
            ("tcp://box:7", "s"),
        ),
        (AnchorConfig(target="ssh://box", harness="same"), ("ssh://box", None)),
        (
            AnchorConfig(target="ssh://box", harness="docker://gpu"),
            ("docker://gpu", None),
        ),
        (AnchorConfig(target="ssh://box", harness="local"), None),
    ],
)
def test_elsewhere_is_the_machine_a_cli_runs_on_where_that_is_not_here(
    anchor: AnchorConfig | None, there: tuple[str, str | None] | None
) -> None:
    assert elsewhere(anchor) == there


def test_a_socket_is_listened_for_once_on_one_anchor(controlling: Controlling) -> None:
    carried = _carried(controlling, "s")

    first = carried.socket(".tools.sock", "/here/tools.sock")
    again = carried.socket(".tools.sock", "/here/tools.sock")
    other = carried.socket(".cli.sock", "/here/cli.sock")

    assert first == again == ("/there/coganchor", "/tmp/hmz.anchor-1/.tools.sock")
    assert other == ("/there/coganchor", "/tmp/hmz.anchor-1/.cli.sock")
    assert controlling.opened == [("ssh://box", "s")]
    assert [one[1] for one in controlling.listened] == [".tools.sock", ".cli.sock"]


def test_an_anchor_that_has_gone_is_opened_again_and_listened_on_again(
    controlling: Controlling,
) -> None:
    carried = _carried(controlling)
    carried.socket(".tools.sock", "/here/tools.sock")
    controlling.gone.add("anchor-1")

    said = carried.socket(".tools.sock", "/here/tools.sock")

    assert said == ("/there/coganchor", "/tmp/hmz.anchor-2/.tools.sock")
    assert [one[0] for one in controlling.listened] == ["anchor-1", "anchor-2"]


def test_an_anchor_that_answers_otherwise_is_kept_and_the_failure_said(
    controlling: Controlling,
) -> None:
    carried = _carried(controlling)
    carried.socket(".tools.sock", "/here/tools.sock")
    controlling.busy.add("anchor-1")

    with pytest.raises(Uncarried, match="Try again"):
        carried.socket(".tools.sock", "/here/tools.sock")
    controlling.busy.clear()

    assert carried.socket(".tools.sock", "/here/tools.sock")[1].startswith(
        "/tmp/hmz.anchor-1/"
    )
    assert controlling.opened == [("ssh://box", None)]


def test_programs_that_could_not_be_put_there_are_put_there_next_time(
    controlling: Controlling,
) -> None:
    carried = _carried(controlling)
    carried.socket(".cli.sock", "/here/cli.sock")
    programs = {"tix": ["/there/coganchor"]}
    controlling.busy.add("anchor-1")
    with pytest.raises(Uncarried):
        carried.stock(programs)
    controlling.busy.clear()

    carried.stock(programs)

    assert ("anchor-1", programs) in controlling.stocked


def test_a_socket_served_again_here_starts_afresh_there(
    controlling: Controlling,
) -> None:
    carried = _carried(controlling)
    carried.socket(".tools.sock", "/here/one.sock")

    said = carried.socket(".tools.sock", "/here/two.sock")

    assert said[1] == "/tmp/hmz.anchor-2/.tools.sock"
    assert controlling.closed == ["anchor-1"]


def test_programs_are_put_there_only_when_they_change(controlling: Controlling) -> None:
    carried = _carried(controlling)
    carried.socket(".cli.sock", "/here/cli.sock")
    programs = {"tix": ["/there/coganchor", "internal", "cli"]}

    assert carried.stock(programs) == "/tmp/hmz.anchor-1"
    assert carried.stock(programs) == "/tmp/hmz.anchor-1"

    put = [one for one in controlling.stocked if one[1]]
    assert put == [("anchor-1", programs)]


def test_a_machine_that_cannot_be_reached_is_said_so(controlling: Controlling) -> None:
    controlling.unreachable = True

    with pytest.raises(
        Uncarried, match="cannot be carried to ssh://box: ssh://box cannot"
    ):
        _carried(controlling).socket(".tools.sock", "/here/tools.sock")


def test_closing_closes_the_anchor_once(controlling: Controlling) -> None:
    carried = _carried(controlling)
    carried.socket(".tools.sock", "/here/tools.sock")

    carried.close()
    carried.close()

    assert controlling.closed == ["anchor-1"]


def test_a_toolbox_carried_elsewhere_is_reached_through_the_coganchor_there(
    controlling: Controlling, monkeypatch: pytest.MonkeyPatch
) -> None:
    toolbox = Toolbox()
    monkeypatch.setattr(toolbox, "address", lambda: "/here/tools.sock")
    carried = _carried(controlling)
    toolbox.carried(lambda: carried)

    assert toolbox.command() == [
        "/there/coganchor",
        *("internal", "tools", "--at", "/tmp/hmz.anchor-1/.tools.sock"),
    ]
    server = toolbox.config()["mcpServers"]["humanize"]
    assert server["command"] == "/there/coganchor"

    toolbox.carried(lambda: None)
    assert toolbox.command()[-2:] == ["--at", "/here/tools.sock"]
