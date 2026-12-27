"""`hmz.tui.pick`: the lines the sheets say -- agents, switches, colours, settings, budgets."""

from __future__ import annotations

import datetime
import math

import pytest
from pydantic import BaseModel, Field

from hmz.tui._internal.model.agents import Runs
from hmz.tui._internal.model.budget import Budget, Graceful
from hmz.tui.dropdown import Value
from hmz.tui.pick import agents, flowsetup, marks, questions


@pytest.mark.parametrize(
    ("roles", "at", "said"),
    [
        (("coder", "reviewer"), 0, "coder"),
        (("coder", "reviewer"), 1, "reviewer"),
        (("coder",), 1, "agent 2 of 1"),
        ((), 0, "agent 1 of 0"),
    ],
)
def test_called_names_the_role_or_says_which_of_how_many(
    roles: tuple[str, ...], at: int, said: str
) -> None:
    assert agents.called(roles, at) == said


def test_reads_says_role_spec_and_account_apiece() -> None:
    runs = [Runs("claude/opus:high", "work"), Runs("codex/gpt:low")]

    assert agents.reads(("coder", "reviewer"), runs) == [
        "coder · claude/opus:high · work",
        "reviewer · codex/gpt:low",
    ]


def test_reads_leaves_out_a_role_it_was_not_given() -> None:
    assert agents.reads((), [Runs("claude/opus:high")]) == ["claude/opus:high"]


def test_reads_escapes_markup_in_what_it_was_given() -> None:
    (line,) = agents.reads(("[bold]",), [Runs("x/y:z")])

    assert line.startswith("\\[bold]")


@pytest.mark.parametrize(
    ("held", "tail"),
    [
        (agents.Held(), ""),
        (agents.Held(many=2), " · ○ 2"),
        (agents.Held(many=1, working=True), " · ● 1"),
        (agents.Held(many=3, unread=True), " · ○ 3 · unread"),
        (agents.Held(many=3, reading=True, unread=True), " · ○ 3 · reading"),
    ],
)
def test_reads_says_what_a_running_agent_holds(held: agents.Held, tail: str) -> None:
    (line,) = agents.reads(("coder",), [Runs("a/b:c")], [held])

    assert line == f"coder · a/b:c{tail}"


def test_reads_says_nothing_held_for_an_agent_past_the_holdings() -> None:
    lines = agents.reads(
        ("a", "b"), [Runs("x/1:h"), Runs("y/2:h")], [agents.Held(many=1)]
    )

    assert lines == ["a · x/1:h · ○ 1", "b · y/2:h"]


@pytest.mark.parametrize(
    ("values", "answer"),
    [
        (["on", "off"], True),
        (["off", "on"], True),
        (["on", "on"], False),
        (["on", "off", "auto"], False),
        (["yes", "no"], False),
        ([], False),
    ],
)
def test_switch_is_on_and_off_and_nothing_else(values: list[str], answer: bool) -> None:
    assert marks.switch(values) is answer


@pytest.mark.parametrize(("current", "cursor"), [("on", "off"), ("off", "on")])
def test_switched_opens_on_the_side_it_is_not(current: str, cursor: str) -> None:
    drop = marks.switched("details", current, ("shown", "hidden"))

    assert drop == marks.Drop(
        "details",
        (Value("on", "On", "shown"), Value("off", "Off", "hidden")),
        current,
        cursor=cursor,
    )
    assert marks.switch([one.value for one in drop.values])


def test_switched_says_nothing_beside_its_values_unless_told() -> None:
    drop = marks.switched("x", "on")

    assert [one.about for one in drop.values] == ["", ""]


@pytest.mark.parametrize(
    ("colour", "said", "marked"),
    [
        (marks.bad, "broke", "[red]broke[/red]"),
        (marks.iffy, "hm", "[yellow]hm[/yellow]"),
        (marks.bad, "", ""),
        (marks.iffy, "", ""),
    ],
)
def test_bad_and_iffy_colour_a_line_and_leave_nothing_blank(
    colour: object, said: str, marked: str
) -> None:
    assert callable(colour)
    assert colour(said) == marked


@pytest.mark.parametrize(
    ("ref", "said"),
    [
        ("ralph_loop:ralph_loop", "ralph_loop"),
        ("loop:review", "loop:review"),
        ("ralph_loop", "ralph_loop"),
        ("pkg.mod:mod", "pkg.mod:mod"),
    ],
)
def test_named_as_drops_the_name_a_module_already_says(ref: str, said: str) -> None:
    assert flowsetup.named_as(ref) == said


