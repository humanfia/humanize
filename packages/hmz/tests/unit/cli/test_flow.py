"""`hmz flow`: a catalogue listed, one flow shown, the backends, and an epic checked and set up."""

from __future__ import annotations

import json
from types import SimpleNamespace as Said
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.cli import main, tree

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> mock.Mock:
    """The client the command reaches, asked from a directory."""
    held = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=held))
    monkeypatch.chdir(tmp_path)
    return held


@pytest.fixture
def flows(client: mock.Mock) -> mock.Mock:
    """The flows family of the client the command reaches."""
    return client.flows


@pytest.fixture
def specs(monkeypatch: pytest.MonkeyPatch) -> Said:
    """What reads `-p`, stood in: the params as given, and a budget of one limit."""
    budget = mock.Mock()
    budget.model_dump_json.return_value = '{"cost": 5.0}'
    read = Said(
        params=mock.Mock(return_value={"rounds": "4"}),
        budget=mock.Mock(return_value=budget),
    )
    monkeypatch.setattr("hmz.sdk._internal.model.budget.parse_params", read.params)
    monkeypatch.setattr("hmz.sdk._internal.model.budget.parse_budget", read.budget)
    return read


#: A flow named by its id, as the public catalogue lists it.
RALPH = "github.com/humanfia/basic-flows/ralph_loop"


def _role(name: str, **said: Any) -> Said:
    held: dict[str, Any] = {
        "required": True,
        "auto": False,
        "harness": "",
        "permission": {"preset": "workspace-write", "network": False, "granular": []},
        "skills": (),
        "clis": ("claude", "codex"),
    }
    return Said(name=name, **(held | said))


def _env(name: str, **said: Any) -> Said:
    held: dict[str, Any] = {
        "required": True,
        "auto": False,
        "cpu": None,
        "memory": None,
        "gpu": None,
        "image": None,
        "driver": "",
        "pool": False,
    }
    return Said(name=name, **(held | said))


def _declared(**said: Any) -> Said:
    held: dict[str, Any] = {
        "name": "tells",
        "ref": "tells:tells",
        "description": "Tells a story.",
        "resumable": False,
        "agents": (),
        "envs": (),
        "params": {},
        "remembered": {},
        "entries": (),
        "unknown": False,
        "answer": {"name": "tells"},
    }
    return Said(**(held | said))


