"""`hmz.tui.pick`: what a flow declares, how it was set up, and where its places are."""

from __future__ import annotations

import datetime
import enum
import html
import math
import re
from typing import TYPE_CHECKING, Any, Literal, cast
from unittest import mock

import pydantic
import pytest
from pydantic import BaseModel
from pydantic.json_schema import GenerateJsonSchema

import hmz.tui._internal.model as _hmz_model
from hmz.tui._internal.model import SpecError
from hmz.tui._internal.model.budget import Budget, Graceful
from hmz.tui._internal.model.flows import AgentRole, EnvRole
from hmz.tui._internal.rpc import RpcError
from hmz.tui.pick import flowsetup, placing

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping


class _Params(BaseModel):
    rounds: int = 3
    goal: str = ""


class _Authored(GenerateJsonSchema):
    """A schema as the daemon answers one: a field titled only where the flow titled it."""

    def field_title_should_be_set(self, schema: Any) -> bool:
        return False


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema(schema_generator=_Authored)


def _agent(name: str, *, auto: bool = False) -> dict[str, Any]:
    return {"name": name, "required": True, "auto": auto, "harness": "", "clis": []}


def _env(name: str, *, auto: bool = False) -> dict[str, Any]:
    return {"name": name, "required": True, "auto": auto, "cpu": 2, "pool": False}


#: What `flows.get` answers of each flow there is: `talk` only somebody at the prompt.
_DECLARED: dict[str, dict[str, Any]] = {
    "loop": {
        "name": "loop",
        "resumable": True,
        "agents": [_agent("coder"), _agent("you", auto=True), _agent("reviewer")],
        "envs": [_env("box"), _env("here", auto=True)],
        "params": _schema(_Params),
        "remembered": {},
    },
    "talk": {
        "name": "talk",
        "agents": [_agent("you", auto=True)],
        "params": {"properties": {}, "type": "object"},
        "remembered": {},
    },
}


class _Daemon:
    """This machine's daemon, answering `flows.get` out of `_DECLARED` and each call kept."""

    def __init__(self) -> None:
        self.declared = {name: dict(said) for name, said in _DECLARED.items()}
        self.refusal = ""
        self.asked: list[str] = []

    def call(self, method: str, params: dict[str, Any], **_: object) -> Any:
        if method == "flows.params":
            # The flow's own class refuses a message without a commit.
            given = dict(params["params"])
            if given.get("message") and not given.get("commit"):
                raise RpcError(400, "Value error, a message needs commit=true")
            return {"params": given}
        assert method == "flows.get"
        name = str(params["name"])
        self.asked.append(name)
        if self.refusal:
            raise RpcError(404, f"{name} cannot be set up: {self.refusal}")
        if name not in self.declared:
            raise RpcError(404, f"{name} is not a flow on offer here.")
        return self.declared[name]

    def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def daemon() -> Iterator[_Daemon]:
    """Two flows that load, `talk` only somebody at the prompt; any other is not on offer."""
    held = _Daemon()
    flowsetup.forget_declared()
    with (
        mock.patch("hmz.tui._internal.reach.local.start"),
        mock.patch("hmz.tui._internal.where.at"),
        mock.patch("hmz.tui._internal.reach.link.dialed", return_value=(held, None)),
    ):
        yield held
    flowsetup.forget_declared()


def test_declared_of_splits_who_is_chosen_from_who_is_here() -> None:
    declared = flowsetup.declared_of("loop")

    assert declared is not None
    assert declared.agents == (
        AgentRole("coder", harness="", clis=()),
        AgentRole("reviewer", harness="", clis=()),
    )
    assert declared.envs == (EnvRole("box", cpu=2),)
    assert declared.resumable
    assert declared.outworlders == ("you",)
    assert declared.roles == ("coder", "reviewer")
    assert declared.places == ("box",)
    # Nobody has to place it, and a run that was given a place for it goes on there.
    assert declared.own == ("here",)
    assert list(declared.params.model_fields) == ["rounds", "goal"]


def test_declared_of_a_flow_of_only_somebody_at_the_prompt_chooses_no_agent() -> None:
    declared = flowsetup.declared_of("talk")

    assert declared is not None
    assert declared.roles == ()
    assert declared.outworlders == ("you",)