@pytest.mark.parametrize(
    ("calls", "of", "said"),
    [
        ([], "", ""),
        ([("a:a", None), ("b:b", 0)], "", "a ▸ b"),
        # Beside one that is stopping still, whose calls are told of first.
        ([("a:a", None), ("b:b", 0), ("c:c", None), ("d:d", 2)], "c:c", "c ▸ d"),
        ([("a:a", None), ("a:a", None)], "a:a", "a"),
        ([("a:a", None), ("b:b", 0)], "c:c", "c"),
        ([], "c:c", "c"),
    ],
)
def test_the_flows_running_are_named_as_who_called_whom(
    calls: list[tuple[str, int | None]], of: str, said: str
) -> None:
    going = [{"ref": ref, "parent": parent} for ref, parent in calls]
    assert flowsetup.called_as(going, of) == said


class _Params(BaseModel):
    rounds: int = 3
    strict: bool = False
    note: str | None = None
    tags: list[str] = Field(default_factory=list)


def test_setting_says_nothing_of_no_config() -> None:
    assert flowsetup.setting(None) == []


def test_setting_says_nothing_of_defaults() -> None:
    assert flowsetup.setting(_Params()) == []


def test_setting_says_each_changed_setting_in_declared_order() -> None:
    config = _Params(tags=["a"], rounds=5, strict=True)

    lines = [line.split(maxsplit=1) for line in flowsetup.setting(config)]

    assert lines == [["rounds", "5"], ["strict", "on"], ["tags", "['a']"]]


def test_setting_lines_values_up_in_one_column() -> None:
    lines = flowsetup.setting(_Params(rounds=1, note="x"))

    assert len({line.index(line.split()[1]) for line in lines}) == 1


def test_setting_says_a_switch_turned_off_as_off() -> None:
    class On(BaseModel):
        loud: bool = True

    assert [line.split() for line in flowsetup.setting(On(loud=False))] == [
        ["loud", "off"]
    ]


@pytest.fixture
def priced(monkeypatch: pytest.MonkeyPatch) -> None:
    """Money said as the number it is, so a line reads without knowing how prices are."""

    def money(dollars: float) -> str:
        return f"${dollars}"

    monkeypatch.setattr(flowsetup, "money", money)


@pytest.mark.usefixtures("priced")
@pytest.mark.parametrize(
    ("budget", "said"),
    [
        (Budget(cost=math.inf), "no limit"),
        (Budget(cost=2.5), "$2.5"),
        (Budget(output_tokens=500), "500 out"),
        (Budget(duration=datetime.timedelta(hours=1, minutes=30)), "1h30m"),
        (Budget(duration=datetime.timedelta(days=12)), "12d"),
        (Budget(duration=datetime.timedelta(seconds=1.5)), "1.5s"),
        (Budget(duration=datetime.timedelta(0)), "0s"),
        (Budget(duration=datetime.timedelta(minutes=1, seconds=5)), "1m5s"),
        (
            Budget(duration=datetime.timedelta(seconds=90), output_tokens=10, cost=1),
            "1m30s, 10 out, $1.0",
        ),
        (Budget(cost=3, graceful=False), "$3.0, cut off at once"),
        (
            Budget(output_tokens=10, cost=3, graceful=Graceful(cost=False)),
            "10 out, $3.0 cut off at once",
        ),
    ],
)
def test_spent_says_each_cap_shortest_first(budget: Budget, said: str) -> None:
    assert flowsetup.spent(budget) == said


def test_chosen_defaults_to_no_envs_params_budget_or_profiling() -> None:
    chosen = flowsetup.Chosen("ralph_loop", {"coder": Runs("claude/opus:high")})

    assert (
        chosen.envs,
        chosen.params,
        chosen.budget,
        chosen.profile_flow,
        chosen.profile_environment,
    ) == ({}, None, None, False, False)


def test_held_defaults_to_holding_nothing() -> None:
    assert agents.Held() == agents.Held(0, reading=False, unread=False, working=False)


def test_the_exit_answers_are_apart() -> None:
    assert len({questions.STOPS, questions.DETACHES, questions.STAYS}) == 3