def test_the_flows_of_the_public_catalogue_are_listed_by_id_and_description(
    client: mock.Mock, flows: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """`hmz flow list [CATALOG]` lists what catalog.list answers, nothing else."""
    answer = {"catalog": "github.com/humanfia/flowverse", "flows": [], "skipped": []}
    client.catalog.list.return_value = Said(
        catalog="github.com/humanfia/flowverse",
        flows=(
            Said(id=RALPH, description="Loops.", versions=("v1.1.0", "v1.0.0")),
            Said(id="git.test/team/flows//review", description="Reviews.", versions=()),
        ),
        skipped=(Said(at="broken", why="no hmz.toml"),),
        answer=answer,
    )

    assert main(["flow", "list"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        f"{RALPH}  Loops.",
        "git.test/team/flows//review                 Reviews.",
        "1 skipped",
        "  broken  no hmz.toml",
    ]
    client.catalog.list.assert_called_once_with(None)
    assert not flows.mock_calls

    assert main(["flow", "list", "git.test/team/catalog", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == answer
    client.catalog.list.assert_called_with("git.test/team/catalog")


def test_a_flow_is_shown_with_a_line_that_starts_it(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    flows.get.return_value = _declared(
        resumable=True,
        agents=(
            _role(
                "coder",
                skills=("plot",),
                permission={
                    "preset": "read-only",
                    "network": True,
                    "granular": [{"path": "/srv", "access": "write"}],
                },
            ),
            _role("helper", required=False, clis=()),
            _role("boss", auto=True),
        ),
        envs=(
            _env("workspace", auto=True),
            _env("box", cpu=2, image="py", driver="docker"),
            _env("spare", required=False),
        ),
        params={
            "required": ["about"],
            "properties": {
                "rounds": {
                    "type": "integer",
                    "default": 3,
                    "title": "Rounds",
                    "description": "How many",
                },
                "about": {"type": "string"},
                "mode": {
                    "anyOf": [{"type": "string"}, {"type": "null"}],
                    "default": None,
                },
            },
        },
        remembered={
            "agents": {"coder": "claude/opus:high"},
            "envs": {},
            "params": {"rounds": 4, "about": "two cats", "mode": None},
            "budget": {
                "duration": "PT1H",
                "cost": 5.0,
                "output_tokens": None,
                "graceful": {"duration": True, "cost": False, "output_tokens": True},
            },
            "profile_flow": True,
            "profile_environment": False,
            "backup": [],
        },
    )

    assert main(["flow", "show", "./tells"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "tells",
        "Tells a story.",
        "ref        tells:tells",
        "resumable  yes",
        "agents",
        (
            "  coder   required  claude, codex                           "
            "read-only · writes /srv · goes online  skills: plot"
        ),
        (
            "  helper  optional  No harness installed here can fill it.  "
            "workspace-write · stays offline"
        ),
        "  boss (a person, answering here)",
        "environments",
        "  workspace (the folder the epic runs in)",
        "  box    required  driver=docker cpu=2 image=py",
        "  spare  optional",
        "params",
        "  rounds  integer      3         Rounds — How many",
        "  about   string       required",
        "  mode    string|null  null",
        "What this folder was last set up with",
        (
            "  -a coder=claude/opus:high -p rounds=4 -p 'about=two cats' "
            "-p budget.duration=PT1H -p budget.cost=5.0 -p budget.graceful.cost=false "
            "--profile-flow --backup none"
        ),
        "Start the flow",
        (
            "  hmz run -f ./tells -a coder=HARNESS/MODEL -e box=ENV -p about=VALUE "
            "-p budget.cost=USD TASK"
        ),
    ]
    flows.get.assert_called_once_with(
        "./tells", str(tmp_path), flow_env=None, load=True
    )


def test_a_flow_that_declares_nothing_says_none_and_answers_whole_as_json(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    flows.get.return_value = _declared(description="")

    assert main(["flow", "show", "./tells", "-w", "/w"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "tells",
        "ref        tells:tells",
        "resumable  no",
        "agents",
        "  none",
        "environments",
        "  none",
        "params",
        "  none",
        "Start the flow",
        "  hmz run -f ./tells -p budget.cost=USD TASK",
    ]
    flows.get.assert_called_once_with("./tells", "/w", flow_env=None, load=True)

    assert main(["flow", "show", "./tells", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"name": "tells"}


def test_the_backends_are_written_as_an_agent_is(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    opus = Said(name="opus", efforts=("low", "high"))
    flows.backends.return_value = Said(
        clis={
            "claude": (
                Said(name="", models=(opus,)),
                Said(name="work", models=(Said(name="haiku", efforts=()),)),
            ),
            "codex": (Said(name="", models=()),),
        },
        installable={"grok": (Said(name="grok-4", efforts=("high",)),), "pi": ()},
        envs=("local", "ssh"),
        answer={"clis": {}, "installable": {}, "envs": []},
    )

    assert main(["flow", "backends"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Installed",
        "  claude/opus        low, high",
        "  claude@work/haiku",
        "  codex              No models listed",
        "Not installed",
        "  grok/grok-4  high",
        "  pi",
        "environments",
        "  local",
        "  ssh",
    ]

    assert main(["flow", "backends", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "clis": {},
        "installable": {},
        "envs": [],
    }


def test_no_harness_installed_is_said_where_they_would_be_listed(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    flows.backends.return_value = Said(clis={}, installable={}, envs=(), answer={})

    assert main(["flow", "backends"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "Installed",
        "  No harness is installed on this daemon.",
        "environments",
    ]


def test_an_epic_is_checked_with_what_the_line_sets_it_up_with(
    flows: mock.Mock, specs: Said, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    flows.check.return_value = Said(
        ref="tells:tells",
        names={"coder": "claude-opus", "rev": "codex-gpt"},
        budget={"cost": 5.0, "duration": None, "graceful": False},
        backup=("origin",),
        unreadable="No price is known for it.",
        declared=Said(unknown=False, answer={}),
        answer={"flow": "tells"},
    )
    line = [
        "flow", "check", "./tells", "-a", "coder=claude/opus:high, rev=codex/gpt",
        "-e", "box=ssh@box/srv", "-p", "rounds=4", "-p", "budget.cost=5",
        "--profile-flow", "--resume", "--backup", "origin",
    ]  # fmt: skip

    assert main(line) == 0

    assert capsys.readouterr().out.splitlines() == [
        "An epic set up like this can start.",
        "ref     tells:tells",
        "agents  coder=claude-opus, rev=codex-gpt",
        "budget  -p budget.cost=5.0 -p budget.graceful=false",
        "Backup  origin",
        "No price is known for it.",
    ]
    flows.check.assert_called_once_with(
        str(tmp_path),
        "./tells",
        flow_env=None,
        resume=True,
        agents={"coder": "claude/opus:high", "rev": "codex/gpt"},
        envs={"box": "ssh@box/srv"},
        params={"rounds": "4"},
        budget={"cost": 5.0},
        profile_flow=True,
        profile_environment=None,
        backup=["origin"],
    )
    specs.params.assert_called_once_with(("rounds=4", "budget.cost=5"))
    specs.budget.assert_called_once_with(("rounds=4", "budget.cost=5"))


def test_a_line_that_says_nothing_leaves_everything_to_the_daemon(
    flows: mock.Mock, specs: Said, capsys: pytest.CaptureFixture[str]
) -> None:
    specs.params.return_value = {}
    specs.budget.return_value = None
    flows.check.return_value = Said(
        ref="r",
        names={},
        budget=None,
        backup=(),
        unreadable="",
        declared=_declared(),
        answer={"flow": "x"},
    )

    assert main(["flow", "check", "./x", "-w", "/w", "--backup", "none"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "An epic set up like this can start.",
        "ref     r",
        "agents  none",
        "budget  none",
        "Backup  none",
    ]
    flows.check.assert_called_once_with(
        "/w",
        "./x",
        flow_env=None,
        resume=None,
        agents=None,
        envs=None,
        params=None,
        budget=None,
        profile_flow=None,
        profile_environment=None,
        backup=[],
    )

    assert main(["flow", "check", "./x", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"flow": "x"}


def test_flow_check_and_setup_preserve_repeated_agent_roles_in_order(
    flows: mock.Mock, specs: Said, capsys: pytest.CaptureFixture[str]
) -> None:
    flows.check.return_value = Said(
        flow="chase",
        ref="chase:chase",
        declared=_declared(),
        names={"chasers[0]": "a", "chasers[1]": "b"},
        budget={"cost": 5},
        backup=(),
        unreadable="",
        answer={"flow": "chase"},
    )
    assert (
        main(
            [
                "flow",
                "check",
                "../chase",
                "-w",
                "/w",
                "-a",
                "lead=claude/opus,chasers=claude/sonnet",
                "-a",
                "chasers=codex/gpt-5",
                "--json",
            ]
        )
        == 0
    )
    capsys.readouterr()
    flows.check.assert_called_once_with(
        "/w",
        "../chase",
        flow_env=None,
        resume=None,
        agents={"lead": "claude/opus", "chasers": ["claude/sonnet", "codex/gpt-5"]},
        envs=None,
        params={"rounds": "4"},
        budget={"cost": 5.0},
        profile_flow=None,
        profile_environment=None,
        backup=None,
    )


@pytest.mark.parametrize(
    ("options", "wrong"),
    [
        (["-a", "coder"], "-a coder: expected `ROLE=VALUE`"),
        (["-e", "=local"], "-e =local: expected `ROLE=VALUE`"),
        (["-e", "a=local/x", "-e", "a=local/y"], "-e: the role a is given twice"),
        (
            ["--backup", "none", "--backup", "origin"],
            "`--backup none` cannot be given with another backup target",
        ),
    ],
)
def test_a_line_that_cannot_be_read_is_a_usage_error_and_asks_nothing(
    flows: mock.Mock,
    specs: Said,
    capsys: pytest.CaptureFixture[str],
    options: list[str],
    wrong: str,
) -> None:
    assert main(["flow", "check", "./tells", *options]) == 2

    said = capsys.readouterr()
    assert said.out == ""
    assert said.err == (
        f"hmz flow check: {wrong}\nRun `hmz flow check --help` for help.\n"
    )
    flows.check.assert_not_called()

    assert main(["flow", "setup", "./tells", *options, "--json"]) == 2

    said = capsys.readouterr()
    assert json.loads(said.out) == {"error": {"code": 400, "message": wrong}}
    assert said.err == ""
    flows.setup.assert_not_called()


def test_a_param_that_cannot_be_read_is_said_as_its_reader_says_it(
    flows: mock.Mock, specs: Said, capsys: pytest.CaptureFixture[str]
) -> None:
    from hmz.sdk.frontend import SpecError

    specs.budget.side_effect = SpecError("-p budget.cost: not a number")

    assert main(["flow", "check", "./tells", "-p", "budget.cost=lots"]) == 2

    assert capsys.readouterr().err.splitlines()[0] == (
        "hmz flow check: -p budget.cost: not a number"
    )
    flows.check.assert_not_called()


def test_a_set_up_is_saved_for_the_folder_named(
    flows: mock.Mock, specs: Said, capsys: pytest.CaptureFixture[str]
) -> None:
    flows.setup.return_value = _declared()
    flows.get.return_value = _declared(
        params={
            "properties": {
                "rounds": {"type": "integer"},
                "loud": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
                "ratio": {"type": "number"},
                "about": {"type": "string"},
            }
        }
    )
    specs.params.return_value = {
        "rounds": "4",
        "loud": "False",
        "ratio": "half",
        "about": "7",
        "unknown": "1",
    }

    line = ["flow", "setup", "./tells", "-w", "/w", "-a", "coder=claude/opus"]
    assert main([*line, "-p", "budget.cost=5", "--profile-environment"]) == 0

    assert capsys.readouterr().out == (
        "The set-up of the flow tells was saved for the folder /w.\n"
    )
    flows.setup.assert_called_once_with(
        "/w",
        "./tells",
        agents={"coder": "claude/opus"},
        envs={},
        params={
            "rounds": 4,
            "loud": False,
            "ratio": "half",
            "about": "7",
            "unknown": "1",
        },
        budget={"cost": 5.0},
        profile_flow=False,
        profile_environment=True,
        backup=None,
    )
    flows.get.assert_called_once_with("./tells", "/w", load=True)

    assert main([*line, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"name": "tells"}


@pytest.mark.parametrize(
    "line", [["show"], ["check"], ["setup", "-a", "coder=claude/opus"]]
)
@pytest.mark.parametrize(
    "flow", ["tells", ":main", "tells:main", "@team/tells", "team/tells"]
)
def test_a_flow_that_is_no_path_and_no_id_is_refused_before_a_daemon_is_asked(
    flows: mock.Mock,
    specs: Said,
    capsys: pytest.CaptureFixture[str],
    line: list[str],
    flow: str,
) -> None:
    """Exit 2, the form of an id and `hmz flow list` said, and no daemon asked."""
    assert main(["flow", line[0], flow, *line[1:]]) == 2

    said = capsys.readouterr()
    assert said.out == ""
    assert f"{flow!r} is no path and no id" in said.err
    assert "github.com/OWNER/REPO[/DIR][@VERSION]" in said.err
    assert said.err.index("github.com/OWNER/REPO") < said.err.index("./DIR")
    assert "`hmz flow list`" in said.err
    assert "not the published flow" not in said.err
    tree.reach.assert_not_called()  # type: ignore[attr-defined]


def test_a_refused_name_that_is_a_folder_here_with_a_flow_says_dot_slash_before_it(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Where ./NAME/hmz.toml exists, `./NAME` is said as this folder's code."""
    (tmp_path / "tells").mkdir()
    (tmp_path / "tells" / "hmz.toml").write_text('type = "flow"\n')

    assert main(["flow", "show", "tells"]) == 2

    err = capsys.readouterr().err
    assert "./tells is the code of this directory, not the published flow" in err
    tree.reach.assert_not_called()  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "flow",
    [
        RALPH,
        f"{RALPH}@v1.0.0",
        f"{RALPH}:fast",
        "git.test/team/flows//review@v2",
        "git.test:8080/team/flows",
        ".",
        "../up",
        "/srv/flows/x:main",
        "~/flows/x",
    ],
)
def test_a_path_or_an_id_is_asked_of_the_daemon_as_it_was_written(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str], tmp_path: Path, flow: str
) -> None:
    """A path or an id reaches flows.get as given, with `load`."""
    flows.get.return_value = _declared()

    assert main(["flow", "show", flow, "--json"]) == 0

    flows.get.assert_called_once_with(flow, str(tmp_path), flow_env=None, load=True)


def test_what_was_fetched_to_show_or_check_a_flow_is_written_to_stderr(
    flows: mock.Mock, specs: Said, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each repository fetched, its commit, the one before, and a first fetch."""
    fetched = [
        {
            "machine": "this machine",
            "repository": "github.com/humanfia/basic-flows",
            "version": "v1.1.0",
            "commit": "c0ffee",
            "before": "decade",
            "first": False,
        },
        {
            "machine": "box",
            "repository": "git.test/team/flows",
            "version": None,
            "commit": "beef",
            "before": None,
            "first": True,
        },
    ]
    flows.get.return_value = _declared(answer={"name": "tells", "fetched": fetched})

    assert main(["flow", "show", RALPH, "--json"]) == 0

    said = capsys.readouterr()
    assert json.loads(said.out)["fetched"] == fetched
    assert said.err.splitlines() == [
        (
            "github.com/humanfia/basic-flows at v1.1.0 is commit c0ffee on this machine, "
            "where it was decade the time before"
        ),
        (
            "git.test/team/flows at its default branch is commit beef on box; its "
            "author's code runs there as you, outside the sandbox, as it is the first "
            "of that repository there"
        ),
    ]

    flows.check.return_value = Said(
        ref=RALPH,
        names={},
        budget=None,
        backup=(),
        unreadable="",
        declared=_declared(answer={"fetched": fetched[:1]}),
        answer={"flow": RALPH},
    )

    assert main(["flow", "check", RALPH, "--flow-env", "ssh@box/srv"]) == 0

    said = capsys.readouterr()
    assert said.err.splitlines() == [
        (
            "github.com/humanfia/basic-flows at v1.1.0 is commit c0ffee on this machine, "
            "where it was decade the time before"
        )
    ]
    assert flows.check.call_args.kwargs["flow_env"] == "ssh@box/srv"


def test_a_flow_env_that_tells_nothing_before_an_epic_is_said_so(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    flows.get.return_value = _declared(unknown=True, answer={"unknown": True})

    assert main(["flow", "show", "./tells", "--flow-env", "ssh@box/srv"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "tells",
        "What the flow declares is told once an epic of it has started on that flow env.",
    ]
    assert flows.get.call_args.kwargs == {"flow_env": "ssh@box/srv", "load": True}


@pytest.mark.parametrize("gone", ["install", "rm", "fork", "source", "update"])
def test_no_flow_is_installed_removed_forked_or_sourced(
    flows: mock.Mock, capsys: pytest.CaptureFixture[str], gone: str
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["flow", gone, RALPH])

    assert raised.value.code == 2
    assert f"no command named {gone}" in capsys.readouterr().err
    tree.reach.assert_not_called()  # type: ignore[attr-defined]