def test_declared_of_a_flow_that_will_not_load_is_none() -> None:
    assert flowsetup.declared_of("missing") is None


def test_a_flow_is_asked_of_the_daemon_once_until_it_is_let_go_of(
    daemon: _Daemon,
) -> None:
    flowsetup.declared_of("loop")
    flowsetup.params_model("loop")
    assert daemon.asked == ["loop"]

    flowsetup.forget_declared("loop")
    flowsetup.declared_of("loop")
    assert daemon.asked == ["loop", "loop"]


def test_a_daemon_not_reached_is_asked_again() -> None:
    with mock.patch(
        "hmz.tui._internal.reach.link.dialed", side_effect=OSError("not up")
    ):
        assert flowsetup.declared_of("loop") is None
    assert flowsetup.declared_of("loop") is not None


@pytest.mark.parametrize(("flow", "fields"), [("talk", None), ("gone", None)])
def test_params_model_is_none_for_no_fields_or_no_flow(
    flow: str, fields: list[str] | None
) -> None:
    assert flowsetup.params_model(flow) is fields


def test_params_model_is_one_model_however_often_it_is_asked() -> None:
    model = flowsetup.params_model("loop")

    flowsetup.forget_declared()
    assert model is not None
    assert flowsetup.params_model("loop") is model


def test_params_of_reads_what_was_kept_through_the_flows_model() -> None:
    taken = flowsetup.params_of("loop", {"rounds": "7"})

    assert taken is not None
    assert taken.model_dump() == {"rounds": 7, "goal": ""}


@pytest.mark.parametrize(
    ("flow", "kept"),
    [
        ("loop", {}),
        ("loop", {"rounds": "many"}),
        ("talk", {"rounds": 1}),
        ("gone", {"rounds": 1}),
    ],
)
def test_params_of_is_none_where_nothing_kept_still_reads(
    flow: str, kept: dict[str, Any]
) -> None:
    assert flowsetup.params_of(flow, kept) is None


def test_why_not_says_nothing_of_a_flow_that_loads() -> None:
    assert flowsetup.why_not("loop") == ""


@pytest.mark.parametrize(
    ("refused", "said"),
    [
        ("  no module named foo\nTraceback more", "no module named foo"),
        ("KeyError: 'x'", "KeyError: 'x'"),
    ],
)
def test_why_not_says_the_first_line_of_what_the_daemon_refused_it_with(
    daemon: _Daemon, refused: str, said: str
) -> None:
    daemon.refusal = refused

    assert flowsetup.why_not("loop") == said


def test_why_not_a_flow_not_on_offer_says_so() -> None:
    assert flowsetup.why_not("gone") == "gone is not a flow on offer here."


def test_placed_says_nothing_of_a_spec_that_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    given: list[tuple[str, str, dict[str, Any]]] = []

    def rpc(daemon: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
        given.append((daemon, method, params))
        return {"envs": []}

    monkeypatch.setattr(placing, "_rpc", rpc)

    assert placing.placed("box", "ssh:dev:~/w") == ""
    assert len(given) == 1
    assert given[0][:2] == ("local", "flows.parse")
    assert given[0][2]["envs"] == ["box=ssh:dev:~/w"]


def test_placed_says_why_a_spec_does_not_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(daemon: str, method: str, params: dict[str, Any]) -> None:
        del daemon, method
        raise OSError(f"cannot read {params['envs'][0]}")

    monkeypatch.setattr(placing, "_rpc", refuse)

    assert placing.placed("box", "nowhere") == "cannot read box=nowhere"


@pytest.fixture
def durations(monkeypatch: pytest.MonkeyPatch) -> None:
    """Durations read as a number of minutes, and nothing else as one."""

    def parse(text: str) -> datetime.timedelta:
        if not text.strip().isdigit():
            raise SpecError(f"not a duration: {text}")
        return datetime.timedelta(minutes=int(text))

    monkeypatch.setattr(_hmz_model, "parse_duration", parse)


@pytest.mark.usefixtures("durations")
def test_budgeted_answers_with_the_budget_it_was_set_to() -> None:
    asked = flowsetup.Budgeted(
        duration=" 90 ",
        cost=1.5,
        output_tokens=0,
        graceful_duration=False,
        graceful_cost=False,
        graceful_output_tokens=False,
    )

    assert asked.duration == "90"
    assert asked.budget() == Budget(
        duration=datetime.timedelta(minutes=90), cost=1.5, graceful=False
    )


def test_budgeted_answers_with_each_limit_graceful_on_its_own() -> None:
    asked = flowsetup.Budgeted(cost=1.5, graceful_cost=False)

    assert asked.budget() == Budget(cost=1.5, graceful=Graceful(cost=False))


@pytest.mark.usefixtures("durations")
@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"duration": "   "},
        {"duration": "soon"},
        {"cost": -1},
        {"output_tokens": -5},
    ],
)
def test_budgeted_refuses_a_budget_that_limits_nothing_or_misreads(
    fields: dict[str, Any],
) -> None:
    with pytest.raises(pydantic.ValidationError):
        flowsetup.Budgeted(**fields)


