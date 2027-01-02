"""`hmz.tui.monitoring`: the run drawn -- boxes, rows and the board -- as markup."""

from __future__ import annotations

import contextlib
import time
from typing import TYPE_CHECKING
from unittest import mock

import pytest
from textual import events, on
from textual.app import App
from textual.content import Content
from textual.widgets import OptionList

import hmz.tui.pick.flowsetup
from hmz.tui.interface.prompt import Editor
from hmz.tui.model.board import ANYONE, FLOW
from hmz.tui.model.flows import EnvRole
from hmz.tui.model.watching import Figures, Shape, Under
from hmz.tui.monitoring.model import (
    OUTWORLDER,
    BoardSeen,
    Drawn,
    Line,
    Placed,
    columns,
    declared_places,
    diagram,
    elsewhere,
    fleet,
    floated,
    harnessed,
    listed_row,
    needs,
    place_key,
    place_row,
    session_row,
)
from hmz.tui.monitoring.screen import Monitoring
from hmz.tui.monitoring.sheets import Entry, details

if TYPE_CHECKING:
    from collections.abc import Iterator

    from textual.pilot import Pilot

_GIB = 1 << 30


def _plain(markup: str) -> str:
    """What a row reads as once its colours are taken off."""
    return Content.from_markup(markup).plain


def _shape(**changed: object) -> Shape:
    held: dict[str, object] = {"turns": {}, "working": frozenset(), "handovers": {}}
    held.update(changed)
    return Shape(**held)  # pyright: ignore[reportArgumentType]


def test_an_outworlders_node_is_read_under_its_own_prefix() -> None:
    assert OUTWORLDER == "outworlder:"


@pytest.mark.parametrize(
    ("placed", "key"),
    [
        (
            {"role": "ws", "kind": "ssh", "target": "box", "workdir": "/w"},
            "ws\x1fssh\x1fbox\x1f/w",
        ),
        ({"role": "ws", "kind": "local"}, "ws\x1flocal\x1f\x1f"),
        ({}, "\x1f\x1f\x1f"),
        ({"role": None, "kind": "docker", "extra": 1}, "\x1fdocker\x1f\x1f"),
    ],
)
def test_place_key_is_role_and_where(placed: dict[str, object], key: str) -> None:
    assert place_key(placed) == key


def test_a_worktree_of_one_role_is_a_place_of_its_own() -> None:
    one = place_key({"role": "ws", "kind": "local", "workdir": "/a"})
    two = place_key({"role": "ws", "kind": "local", "workdir": "/b"})

    assert one != two


def _role(cpu: int = 1, memory: int = 0, gpu: int = 0, gpu_memory: int = 0) -> EnvRole:
    return EnvRole("ws", cpu=cpu, memory=memory, gpu=gpu, gpu_memory=gpu_memory)


