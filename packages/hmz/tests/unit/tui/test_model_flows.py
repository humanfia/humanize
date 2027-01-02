"""`hmz.model.flows`: what a flow declares, read off the daemon's answer to `flows.get`."""

from __future__ import annotations

import datetime
import enum
from pathlib import Path
from typing import Any, Literal

import pydantic
import pytest
from pydantic.json_schema import GenerateJsonSchema

from hmz.tui.model.flows import AgentRole, Declaration, EnvRole, params_model


class _Authored(GenerateJsonSchema):
    """A schema as the daemon answers one: a field titled only where the flow titled it."""

    def field_title_should_be_set(self, schema: Any) -> bool:
        return False


class _Mode(enum.Enum):
    fast = "fast"
    slow = "slow"


class _Inner(pydantic.BaseModel):
    depth: int = 1


class _Params(pydantic.BaseModel):
    """What the loop takes."""

    rounds: int = pydantic.Field(
        3, ge=1, le=9, description="how many", json_schema_extra={"section": "Loop"}
    )
    mode: Literal["a", "b"] = "a"
    speed: _Mode = _Mode.fast
    on: bool = True
    tags: list[str] = []
    maybe: int | None = None
    lasts: datetime.timedelta = datetime.timedelta(hours=1)
    where: Path = Path("/w")
    name: str = pydantic.Field("x", title="The name", min_length=1, pattern="^[a-z]+$")
    inner: _Inner = _Inner()
    goal: str


def _model() -> type[pydantic.BaseModel]:
    return params_model(_Params.model_json_schema(schema_generator=_Authored))


def test_a_declaration_is_read_off_the_answer() -> None:
    said = Declaration.read(
        {
            "name": "loop",
            "ref": "loop:loop",
            "description": "Loops.",
            "resumable": True,
            "resumes": False,
            "agents": [
                {"name": "coder", "required": True, "auto": False, "harness": "claude"},
                {"name": "you", "required": False, "auto": True, "clis": ["x"]},
            ],
            "envs": [
                {
                    "name": "box",
                    "required": True,
                    "auto": False,
                    "cpu": 4,
                    "gpu": 1,
                    "gpu_memory": 2048,
                    "capabilities": ["FilesEnvMixin", "ShellEnvMixin"],
                },
                {"name": "pool", "required": False, "pool": True, "memory": 1024},
            ],
            "params": {"type": "object", "properties": {}},
            "remembered": {"budget": {"cost": 1}},
        }
    )

    assert said == Declaration(
        name="loop",
        ref="loop:loop",
        description="Loops.",
        resumable=True,
        resumes=False,
        agents=(
            AgentRole("coder", harness="claude"),
            AgentRole("you", required=False, auto=True, clis=("x",)),
        ),
        envs=(
            EnvRole(
                "box",
                cpu=4,
                gpu=1,
                gpu_memory=2048,
                capabilities=("FilesEnvMixin", "ShellEnvMixin"),
            ),
            EnvRole("pool", required=False, memory=1024, pool=True),
        ),
        params={"type": "object", "properties": {}},
        remembered={"budget": {"cost": 1}},
    )


def test_an_answer_leaving_things_out_is_read_at_their_defaults() -> None:
    assert Declaration.read({"name": "bare"}) == Declaration(
        "bare", params={}, remembered={}, loaded=False
    )


def test_a_flow_is_loaded_once_its_roles_are_answered_and_not_before() -> None:
    """What its hmz.toml says is told apart from what its code declared."""
    told = Declaration.read(
        {
            "name": "bare",
            "entries": [{"key": "main", "name": "bare", "description": "Bare."}],
            "agents": None,
            "envs": None,
            "params": None,
        }
    )
    loaded = Declaration.read(
        {
            "name": "bare",
            "agents": [],
            "envs": [],
            "params": {},
            "fetched": [{"repository": "git.test/team/flows", "commit": "c0ffee"}],
        }
    )

    assert not told.loaded
    assert told.entries == (("main", "bare", "Bare."),)
    assert loaded.loaded
    assert loaded.fetched[0]["commit"] == "c0ffee"


def test_the_params_are_the_fields_the_flow_declares_in_its_order() -> None:
    model = _model()

    assert list(model.model_fields) == [
        "rounds",
        "mode",
        "speed",
        "on",
        "tags",
        "maybe",
        "lasts",
        "where",
        "name",
        "inner",
        "goal",
    ]


def test_a_field_keeps_its_title_description_section_and_default() -> None:
    fields = _model().model_fields

    assert fields["rounds"].title is None
    assert fields["rounds"].description == "how many"
    assert fields["rounds"].json_schema_extra == {"section": "Loop"}
    assert fields["name"].title == "The name"
    assert fields["goal"].is_required()
    assert fields["lasts"].get_default() == datetime.timedelta(hours=1)
    assert fields["where"].get_default() == Path("/w")


def test_a_choice_of_a_few_is_a_literal_and_a_switch_a_bool() -> None:
    fields = _model().model_fields

    assert fields["mode"].annotation == Literal["a", "b"]
    assert fields["speed"].annotation == Literal["fast", "slow"]
    assert fields["on"].annotation is bool


def test_the_model_takes_what_the_flows_own_takes() -> None:
    given = {"goal": "g", "rounds": "5", "tags": ["t"], "inner": {"depth": 2}}

    taken = _model().model_validate(given)

    assert taken.model_dump(mode="json") == _Params.model_validate(given).model_dump(
        mode="json"
    )


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"goal": "g", "rounds": 10},
        {"goal": "g", "rounds": 0},
        {"goal": "g", "mode": "c"},
        {"goal": "g", "speed": "medium"},
        {"goal": "g", "name": ""},
        {"goal": "g", "name": "X1"},
        {"goal": "g", "maybe": "many"},
        {"goal": "g", "inner": {"depth": "deep"}},
    ],
)
def test_the_model_refuses_what_the_flows_own_refuses(given: dict[str, Any]) -> None:
    with pytest.raises(pydantic.ValidationError):
        _Params.model_validate(given)
    with pytest.raises(pydantic.ValidationError):
        _model().model_validate(given)


def test_the_same_schema_is_the_same_model() -> None:
    assert _model() is _model()


def test_a_flow_taking_nothing_is_a_model_of_no_fields() -> None:
    assert params_model({"type": "object", "properties": {}}).model_fields == {}
    assert params_model({}).model_fields == {}


class _Made(pydantic.BaseModel):
    items: list[str] = pydantic.Field(default_factory=list)
    weights: dict[str, int] = pydantic.Field(default_factory=dict)
    inner: _Inner = pydantic.Field(default_factory=_Inner)
    note: str | None = pydantic.Field(default_factory=lambda: None)


def test_a_default_made_by_a_factory_is_made_empty_of_its_kind() -> None:
    model = params_model(_Made.model_json_schema(schema_generator=_Authored))

    assert model().model_dump(mode="json") == _Made().model_dump(mode="json")


def test_agent_role_multiple_defaults_false_and_reads_from_answer() -> None:
    said = Declaration.read(
        {
            "name": "chase",
            "agents": [
                {"name": "lead", "required": True, "auto": False},
                {"name": "chasers", "required": True, "auto": False, "multiple": True},
            ],
        }
    )

    assert said.agents == (
        AgentRole("lead", multiple=False),
        AgentRole("chasers", multiple=True),
    )
    assert AgentRole("plain").multiple is False