@pytest.mark.parametrize(
    ("budget", "shown"),
    [
        (
            Budget(
                duration=datetime.timedelta(hours=2), output_tokens=9, graceful=False
            ),
            ("2h", 0.0, 9, (False, False, False)),
        ),
        (
            Budget(cost=1, graceful=Graceful(output_tokens=False)),
            ("", 1.0, 0, (True, True, False)),
        ),
        (Budget(cost=math.inf), ("", 0.0, 0, (True, True, True))),
        (Budget(cost=0), ("", 0.0, 0, (True, True, True))),
        (Budget(cost=4.25), ("", 4.25, 0, (True, True, True))),
    ],
)
def test_budgeted_of_shows_a_budget_without_checking_it(
    budget: Budget, shown: tuple[str, float, int, tuple[bool, bool, bool]]
) -> None:
    sheet = flowsetup.Budgeted.of(budget)

    graces = (
        sheet.graceful_duration,
        sheet.graceful_cost,
        sheet.graceful_output_tokens,
    )
    assert (sheet.duration, sheet.cost, sheet.output_tokens, graces) == shown


class _Titled(BaseModel):
    rounds: int = pydantic.Field(
        default=3, title="Review rounds", description="how many"
    )
    goal: str = ""


async def test_a_param_is_named_by_its_title_and_by_its_key_without_one() -> None:
    from textual.app import App
    from textual.widgets import OptionList

    form = flowsetup.Configures("loop", _Titled, None)

    class _Host(App[None]):
        def on_mount(self) -> None:
            self.push_screen(form)

    host = _Host()
    async with host.run_test() as pilot:
        await pilot.pause()
        listing = form.query_one("#choices", OptionList)
        rows = [
            str(listing.get_option_at_index(at).prompt)
            for at in range(listing.option_count)
        ]
    titled = next(row for row in rows if "Review rounds" in row)
    assert "rounds" not in titled.replace("Review rounds", "")
    assert "how many" in titled
    assert any("goal" in row for row in rows)


class _Colour(enum.Enum):
    red = "red"
    blue = "blue"


class _Inner(BaseModel):
    depth: int = 1


class _Shaped(BaseModel):
    level: Literal[1, 2] = 1
    colour: _Colour = _Colour.red
    tags: list[str] = ["a", "b"]
    pair: tuple[int, int] = (1, 2)
    seen: set[str] = {"a"}
    weights: dict[str, int] = {"a": 1}
    inner: _Inner = _Inner()


async def _set(typed: dict[str, str], model: type[BaseModel] = _Shaped) -> list[Any]:
    """What **Set** answers a sheet of `model` with once `typed` is written over it."""
    from textual.app import App

    form = flowsetup.Configures("loop", model, None)
    answered: list[Any] = []

    class _Host(App[None]):
        def on_mount(self) -> None:
            self.push_screen(form, answered.append)

    async with _Host().run_test() as pilot:
        await pilot.pause()
        form.put_back({**cast("dict[str, str]", form.held()), **typed})
        form.applied()
        await pilot.pause()
    return answered


async def test_set_takes_the_defaults_of_a_flow_as_the_sheet_shows_them() -> None:
    assert await _set({}) == [_Shaped()]


