"""`hmz.flows._internal.reflective`: a flow's own tools, told of, called, and run as programs."""

from __future__ import annotations

import enum
import json
from typing import Any, Literal, NoReturn

import pytest
from pydantic import BaseModel, Field

from hmz.flows._internal.reflective import ReflectiveCommand, ReflectiveTool


class Colour(enum.Enum):
    RED = "red"
    BLUE = "blue"


class File(BaseModel):
    title: str = Field(description="what the ticket says, 100% of it")
    points: int = Field(3, description="how big it is")
    urgent: bool = False
    tags: list[str] = Field(default_factory=list)
    kind: Literal["bug", "feature"] = "bug"
    colour: Colour = Colour.RED
    owner: str | None = None


def _filed(ticket: File) -> File:
    return ticket


def _tix(*more: ReflectiveCommand) -> ReflectiveTool:
    return ReflectiveTool(
        "tix",
        "Track tickets.",
        mode="cli",
        commands=(ReflectiveCommand("file", "File one.", _filed, File), *more),
    )


def test_help_lists_what_it_is_for_and_every_command() -> None:
    code, out, err = _tix(ReflectiveCommand("list", "List them.", lambda: None)).run(
        ["--help"]
    )
    assert (code, err) == (0, "")
    assert out.startswith("usage: tix ")
    assert "Track tickets." in out
    assert "File one." in out
    assert "List them." in out


def test_a_commands_help_has_a_flag_for_every_field() -> None:
    code, out, _ = _tix().run(["file", "--help"])
    assert code == 0
    assert "usage: tix file" in out
    assert "--title TITLE" in out
    assert "what the ticket says, 100% of it" in out
    assert "how big it is (default: 3)" in out
    assert "--urgent, --no-urgent" in out
    assert "--tags [TAGS ...]" in out
    assert "{bug,feature}" in out
    assert "{red,blue}" in out
    assert "(default: red)" in out


def test_every_field_is_typed_as_words_and_made_into_the_model() -> None:
    code, out, err = _tix().run(
        [
            "file",
            "--title",
            "red build",
            "--points",
            "5",
            "--urgent",
            "--tags",
            "ci",
            "flaky",
            "--kind",
            "feature",
            "--colour",
            "blue",
            "--owner",
            "ann",
        ]
    )
    assert (code, err) == (0, "")
    assert json.loads(out) == {
        "title": "red build",
        "points": 5,
        "urgent": True,
        "tags": ["ci", "flaky"],
        "kind": "feature",
        "colour": "blue",
        "owner": "ann",
    }


def test_what_is_left_out_is_the_models_default() -> None:
    code, out, _ = _tix().run(["file", "--title", "x"])
    assert code == 0
    assert json.loads(out)["points"] == 3
    assert json.loads(out)["tags"] == []


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        ([], "the following arguments are required: COMMAND"),
        (["nope"], "invalid choice: 'nope'"),
        (["file"], "the following arguments are required: --title"),
        (["file", "--title", "x", "--kind", "chore"], "invalid choice: 'chore'"),
        (["file", "--title", "x", "--points", "many"], "--points: Input should be"),
        (["file", "--title", "x", "--bogus"], "unrecognized arguments: --bogus"),
    ],
)
def test_a_line_it_will_not_take_is_a_usage_error(argv: list[str], said: str) -> None:
    code, out, err = _tix().run(argv)
    assert (code, out) == (2, "")
    assert err.startswith("usage: tix")
    assert said in err


@pytest.mark.parametrize(
    ("answers", "printed"),
    [
        ("done", "done\n"),
        ("done\n", "done\n"),
        ("", ""),
        (None, ""),
        ({"n": 1}, '{\n  "n": 1\n}\n'),
        (File(title="t", points=3), None),
    ],
)
def test_what_the_function_answers_is_what_is_printed(
    answers: object, printed: str | None
) -> None:
    cli = ReflectiveTool(
        "one",
        "One.",
        mode="cli",
        commands=(ReflectiveCommand("go", "Go.", lambda: answers),),
    )
    code, out, err = cli.run(["go"])
    assert (code, err) == (0, "")
    if printed is None:
        assert json.loads(out)["title"] == "t"
    else:
        assert out == printed


def test_a_function_leaving_with_a_status_exits_with_it() -> None:
    def leaves(code: object) -> None:
        raise SystemExit(code)

    cli = ReflectiveTool(
        "one",
        "One.",
        mode="cli",
        commands=(
            ReflectiveCommand("four", "4.", lambda: leaves(4)),
            ReflectiveCommand("none", "0.", lambda: leaves(None)),
            ReflectiveCommand("said", "1.", lambda: leaves("out of tickets")),
        ),
    )
    assert cli.run(["four"]) == (4, "", "")
    assert cli.run(["none"]) == (0, "", "")
    assert cli.run(["said"]) == (1, "", "out of tickets\n")


def test_a_function_that_raises_is_a_program_that_failed() -> None:
    cli = ReflectiveTool(
        "one",
        "One.",
        mode="cli",
        commands=(ReflectiveCommand("go", "Go.", lambda: 1 / 0),),
    )
    assert cli.run(["go"]) == (1, "", "one: ZeroDivisionError: division by zero\n")


@pytest.mark.parametrize("name", ["", "a/b", "-x", ".x", "a b"])
def test_a_name_no_shell_could_run_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="not a name"):
        ReflectiveTool(
            name,
            "No.",
            mode="cli",
            commands=(ReflectiveCommand("go", "Go.", lambda: None),),
        )