@pytest.mark.parametrize(
    ("role", "said"),
    [
        (_role(), ()),
        (_role(cpu=4), ("4 CPUs",)),
        (_role(memory=_GIB // 2), ("0.5 GiB memory",)),
        (_role(gpu=1), ("1 GPU",)),
        (
            _role(cpu=8, memory=16 * _GIB, gpu=2, gpu_memory=80 * _GIB),
            ("8 CPUs", "16 GiB memory", "2 GPUs", "80 GiB per GPU"),
        ),
    ],
)
def test_needs_says_what_a_role_asks_of_its_machine(
    role: EnvRole, said: tuple[str, ...]
) -> None:
    assert needs(role) == said


def _asked(said: dict[str, object] | Exception) -> mock.MagicMock:
    """This machine's daemon, answering `flows.get` with `said` or refusing with it."""
    peer = mock.MagicMock()
    if isinstance(said, Exception):
        peer.call.side_effect = said
    else:
        peer.call.return_value = said
    return peer


@pytest.fixture
def daemon() -> Iterator[None]:
    hmz.tui.pick.flowsetup.forget_declared()
    yield
    hmz.tui.pick.flowsetup.forget_declared()


@pytest.mark.usefixtures("daemon")
def test_drawing_a_flow_asks_the_daemon_nothing() -> None:
    peer = _asked({"name": "u15-flow", "envs": [{"name": "ws", "cpu": 1}]})

    with mock.patch("hmz.sdk.Client.local", return_value=contextlib.nullcontext(peer)):
        assert declared_places("u15-flow") == ()
        time.sleep(0.05)
        assert declared_places("u15-flow") == ()

    assert peer.call.call_count == 0


@pytest.mark.usefixtures("daemon")
def test_a_flow_loaded_is_drawn_as_it_declared() -> None:
    envs = [{"name": "ws", "cpu": 1}, {"name": "gpu", "cpu": 2, "gpu": 1}]
    peer = _asked({"name": "u15-flow", "envs": envs})

    with mock.patch("hmz.sdk.Client.local", return_value=contextlib.nullcontext(peer)):
        hmz.tui.pick.flowsetup.declaration("u15-flow")
        found = declared_places("u15-flow")
        assert declared_places("u15-flow") == found

    assert found == (EnvRole("ws", cpu=1), EnvRole("gpu", cpu=2, gpu=1))
    assert peer.call.call_count == 1


@pytest.mark.usefixtures("daemon")
def test_a_flow_that_will_not_load_declares_nothing() -> None:
    from hmz.sdk import Refused

    peer = _asked(Refused("u15-broken cannot be set up: it will not import", code=404))

    with mock.patch("hmz.sdk.Client.local", return_value=contextlib.nullcontext(peer)):
        hmz.tui.pick.flowsetup.declaration("u15-broken")
        assert declared_places("u15-broken") == ()
        assert peer.call.call_count == 1


def test_the_board_holds_its_lines_in_the_order_said() -> None:
    board = BoardSeen(
        [
            {"key": "goal", "value": "ship it", "whose": FLOW, "unknown": 1},
            {"key": "note"},
        ],
        lambda key, value: None,
    )

    assert board.items() == [
        Line("goal", "ship it", whose=FLOW),
        Line("note", whose=ANYONE),
    ]
    assert board.held("note") == Line("note")
    assert board.held("nothing") is None


def test_the_board_asks_for_a_line_to_change_or_come_off() -> None:
    asked: list[tuple[str, str]] = []
    board = BoardSeen([], lambda key, value: asked.append((key, value)))

    board.put("goal", "ship it")
    board.drop("goal")

    assert asked == [("goal", "ship it"), ("goal", "")]
    assert board.items() == []


def test_the_board_hands_out_a_copy_of_its_lines() -> None:
    board = BoardSeen([{"key": "a"}], lambda key, value: None)

    board.items().clear()

    assert board.items() == [Line("a")]


@pytest.mark.parametrize(
    ("key", "label", "about"),
    [
        ("", "Next", "name the line first, then type what it says"),
        ("goal", "Save", "write the line to the board, or remove it if empty"),
    ],
)
def test_an_entry_names_a_line_first_unless_it_has_one(
    key: str, label: str, about: str
) -> None:
    entry = Entry(key, "", BoardSeen([], lambda key, value: None))

    [action] = entry.actions()

    assert entry.crumb() == "Board line"
    assert (action.key, action.label, action.about) == ("onward", label, about)


def test_a_node_and_a_place_default_to_saying_nothing() -> None:
    assert Drawn("a") == Drawn("a", "", "", working=False, reading=False, unread=False)
    assert Placed("k", "ws", "local").sessions == ()


def test_a_diagram_is_a_box_per_agent_in_order() -> None:
    drawn = [
        Drawn("NeiKos496", runs="builder · claude · opus", working=True),
        Drawn("Ajax17"),
    ]
    shape = _shape(
        turns={"NeiKos496": 1, "Ajax17": 2},
        working=frozenset({"NeiKos496"}),
        handovers={("NeiKos496", "Ajax17"): 2, ("Ajax17", "NeiKos496"): 1},
        since={"NeiKos496": 75.0, "Ajax17": 5.0},
        latest=("NeiKos496", "Ajax17"),
        used={"Ajax17": 1500},
    )

    first, second = diagram(drawn, shape, 80)

    plain = [_plain(line) for line in first]
    assert plain[0].strip().startswith("┏")
    assert "▸ ● NeiKos496" in plain[1]
    assert plain[1].rstrip().endswith("1m15s ┃")
    assert "builder · claude · opus · 1 turn" in plain[2]
    assert plain[-1].strip().startswith("┗")
    # The arrows say which way and how often, lit for the handover taken last.
    assert "╱ ↓ 2 ╱ ↑ 1" in _plain(second[0])  # noqa: RUF001
    assert "$primary" in second[0]
    assert "○ Ajax17" in _plain(second[2])
    assert "idle 5s" in _plain(second[2])
    assert "2 turns · 1.5k tokens" in _plain(second[3])


def test_every_row_of_a_box_is_as_wide_as_the_last() -> None:
    drawn = [Drawn("x" * 200, runs="y" * 200)]

    [block] = diagram(drawn, _shape(), 60)

    assert len({len(_plain(line)) for line in block}) == 1
    assert "…" in _plain(block[2])


def test_two_agents_never_handed_between_are_joined_by_a_dotted_spine() -> None:
    _, second = diagram([Drawn("a"), Drawn("b")], _shape(), 80)

    assert _plain(second[0]).strip() == "┇"


def test_each_box_wears_its_lane_down_its_left_side_and_the_cursors_is_pink() -> None:
    drawn = [Drawn(f"a{at}") for at in range(7)]

    blocks = diagram(drawn, _shape(), 80, here="a1")

    # Six lanes in the flow's order, and then the first again.
    lanes = [next(line for line in block if "█" in line) for block in blocks]
    assert [line.split("$hmz-lane-")[1][0] for line in lanes] == list("1234561")
    # The frame under the cursor is the cursor's plane; every other is a quiet rule.
    assert "[$block-cursor-background]┏" in blocks[1][-4]
    assert "[$hmz-line-strong]┏" in blocks[0][0]


def test_the_cursor_is_marked_beside_the_name_of_its_box() -> None:
    [block] = diagram([Drawn("a")], _shape(), 80, here="a")

    marked = [at for at, line in enumerate(block) if "$primary]❯" in line]
    assert marked == [1]


@pytest.mark.parametrize(
    ("drawn", "flag"),
    [
        (Drawn("a", reading=True), "reading"),
        (Drawn("a", unread=True), "unread"),
        (Drawn("a"), ""),
    ],
)
def test_a_box_says_whether_it_is_being_read(drawn: Drawn, flag: str) -> None:
    [block] = diagram([drawn], _shape(), 80)

    assert (flag in _plain(block[2])) if flag else "read" not in _plain(block[2])


def test_an_opened_agent_has_its_sessions_and_places_said() -> None:
    places = {"a": [Placed("k", "ws", "docker"), Placed("k2", "", "local")]}
    shape = _shape(under={"a": (Under("s", "sub"),)})

    [shut] = diagram([Drawn("a")], shape, 80, sessions={"a": 3}, places=places)
    [opened] = diagram([Drawn("a")], shape, 80, opened={"a"})

    assert "3 sessions" in _plain(shut[2])
    assert "▤ ws docker · ▤ local" in _plain(shut[3])
    assert any("sub" in line for line in shut)
    assert "▾" in _plain(opened[1])
    assert not any("sub" in line for line in opened)


def test_a_fleet_hangs_under_a_box_and_is_cut_when_long() -> None:
    under = [Under(f"s{at}", f"task {at}", working=at == 0) for at in range(6)]

    lines = [_plain(line) for line in fleet(under, 60)]

    assert lines[0] == "  ┣╸◆ task 0"
    assert lines[1] == "  ┣╸◇ task 1"
    assert len(lines) == 5
    assert lines[-1] == "  ┗╸◇ 2 more"


def test_a_short_fleet_ends_its_branch_and_none_draws_nothing() -> None:
    assert [_plain(line) for line in fleet([Under("s", "only")], 60)] == ["  ┗╸◆ only"]
    assert fleet([], 60) == []


def test_a_session_row_hangs_under_its_agent() -> None:
    shape = _shape(
        turns={"NeiKos496/1": 2},
        since={"NeiKos496/1": 3.0},
        used={"NeiKos496/1": 2000},
        under={"NeiKos496/1": (Under("x", "sub"),)},
    )

    row = session_row(
        Drawn("NeiKos496/1", working=True, reading=True), shape, 80, last=True
    )

    first, sub = (_plain(line) for line in row.splitlines())
    assert "┗╸● NeiKos496/1 · 2 turns · 2.0k tokens" in first
    assert first.rstrip().endswith("reading · 3s")
    assert sub.endswith("┗╸◆ sub")


def test_a_session_row_is_called_by_the_last_part_of_its_name() -> None:
    row = session_row(Drawn("NeiKos496/1", named="NeiKos496 · first"), _shape(), 80)

    assert "┣╸○ first" in _plain(row)
    assert "idle 0s" in _plain(row)


def test_a_place_row_says_its_role_and_where_it_is() -> None:
    place = Placed("k", "ws", "ssh", target="box", workdir="/w")

    assert _plain(place_row(place, 80)) == "     ┃   ▤ ws · ssh · box · /w"
    assert _plain(place_row(place, 80, last=True)).startswith("         ▤")
    assert "❯" in place_row(place, 80, here=True)


@pytest.mark.parametrize(
    ("harness", "row"),
    [
        ("", "local: on this machine, in this folder"),
        ("local", "local: on this machine, in this folder"),
        ("env", "env: on the environment's machine"),
        ("self", "env: on the environment's machine"),
        ("docker", "docker: on another environment's machine, through the anchor"),
        ("ssh@box", "ssh@box: on another environment's machine, through the anchor"),
        (
            "ssh@box:2222",
            "ssh@box:2222: on another environment's machine, through the anchor",
        ),
        ("ssh:box", "ssh:box"),
    ],
)
def test_the_harness_row_says_where_the_harness_went(harness: str, row: str) -> None:
    place = Placed(
        "k", "ws", "ssh", target="box", sessions=("s",), harnesses=(harness,)
    )

    assert harnessed(place) == row


def test_an_anchored_place_has_its_local_harness_said_as_running_there() -> None:
    place = Placed("k", "ws", "ssh", anchored=True, sessions=("s",), harnesses=("",))

    assert harnessed(place) == "local: on this machine, running in this environment"


def test_harnesses_that_went_apart_are_said_session_by_session() -> None:
    place = Placed(
        "k",
        "ws",
        "ssh",
        sessions=("a", "b", "c"),
        harnesses=("self", "env", "docker@x"),
    )

    assert harnessed(place) == "env for a, b · docker@x for c"


def test_the_list_has_its_columns_named() -> None:
    said = _plain(columns(120))

    for name in ("node", "model · runtime", "turns", "time", "tokens"):
        assert name in said


def test_a_listed_row_puts_each_figure_in_its_column() -> None:
    row = _plain(
        listed_row(
            120,
            mark="●",
            named="NeiKos496",
            what="builder · claude · opus",
            turns="3 turns",
            clock="1m00s",
            tokens="1.2k",
            working=True,
            fold="▸",
            flag=("unread", "$secondary"),
        )
    )

    assert row.startswith("   ▸ ● NeiKos496 unread")
    assert row.endswith("3 turns       1m00s      1.2k")
    assert len(row) == len(_plain(columns(120)))


def test_a_listed_row_cuts_a_long_name() -> None:
    row = _plain(
        listed_row(
            120,
            mark="○",
            named="n" * 50,
            what="",
            turns="",
            clock="",
            tokens="",
            working=False,
        )
    )

    assert "n" * 22 + "…" in row
    assert "n" * 24 not in row


def test_floated_puts_whatever_is_working_first_and_keeps_order() -> None:
    nodes = [(False, "a"), (True, "b"), (False, "c"), (True, "d")]

    assert floated(nodes) == ["b", "d", "a", "c"]
    assert floated([]) == []


def test_elsewhere_says_the_handovers_no_arrow_was_drawn_for() -> None:
    drawn = [Drawn("a"), Drawn("b"), Drawn("c")]
    shape = _shape(
        handovers={("a", "b"): 1, ("a", "c"): 2, ("c", "zed"): 1, ("b", "c"): 4}
    )

    assert [_plain(line) for line in elsewhere(drawn, shape)] == [
        "a → c · ×2",
        "c → zed · ×1",
    ]


def test_a_one_after_another_flow_has_nothing_said_elsewhere() -> None:
    drawn = [Drawn("a"), Drawn("b")]

    assert elsewhere(drawn, _shape(handovers={("a", "b"): 3, ("b", "a"): 1})) == []


def _details(**epic: object) -> dict[str, list[tuple[str, str]]]:
    said = details(epic, calls=(), lasted=75, tally=("input 1.2k", "$0.40 · 3 out/s"))
    return {
        heading: [(field, _plain(value)) for field, value in rows]
        for heading, rows in said
    }


def test_the_epic_says_its_figures_and_its_budget_against_what_has_gone() -> None:
    said = _details(
        state="running",
        budget={"cost": 2.0, "duration": "PT10M", "graceful": False},
        usage={"cost": 0.6, "duration": "PT5M", "output_tokens": 10},
    )

    assert said["Figures"] == [
        ("time", "1m15s elapsed"),
        ("spent", "$0.40 · 3 out/s"),
        ("tokens", "input 1.2k"),
    ]
    assert said["Budget"] == [
        ("cost", "$0.60 of $2.00  ███░░░░░░░ 30%"),
        ("time", "1m15s of 10m00s  █░░░░░░░░░ 12%"),
        ("when spent", "cut off at once"),
    ]


def test_the_epic_says_which_limits_cut_a_turn_off_at_once() -> None:
    said = _details(
        state="running",
        budget={
            "cost": 2.0,
            "output_tokens": 100,
            "graceful": {"cost": False, "duration": False},
        },
        usage={"cost": 0.6},
    )

    # The duration it does not set cuts nothing off.
    assert said["Budget"][-1] == (
        "when spent",
        "cost cut off at once; otherwise the last turn finishes",
    )


def test_an_epic_with_no_limit_says_so_and_is_over_once_it_has_no_state() -> None:
    said = _details(budget={"cost": "Infinity"})

    assert said["Budget"] == [("limit", "none")]
    assert said["Figures"][0] == ("time", "1m15s total")


def test_the_epic_says_what_it_was_set_up_with() -> None:
    said = _details(
        flow="@local/writes",
        task="make it so",
        names={"coder": "ScreW"},
        agents={"coder": "claude/opus", "critic": "codex/gpt"},
        envs={"workspace": "local:."},
        params={"rounds": 3},
        profile_environment=True,
    )

    assert said["Set up"] == [
        ("flow", "@local/writes"),
        ("task", "make it so"),
        ("agents", "ScreW · coder=claude/opus"),
        ("", "critic=codex/gpt"),
        ("environments", "workspace=local:."),
        ("params", "rounds=3"),
        ("profiled", "environment"),
    ]
    assert said["Flows"] == [("", "@local/writes")]


@pytest.mark.parametrize(
    ("flags", "profiled"),
    [
        ({"profile_flow": True, "profile_environment": False}, "flow"),
        ({"profile_flow": True, "profile_environment": True}, "flow, environment"),
        ({"profile_flow": False, "profile": True}, "no"),
        ({}, "no"),
    ],
)
def test_the_epic_says_which_parts_of_it_are_profiled(
    flags: dict[str, bool], profiled: str
) -> None:
    assert ("profiled", profiled) in _details(**flags)["Set up"]


def test_the_flows_an_epic_called_are_said_under_it() -> None:
    said = details(
        {"flow": "outer"},
        calls=[
            {"ref": "outer:outer", "depth": 1, "since": 0.0},
            {"ref": "inner:inner", "depth": 2, "since": 0.0},
        ],
        lasted=0,
        tally=None,
    )

    flows = [
        _plain(value)
        for heading, rows in said
        if heading == "Flows"
        for _, value in rows
    ]
    assert [one.split("   ")[0] for one in flows] == ["outer", "  ▸ inner"]


class _Watching(App[None]):
    """The monitor alone, over a run of one agent."""

    def __init__(self) -> None:
        super().__init__()
        self.opened: set[str] = set()
        self.sent: list[str] = []
        self.read: list[str | None] = []

    def on_mount(self) -> None:
        self.push_screen(
            Monitoring(
                monitor=Figures,
                drawn=lambda: [Drawn("coder")],
                setup=lambda: ("ship", ("coder",), [], None),
                opened=self.opened,
            ),
            self.read.append,
        )

    @on(Editor.Sent)
    def _took(self, event: Editor.Sent) -> None:
        self.sent.append(event.text)

    async def ready(self, pilot: Pilot[None]) -> Editor:
        """Waits until the prompt has the keys and the agent is under the cursor."""
        for _ in range(500):
            await pilot.pause(0.01)
            if self.screen.query(Editor) and self.screen.query_one(Editor).has_focus:
                break
        assert self.screen.query_one("#graph", OptionList).highlighted is not None
        return self.screen.query_one(Editor)


async def _at_once(pilot: Pilot[None], *arrived: str | events.Paste) -> None:
    """Has keys arrive in one read of the terminal, none of them handled before the last is in.

    Args:
      pilot: What drives the interface.
      arrived: What is typed, a key by its name where that is longer, or something pasted.
    """
    for one in arrived:
        if isinstance(one, events.Paste):
            pilot.app.post_message(one)
        elif one == "space":
            pilot.app.post_message(events.Key(one, " "))
        else:
            pilot.app.post_message(events.Key(one, one if len(one) == 1 else None))
    for _ in range(3):
        await pilot.pause()


@pytest.mark.parametrize(
    ("arrived", "typed"),
    [
        (("a", "space", "b"), "a b"),
        (("a", "space", "space"), "a  "),
        ((events.Paste("ab"), "space"), "ab "),
        (("ctrl+j", "space"), "\n "),
        (("a", "enter", "b", "space"), "b "),
    ],
    ids=["letter", "space", "paste", "line-break", "after-a-line-sent"],
)
async def test_a_space_that_comes_with_what_was_typed_before_it_is_typed_too(
    arrived: tuple[str | events.Paste, ...], typed: str
) -> None:
    app = _Watching()
    async with app.run_test() as pilot:
        editor = await app.ready(pilot)

        await _at_once(pilot, *arrived)

        assert editor.text == typed
        assert app.opened == set()


@pytest.mark.parametrize(
    "before",
    [(), ("a", "enter"), (events.Paste(""),)],
    ids=["nothing", "a-line-sent", "an-empty-paste"],
)
async def test_a_space_that_comes_with_nothing_typed_before_it_opens_the_agent_out(
    before: tuple[str | events.Paste, ...],
) -> None:
    app = _Watching()
    async with app.run_test() as pilot:
        editor = await app.ready(pilot)

        await _at_once(pilot, *before, "space")

        assert app.opened == {"coder"}
        assert editor.text == ""


async def test_a_space_on_a_prompt_emptied_again_opens_the_agent_out_and_shuts_it() -> (
    None
):
    app = _Watching()
    async with app.run_test() as pilot:
        editor = await app.ready(pilot)

        await pilot.press("a", "space")
        assert editor.text == "a "
        await pilot.press("backspace", "backspace", "space")
        assert app.opened == {"coder"}
        await pilot.press("space")
        assert app.opened == set()
        assert editor.text == ""


async def test_the_keys_that_come_with_what_was_typed_before_them_are_the_prompts() -> (
    None
):
    app = _Watching()
    async with app.run_test() as pilot:
        editor = await app.ready(pilot)

        await _at_once(pilot, "a", "b", "left", "right")
        assert editor.cursor_location == (0, 2)
        await pilot.press("backspace", "backspace")

        await _at_once(pilot, "a", "b", "enter")
        assert app.sent == ["ab"]
        assert app.read == []

        # And the monitor's again, over a prompt with nothing typed at it.
        await pilot.press("right")
        assert app.read == [None]


async def test_a_line_of_the_board_is_kept_with_the_letters_its_enter_came_with() -> (
    None
):
    app = App[None]()
    said: list[tuple[str, str] | None] = []
    async with app.run_test() as pilot:
        app.push_screen(
            Entry("", "", BoardSeen([], lambda key, value: None)),
            said.append,
        )
        await pilot.pause()

        await _at_once(pilot, "a", "b", "enter", "c", "enter")

    assert said == [("ab", "c")]


async def test_a_line_is_sent_without_the_spaces_around_it() -> None:
    app = _Watching()
    async with app.run_test() as pilot:
        editor = await app.ready(pilot)

        editor.text = "  sounds  good \n"
        await pilot.press("enter")
        await pilot.pause()

        assert app.sent == ["sounds  good"]
        assert editor.text == ""
