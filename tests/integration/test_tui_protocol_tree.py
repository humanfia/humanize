"""`protocol/tui/tree/*.yaml` against the widgets each screen of the terminal interface mounts.

Each file lists what one screen contains, as a tree of Textual widget types and ids in the shape
of a Playwright ARIA snapshot (`- Type#id`, a node with children ending in `:` and its children
indented under it, `- Type#id: "text"` for a widget showing that text). The screen is mounted here
with Textual's pilot and its DOM exported in that shape; the file has to be a sub-tree of it:
every node it lists is there, in its order, somewhere under the node it is listed under.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
import yaml
from textual.widget import Widget

from hmz.tui import Humanize
from hmz.tui.flows import Flows
from hmz.tui.monitoring import Monitoring
from hmz.tui.pick import Epics
from hmz.tui.settings import Adjusts
from tests.integration.doubles_tui import (
    SIZE,
    TALKS,
    on,
    opened,
    shows,
    stand_in,
    talks_set_up,
    typed,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from textual.dom import DOMNode
    from textual.pilot import Pilot

#: Every epic here is held by a daemon of the test's own, in this process.
pytestmark = pytest.mark.usefixtures("daemon")

TREES = Path(__file__).parents[2] / "protocol" / "tui" / "tree"


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asking: None) -> Path:
    """The stand-in `claude` on `PATH`, with the flow that talks to it set up.

    Its sessions run inside a fence that is not put up here, as in `test_tui_monitor.py`.
    """
    del asking

    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: object) -> list[str]:
        del fence
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    workspace = stand_in(tmp_path, monkeypatch)
    talks_set_up(workspace)
    return workspace


class Node:
    """One widget of a tree: its Textual type, its id, the text it shows, and what it holds."""

    def __init__(
        self,
        kind: str,
        ident: str = "",
        text: str = "",
        children: list[Node] | None = None,
    ) -> None:
        self.kind, self.ident, self.text = kind, ident, text
        self.children = children or []
        #: Every Textual type the widget is, its own and its bases', for an exported node.
        self.kinds: set[str] = {kind}

    def flat(self) -> list[Node]:
        """This node's descendants, in document order."""
        return [each for child in self.children for each in (child, *child.flat())]


def _kind(widget: DOMNode) -> tuple[str, set[str]]:
    """The nearest Textual type of `widget`, and every Textual type it is."""
    textual = [
        cls.__name__
        for cls in type(widget).__mro__
        if cls.__module__.startswith("textual.")
    ]
    return textual[0], set(textual)


def _shown(widget: DOMNode) -> str:
    if not isinstance(widget, Widget):
        return ""
    try:
        return str(widget.render())
    except Exception:  # noqa: BLE001 - a widget that cannot render alone shows nothing here
        return ""


def export(widget: DOMNode) -> Node:
    """The DOM under `widget` as a tree of :class:`Node`, every widget of it."""
    kind, kinds = _kind(widget)
    node = Node(
        kind,
        widget.id or "",
        _shown(widget),
        [export(child) for child in widget.children],
    )
    node.kinds = kinds
    return node


def dumped(node: Node, depth: int = 0) -> str:
    """`node`'s children in the YAML shape of the files, for reading a failure."""
    lines: list[str] = []
    for child in node.children:
        head = child.kind + (f"#{child.ident}" if child.ident else "")
        lines.append("  " * depth + f"- {head}" + (":" if child.children else ""))
        lines.append(dumped(child, depth + 1))
    return "\n".join(line for line in lines if line)


def parsed(listed: list[Any]) -> list[Node]:
    """The nodes of a file, from its YAML."""
    nodes: list[Node] = []
    for item in listed:
        head: object = item
        value: object = None
        if isinstance(item, dict):
            ((head, value),) = cast("dict[str, object]", item).items()
        kind, _, ident = str(head).partition("#")
        children = parsed(cast("list[Any]", value)) if isinstance(value, list) else []
        text = value if isinstance(value, str) else ""
        nodes.append(Node(kind, ident, text, children))
    return nodes


def _fits(wanted: Node, there: Node) -> bool:
    return (
        wanted.kind in there.kinds
        and (not wanted.ident or wanted.ident == there.ident)
        and wanted.text in there.text
        and _within(wanted.children, there.flat())
    )


def _within(wanted: list[Node], there: list[Node]) -> bool:
    """Whether every one of `wanted` fits a node of `there`, in order."""
    if not wanted:
        return True
    first, rest = wanted[0], wanted[1:]
    return any(
        _fits(first, one) and _within(rest, there[at + 1 :])
        for at, one in enumerate(there)
    )


def _protocol(name: str) -> list[Node]:
    with (TREES / f"{name}.yaml").open(encoding="utf-8") as kept:
        return parsed(yaml.safe_load(kept))


async def _log(pilot: Pilot[None]) -> None:
    await opened(pilot)


async def _flow(pilot: Pilot[None]) -> None:
    await opened(pilot)
    await typed(pilot, "/flow")
    await on(pilot, Flows)


async def _settings(pilot: Pilot[None]) -> None:
    await opened(pilot)
    await typed(pilot, "/settings")
    await on(pilot, Adjusts)


async def _epics(pilot: Pilot[None]) -> None:
    await opened(pilot)
    await typed(pilot, "/epics")
    await on(pilot, Epics)


async def _monitor(pilot: Pilot[None]) -> None:
    await opened(pilot)
    await typed(pilot, f"/flow {TALKS} wait a moment")
    await shows(pilot, "still on it")
    await pilot.press("left")
    await on(pilot, Monitoring)


#: Each file of `protocol/tui/tree/`, and how its screen is reached from the interface opening.
SCREENS: dict[str, Callable[[Pilot[None]], Awaitable[None]]] = {
    "log": _log,
    "flow": _flow,
    "settings": _settings,
    "epics": _epics,
    "monitor": _monitor,
}


def test_every_file_is_a_screen_mounted_here() -> None:
    assert {path.stem for path in TREES.glob("*.yaml")} == set(SCREENS)


@pytest.mark.parametrize("name", sorted(SCREENS))
async def test_the_screen_holds_the_tree_its_file_lists(
    workspace: Path, name: str
) -> None:
    del workspace
    app = Humanize(flow=TALKS)
    async with app.run_test(size=SIZE) as pilot:
        await SCREENS[name](pilot)
        await pilot.pause()
        drawn = export(app.screen)
        wanted = _protocol(name)
        assert _within(wanted, drawn.flat()), f"the screen holds:\n{dumped(drawn)}"