def test_a_command_line_needs_commands_each_named_once() -> None:
    with pytest.raises(ValueError, match="exactly one of them"):
        ReflectiveTool("one", "One.", mode="cli", commands=())
    with pytest.raises(ValueError, match="twice"):
        ReflectiveTool(
            "one",
            "One.",
            mode="cli",
            commands=(
                ReflectiveCommand("go", "a", print),
                ReflectiveCommand("go", "b", print),
            ),
        )


def test_a_program_of_one_command_takes_its_flags_with_no_command_named() -> None:
    cli = ReflectiveTool("file-it", "Files one.", _filed, File, mode="cli")

    code, out, err = cli.run(["--help"])
    assert (code, err) == (0, "")
    assert out.startswith("usage: file-it ")
    assert "Files one." in out
    assert "--title TITLE" in out
    code, out, err = cli.run(["--title", "red", "--urgent"])
    assert (code, err) == (0, "")
    assert json.loads(out)["urgent"] is True
    code, out, err = cli.run([])
    assert (code, out) == (2, "")
    assert "--title" in err


def test_a_program_of_one_command_may_take_nothing() -> None:
    cli = ReflectiveTool("hi", "Says hi.", lambda: "hi", mode="cli")

    assert cli.run([]) == (0, "hi\n", "")
    assert cli.run(["extra"])[0] == 2


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ({"mode": "cli"}, "exactly one of them"),
        (
            {
                "call": print,
                "mode": "cli",
                "commands": (ReflectiveCommand("go", "Go.", print),),
            },
            "exactly one of them",
        ),
        (
            {
                "takes": File,
                "mode": "cli",
                "commands": (ReflectiveCommand("go", "Go.", print),),
            },
            "takes is a call's",
        ),
        ({}, "an mcp-mode tool needs a call"),
        (
            {"call": print, "commands": (ReflectiveCommand("go", "Go.", print),)},
            "an mcp-mode tool has no commands",
        ),
        ({"call": print, "mode": "shell"}, "'mcp' or 'cli'"),
        (
            # The commands where a command line once took them, third.
            {"call": (ReflectiveCommand("go", "Go.", print),)},
            r"call is not callable; .*mode='cli', commands=",
        ),
    ],
)
def test_a_tool_whose_parts_disagree_with_its_mode_is_refused(
    given: dict[str, object], says: str
) -> None:
    with pytest.raises(ValueError, match=says):
        ReflectiveTool("one", "One.", **given)  # pyright: ignore[reportArgumentType]


def test_each_mode_answers_only_what_it_is_reached_by() -> None:
    tool = ReflectiveTool("one", "One.", print)
    cli = ReflectiveTool("one", "One.", print, mode="cli")

    assert tool.mode == "mcp"
    assert tool.schema() == {"type": "object", "properties": {}}
    with pytest.raises(ValueError, match="mcp-mode tool, which no agent runs"):
        tool.run([])
    with pytest.raises(ValueError, match="cli-mode tool, which has flags"):
        cli.schema()
    with pytest.raises(ValueError, match="program of commands"):
        _tix().called({})


class Size(enum.Enum):
    SMALL = 1
    LARGE = 2


class Sized(BaseModel):
    n: Literal[1, 2]
    size: Size = Size.SMALL
    from_: str = Field("here", alias="from")


def _sized(one: Sized) -> Sized:
    return one


def test_choices_that_are_not_words_and_aliased_fields_are_taken_as_typed() -> None:
    cli = ReflectiveTool(
        "one",
        "One.",
        mode="cli",
        commands=(ReflectiveCommand("go", "Go.", _sized, Sized),),
    )
    code, out, err = cli.run(["go", "--n", "2", "--size", "2", "--from-", "there"])
    assert (code, err) == (0, "")
    assert json.loads(out) == {"n": 2, "size": 2, "from_": "there"}
    code, _, err = cli.run(["go", "--n", "3"])
    assert code == 2
    assert "invalid choice: '3'" in err


def _noop() -> None:
    return None


def _twice(ticket: File) -> str:
    return ticket.title * 2


def _data() -> dict[str, Any]:
    return {"a": [1, 2]}


def _broken() -> NoReturn:
    raise KeyError("task")


def test_schema_of_a_tool_that_takes_nothing() -> None:
    tool = ReflectiveTool(name="noop", about="does nothing", call=_noop)
    assert tool.schema() == {"type": "object", "properties": {}}


def test_schema_of_a_tool_is_its_models() -> None:
    tool = ReflectiveTool(name="twice", about="says it twice", call=_twice, takes=File)
    assert tool.schema() == File.model_json_schema()


@pytest.mark.parametrize(
    ("tool", "given", "said"),
    [
        (ReflectiveTool(name="noop", about="does nothing", call=_noop), {}, "done"),
        (
            ReflectiveTool(
                name="twice", about="says it twice", call=_twice, takes=File
            ),
            {"title": "ab"},
            "abab",
        ),
        (
            ReflectiveTool(name="data", about="answers data", call=_data),
            {},
            '{"a": [1, 2]}',
        ),
    ],
)
def test_called_says_what_the_callback_answered(
    tool: ReflectiveTool, given: dict[str, Any], said: str
) -> None:
    assert tool.called(given) == said


def test_called_lets_the_callbacks_failure_through() -> None:
    with pytest.raises(KeyError):
        ReflectiveTool(name="broken", about="fails", call=_broken).called({})
