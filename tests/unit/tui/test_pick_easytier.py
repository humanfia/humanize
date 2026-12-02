"""`hmz.tui.pick.EasyTiers`, `EasyTiering` and `EasyTierRemoves`: this machine's networks."""

from __future__ import annotations

import html
import re
from typing import TYPE_CHECKING, Any

from textual.app import App
from textual.widgets import Label

from hmz.tui import pick

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from textual.pilot import Pilot
    from textual.screen import Screen

_SECRET = "a secret of many bytes"
_SHARED = {
    "nodes": [
        {
            "url": "tcp://public.example:11010",
            "name": "Public",
            "up": True,
            "uptime": 0.995,
        },
        {"url": "udp://other.example:11010", "name": "", "up": None, "uptime": None},
    ]
}


class _Host(App[None]):
    """Puts one sheet up and keeps what it was answered with."""

    def __init__(self, sheet: Screen[Any]) -> None:
        super().__init__()
        self.sheet = sheet
        self.answers: list[object] = []

    def on_mount(self) -> None:
        self.push_screen(self.sheet, self.answers.append)


def _drawn(app: App[None]) -> str:
    """The screen as plain text."""
    cells = re.findall(r"<text[^>]*>([^<]*)</text>", app.export_screenshot())
    return html.unescape("".join(cells)).replace("\xa0", " ")


def _said(form: pick.EasyTiering) -> str:
    return str(form.query_one("#tuning", Label).content)


async def _settled(pilot: Pilot[None]) -> None:
    for _ in range(5):
        await pilot.pause()


def _form(
    one: Mapping[str, Any] | None,
    shared: Callable[[], Mapping[str, Any]] = lambda: _SHARED,
) -> pick.EasyTiering:
    return pick.EasyTiering(one, shared, taken=frozenset({"home"}))


def test_each_network_says_its_nodes_and_whether_a_secret_is_written() -> None:
    sheet = pick.EasyTiers(
        [
            {"name": "lab", "nodes": ["tcp://n.lab:11010"], "secret": True},
            {"name": "bare", "nodes": [], "secret": False, "more": "tolerated"},
        ]
    )

    rows = sheet.rows()

    assert [(answer, label) for answer, label, _ in rows] == [
        ("lab", "lab"),
        ("bare", "bare"),
    ]
    assert "tcp://n.lab:11010" in rows[0][2]
    assert "secret written" in rows[0][2]
    assert "no secret" in rows[1][2]
    assert sheet.nothing() == ""
    assert pick.EasyTiers([]).nothing() == "No EasyTier network yet."


async def test_adding_answers_with_no_network_s_name() -> None:
    host = _Host(pick.EasyTiers([{"name": "lab", "nodes": [], "secret": True}]))
    async with host.run_test() as pilot:
        await pilot.pause()
        await pilot.click("#act-add")
        await pilot.pause()

    (answer,) = host.answers
    assert isinstance(answer, str)
    assert answer not in {"", "lab"}


async def test_a_new_network_is_named_given_a_secret_and_a_shared_node() -> None:
    form = _form(None)
    host = _Host(form)
    async with host.run_test(size=(100, 30)) as pilot:
        await _settled(pilot)
        assert "tcp://public.example:11010" in _drawn(host)
        assert "99.5% up in 24h" in _drawn(host)

        await pilot.press(*"lab", "enter", *_SECRET, "enter")
        await pilot.pause()
        # Drawn as bullets, never as itself.
        assert _SECRET not in _drawn(host)
        form.dropped("node:tcp://public.example:11010", "on")
        form.action_done()
        await pilot.pause()

    assert host.answers == [
        {"name": "lab", "nodes": ["tcp://public.example:11010"], "secret": _SECRET}
    ]


async def test_a_network_opened_keeps_its_secret_left_blank_and_its_nodes() -> None:
    one = {
        "name": "lab",
        "nodes": ["tcp://public.example:11010", "wss://own.example:443"],
        "secret": True,
    }
    form = _form(one)
    host = _Host(form)
    async with host.run_test(size=(100, 30)) as pilot:
        await _settled(pilot)
        assert "Left empty, kept as it is" in _drawn(host)
        form.action_done()
        await pilot.pause()

    assert host.answers == [
        {
            "name": "lab",
            "nodes": ["tcp://public.example:11010", "wss://own.example:443"],
        }
    ]


async def test_shared_nodes_that_cannot_be_read_are_said_and_typed_ones_taken() -> None:
    def unread() -> Mapping[str, Any]:
        raise OSError("the status page is down")

    one = {"name": "lab", "nodes": ["tcp://own.example:11010"], "secret": True}
    form = _form(one, unread)
    host = _Host(form)
    async with host.run_test(size=(100, 30)) as pilot:
        await _settled(pilot)
        said = _said(form)
        assert "the status page is down" in said
        assert "Add the nodes by their URL instead." in said
        form.action_done()
        await pilot.pause()

    assert host.answers == [{"name": "lab", "nodes": ["tcp://own.example:11010"]}]


async def _refused(
    one: Mapping[str, Any] | None, *keys: str, then: str = ""
) -> tuple[list[object], str]:
    form = _form(one)
    host = _Host(form)
    async with host.run_test(size=(100, 30)) as pilot:
        await _settled(pilot)
        await pilot.press(*keys)
        await pilot.pause()
        if then:
            form.dropped(then, "on")
        form.action_done()
        await pilot.pause()
        said = _said(form)
    return host.answers, said


async def test_a_short_secret_is_refused() -> None:
    answers, said = await _refused(
        None, *"lab", "enter", *"short", "enter", then="node:udp://other.example:11010"
    )

    assert answers == []
    assert "A secret must be at least 16 bytes." in said


async def test_a_name_taken_is_refused() -> None:
    answers, said = await _refused(None, *"home", "enter", *_SECRET, "enter")

    assert answers == []
    assert "home is there already." in said


async def test_a_name_that_is_not_one_is_refused_before_the_form_closes() -> None:
    answers, said = await _refused(None, *"home lab", "enter", *_SECRET, "enter")

    assert answers == []
    assert "home lab is not a daemon's name" in said


async def test_a_node_listed_twice_is_one_switch() -> None:
    twice = {"nodes": [_SHARED["nodes"][0], _SHARED["nodes"][0], "not a node"]}
    host = _Host(_form({"name": "lab", "nodes": [], "secret": True}, lambda: twice))
    async with host.run_test(size=(100, 30)) as pilot:
        await _settled(pilot)
        assert _drawn(host).count("tcp://public.example:11010") == 1


async def test_a_network_with_no_node_is_refused() -> None:
    answers, said = await _refused({"name": "lab", "nodes": [], "secret": True})

    assert answers == []
    assert "An EasyTier daemon needs at least one node." in said


async def test_a_node_that_is_not_one_is_refused() -> None:
    one = {"name": "lab", "nodes": ["http://wrong.example"], "secret": True}
    answers, said = await _refused(one)

    assert answers == []
    assert "Say a node as tcp://host:port" in said


async def test_a_network_opened_is_removed_from_its_form() -> None:
    host = _Host(_form({"name": "lab", "nodes": [], "secret": True}))
    async with host.run_test(size=(100, 30)) as pilot:
        await _settled(pilot)
        await pilot.click("#act-remove")
        await pilot.pause()

    (answer,) = host.answers
    assert isinstance(answer, str)


async def test_removing_is_asked_first() -> None:
    box = pick.EasyTierRemoves("lab")

    assert box.asked == "Remove lab?"
    assert [answer for answer, _, _ in box.rows()] == ["yes", "no"]