async def test_set_reads_what_is_typed_as_json_where_the_field_refuses_the_text() -> (
    None
):
    assert await _set({"tags": '["c"]', "weights": '{"b": 2}', "level": "2"}) == [
        _Shaped(level=2, tags=["c"], weights={"b": 2})
    ]


async def test_set_still_refuses_what_neither_reading_gives_the_model() -> None:
    assert await _set({"tags": "nope"}) == []


@pytest.mark.parametrize(
    "typed",
    [
        {},
        {"tags": '["c"]', "weights": '{"b": 2}', "level": "2"},
        {"colour": "blue", "pair": "[3, 4]", "seen": '["x"]', "inner": '{"depth": 5}'},
    ],
)
async def test_a_sheet_of_the_schema_the_daemon_answers_takes_what_the_flows_own_does(
    daemon: _Daemon, typed: dict[str, str]
) -> None:
    daemon.declared["shaped"] = {"name": "shaped", "params": _schema(_Shaped)}
    model = flowsetup.params_model("shaped")
    assert model is not None

    (own,) = await _set(typed)
    (read,) = await _set(typed, model)

    assert read.model_dump(mode="json") == own.model_dump(mode="json")


@pytest.mark.parametrize("typed", [{"tags": "nope"}, {"level": "3"}, {"pair": "[1]"}])
async def test_a_sheet_of_the_schema_the_daemon_answers_refuses_what_the_flow_would(
    daemon: _Daemon, typed: dict[str, str]
) -> None:
    daemon.declared["shaped"] = {"name": "shaped", "params": _schema(_Shaped)}
    model = flowsetup.params_model("shaped")
    assert model is not None

    assert await _set(typed) == []
    assert await _set(typed, model) == []


class _Capped(BaseModel):
    cost: float | None = None
    tokens: int | None = None
    goal: str = "ship"


@pytest.mark.parametrize(
    ("typed", "taken"),
    [
        ({}, _Capped()),
        ({"cost": "1.5"}, _Capped(cost=1.5)),
        ({"tokens": " ", "goal": ""}, _Capped(goal="")),
    ],
)
async def test_a_param_left_blank_that_is_unset_by_default_stays_unset(
    typed: dict[str, str], taken: _Capped
) -> None:
    from textual.app import App

    form = flowsetup.Configures("loop", _Capped, None)
    answers: list[BaseModel | None] = []

    class _Host(App[None]):
        def on_mount(self) -> None:
            self.push_screen(form, answers.append)

    host = _Host()
    async with host.run_test() as pilot:
        await pilot.pause()
        for row, text in typed.items():
            form.dropped(row, text)
        form.applied()
        await pilot.pause()
    assert answers == [taken]


async def test_what_the_flow_itself_refuses_is_said_on_the_sheet_and_answers_nothing() -> (
    None
):
    from textual.app import App

    asked: list[Mapping[str, Any]] = []

    def checks(params: Mapping[str, Any]) -> str:
        asked.append(params)
        return "Value error, a message needs commit=true" if params["cost"] else ""

    form = flowsetup.Configures("loop", _Capped, None, checks=checks)
    answers: list[BaseModel | None] = []

    class _Host(App[None]):
        def on_mount(self) -> None:
            self.push_screen(form, answers.append)

    host = _Host()
    async with host.run_test() as pilot:
        await pilot.pause()
        form.dropped("cost", "1.5")
        form.applied()
        await pilot.pause()
        assert answers == []
        cells = re.findall(r"<text[^>]*>([^<]*)</text>", host.export_screenshot())
        drawn = html.unescape("".join(cells)).replace("\xa0", " ")
        assert "a message needs commit=true" in drawn
        form.dropped("cost", "")
        form.applied()
        await pilot.pause()
    assert answers == [_Capped()]
    assert asked[0]["cost"] == 1.5


def test_params_are_refused_in_the_words_the_daemon_refused_them_with() -> None:
    refused = flowsetup.params_refused("loop", {"message": "Add it"})

    assert refused == "Value error, a message needs commit=true"
    assert flowsetup.params_refused("loop", {"message": "Add it", "commit": True}) == ""
