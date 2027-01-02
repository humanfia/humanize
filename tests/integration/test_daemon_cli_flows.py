"""`hmz flow` and `hmz workspace`, asked of a real daemon over its socket.

A flow the test writes into its project, named by its path; a repository of several flows,
tagged, named by an id that the home's `insteadOf` sends to a copy on this disk; and a
catalogue that lists it, served the same way: shown, checked, set up and listed, each change
read back by the command that reads it, and the same asked through the SDK.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz import cli
from hmz.sdk import Refused
from hmz.sdk.client import Client
from tests.support.doubles_daemon import hosting, project
from tests.support.served import HOST, committed, serve

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

pytestmark = [pytest.mark.timeout(120)]

#: A flow of the project's own: one person, the folder, a param with a default and one without.
TELLS = '''
"""Tells a story, a round at a time."""

from pydantic import Field

from hmz.flows import (
    AgentCollection,
    EnvCollection,
    FlowParams,
    LocalEnv,
    Outworlder,
    flow,
)


class Agents(AgentCollection):
    teller: Outworlder


class Envs(EnvCollection):
    workspace: LocalEnv


class Params(FlowParams):
    rounds: int = Field(3, description="How many rounds it tells")
    about: str


@flow(agents=Agents, envs=Envs, params=Params, name="tells")
async def tells(task, *, agents, envs, params, ctx):
    """Tells a story, a round at a time."""
    return task
'''

#: A flow kept in a repository of several, `review/`, which a catalogue lists.
REVIEW = '''
"""Reviews what it is given."""

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, name="review")
async def review(task, *, agents, envs, params, ctx):
    """Reviews what it is given."""
    return task
'''


def _manifest(name: str, function: str, description: str) -> str:
    """The `hmz.toml` of a flow with one entry point, `main`."""
    return (
        f'format = "0"\ntype = "flow"\nname = "{name}"\n'
        f'description = "{description}"\n\n[entries.main]\nfunction = "{function}"\n'
    )


#: The id of `review`, in the repository of several flows the test serves.
REVIEW_ID = f"{HOST}/team/flows//review"

#: The id of the catalogue the test serves, which lists `review`.
CATALOG = f"{HOST}/team/catalogue"


@pytest.fixture
def team(tmp_path: Path) -> Path:
    """A repository of flows, served as `git.test/team/flows`, and a catalogue listing it.

    The repository holds `review/`, tagged `v1.0.0` then `v1.1.0`. The catalogue is served
    as `git.test/team/catalogue`, with an entry that cannot be read. Answers the repository.
    """
    flows = tmp_path / "flows"
    (flows / "review").mkdir(parents=True)
    (flows / "review" / "review.py").write_text(REVIEW)
    (flows / "review" / "hmz.toml").write_text(
        _manifest("review", "review:review", "Reviews what it is given.")
    )
    committed(flows, "one", "v1.0.0")
    (flows / "review" / "review.py").write_text(REVIEW + "\n# two\n")
    committed(flows, "two", "v1.1.0")
    serve(flows, "team/flows")
    index = tmp_path / "catalogue"
    (index / "flows" / "review").mkdir(parents=True)
    (index / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Team"\nflows = "flows"\n'
    )
    (index / "flows" / "review" / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nid = "{REVIEW_ID}"\n'
        'description = "Reviews what it is given."\n'
    )
    (index / "flows" / "broken").mkdir()
    (index / "flows" / "broken" / "hmz.toml").write_text("not toml")
    committed(index, "index")
    serve(index, "team/catalogue")
    return flows


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    (at / "flows" / "tells").mkdir(parents=True)
    (at / "flows" / "tells" / "__init__.py").write_text(TELLS)
    (at / "flows" / "tells" / "hmz.toml").write_text(
        _manifest("tells", "__init__:tells", "Tells a story, a round at a time.")
    )
    with hosting():
        yield at.resolve()


#: How the test names its project's flow.
TELLS_AT = "./flows/tells"


def _ref(workspace: Path) -> str:
    """The ref of the project's flow: its place, resolved, and its entry."""
    return f"{workspace / 'flows' / 'tells'}:main"


def _json(capsys: pytest.CaptureFixture[str], *line: str, status: int = 0) -> Any:
    """What one command answers under `--json`, having ended as it should."""
    capsys.readouterr()
    assert cli.main([*line, "--json"]) == status
    said = capsys.readouterr()
    assert said.err == ""
    return json.loads(said.out)


def _text(capsys: pytest.CaptureFixture[str], *line: str, status: int = 0) -> str:
    """What one command prints, having ended as it should."""
    capsys.readouterr()
    assert cli.main([*line]) == status
    return capsys.readouterr().out


def test_a_flow_named_by_its_path_is_shown_well_enough_to_start_it(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    shown = _text(capsys, "flow", "show", TELLS_AT).splitlines()

    assert f"ref        {_ref(workspace)}" in shown
    assert "resumable  no" in shown
    assert "  teller (a person, answering here)" in shown
    assert "  workspace (the folder the epic runs in)" in shown
    assert "  rounds  integer  3         How many rounds it tells" in shown
    assert "  about   string   required" in shown
    assert shown[-2:] == [
        "Start the flow",
        f"  hmz run -f {TELLS_AT} -p about=VALUE -p budget.cost=USD TASK",
    ]

    # A flow named by a path is fetched from nowhere: nothing is said of it.
    declared = _json(capsys, "flow", "show", TELLS_AT)

    assert declared["ref"] == _ref(workspace)
    assert not declared.get("fetched")
    assert [one["name"] for one in declared["agents"]] == ["teller"]
    assert declared["params"]["required"] == ["about"]
    assert declared["remembered"]["budget"] == {}


@pytest.mark.parametrize("command", ["show", "check", "setup"])
def test_a_name_that_is_no_path_and_no_id_is_refused_with_the_forms(
    capsys: pytest.CaptureFixture[str], workspace: Path, command: str
) -> None:
    assert cli.main(["flow", command, "tells"]) == 2
    said = capsys.readouterr().err
    assert "github.com/OWNER/REPO[/DIR][@VERSION]" in said
    assert "`hmz flow list`" in said
    assert "./tells" not in said

    # Where the current directory has a directory of that name that holds an `hmz.toml`, the
    # refusal says it is the code of this directory.
    with pytest.MonkeyPatch.context() as here:
        here.chdir(workspace / "flows")
        assert cli.main(["flow", command, "tells"]) == 2
    assert "./tells" in capsys.readouterr().err


def test_a_path_that_holds_no_flow_is_not_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["flow", "show", "./nothing"]) == 1
    error = capsys.readouterr().err
    missing = _json(capsys, "flow", "show", "./nothing", status=1)["error"]
    assert missing["code"] == 404
    assert error == f"hmz flow show: {missing['message']}\n"


def test_a_flow_named_by_an_id_is_fetched_and_said_to_be(
    capsys: pytest.CaptureFixture[str], team: Path
) -> None:
    head = committed(team, "three")
    serve(team, "team/flows")
    capsys.readouterr()

    assert cli.main(["flow", "show", REVIEW_ID, "--json"]) == 0
    said = capsys.readouterr()
    declared = json.loads(said.out)

    assert declared["ref"] == f"{REVIEW_ID}:main"
    assert [one["commit"] for one in declared["fetched"]] == [head]
    assert head in said.err
    # The first of its repository on this machine: its author's code runs here.
    assert "outside the sandbox" in said.err

    assert cli.main(["flow", "show", f"{REVIEW_ID}@v1.0.0", "--json"]) == 0
    older = json.loads(capsys.readouterr().out)
    assert older["ref"] == f"{REVIEW_ID}:main"
    assert older["fetched"][0]["commit"] != head


def test_the_flows_a_catalogue_lists_are_listed_and_none_is_fetched(
    capsys: pytest.CaptureFixture[str], team: Path
) -> None:
    listed = _json(capsys, "flow", "list", CATALOG)

    assert listed["catalog"] == CATALOG
    assert listed["flows"] == [
        {
            "id": REVIEW_ID,
            "description": "Reviews what it is given.",
            "versions": ["v1.1.0", "v1.0.0"],
        }
    ]
    assert [one["at"] for one in listed["skipped"]] == ["flows/broken"]

    lines = _text(capsys, "flow", "list", CATALOG).splitlines()
    assert lines[0] == f"{REVIEW_ID}  Reviews what it is given."
    assert lines[1] == "1 skipped"
    assert lines[2].startswith("  flows/broken")

    # Listing fetched the catalogue alone: the flow it lists is still to be fetched.
    capsys.readouterr()
    assert cli.main(["flow", "show", REVIEW_ID, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["fetched"][0]["first"] is True


def test_a_catalogue_that_cannot_be_fetched_is_not_found(
    capsys: pytest.CaptureFixture[str],
) -> None:
    refused = _json(capsys, "flow", "list", f"{HOST}/team/nobody", status=1)

    assert refused["error"]["code"] == 404


def test_the_backends_name_what_an_environment_can_be_put_on(
    capsys: pytest.CaptureFixture[str],
) -> None:
    backends = _json(capsys, "flow", "backends")

    assert set(backends) == {"clis", "installable", "adding", "envs", "swarms"}
    assert backends["envs"][:2] == ["local", "ssh"]
    assert "environments\n  local\n  ssh\n" in _text(capsys, "flow", "backends")


def test_an_epic_is_checked_as_exec_checks_it_and_starts_nothing(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    line = ("flow", "check", TELLS_AT, "-p", "about=cats")

    assert _text(capsys, *line, "-p", "budget.cost=5").splitlines() == [
        "An epic set up like this can start.",
        f"ref     {_ref(workspace)}",
        "agents  none",
        "budget  -p budget.cost=5.0",
        "Backup  none",
    ]
    checked = _json(capsys, *line, "-p", "budget.duration=1h,budget.cost=5")
    assert checked["ref"] == _ref(workspace)
    assert checked["budget"]["cost"] == 5.0
    assert checked["budget"]["duration"] == "PT1H"
    assert checked["declared"]["ref"] == _ref(workspace)
    assert checked["backup"] == []

    assert cli.main([*line]) == 1
    assert "requires a budget" in capsys.readouterr().err
    refused = _json(capsys, "flow", "check", TELLS_AT, "-p", "x=1", status=1)
    assert refused["error"]["code"] == 400
    assert not list((workspace / ".hmz").glob("epics/*"))


#: A flow whose one environment is a Slurm job that declares an image, as flows always could.
IMAGED = '''
"""Builds on a cluster."""

from hmz.flows import (
    AgentCollection,
    EnvCollection,
    FlowParams,
    ImageEnvMixin,
    SlurmEnv,
    flow,
)


class Node(SlurmEnv, ImageEnvMixin):
    image = "python:3.13"


class Envs(EnvCollection):
    node: Node


@flow(agents=AgentCollection, envs=Envs, params=FlowParams, name="imaged")
async def imaged(task, *, agents, envs, params, ctx):
    """Builds on a cluster."""
    return task
'''


def test_a_slurm_role_declaring_an_image_is_checked_as_one_that_can_start(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    """A job is no container: the image it declares is read past, and the flow refused for none."""
    at = workspace / "flows" / "imaged"
    at.mkdir()
    (at / "__init__.py").write_text(IMAGED)
    (at / "hmz.toml").write_text(_manifest("imaged", "__init__:imaged", "Builds."))

    said = _text(
        capsys,
        "flow",
        "check",
        "./flows/imaged",
        "-e",
        "node=slurm/srv/x",
        "-p",
        "budget.cost=5",
    )

    assert said.splitlines()[0] == "An epic set up like this can start."


def test_a_set_up_is_saved_shown_again_and_forgotten_with_the_workspace(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    line = ("flow", "setup", TELLS_AT, "-p", "about=cats", "-p", "rounds=4")

    assert cli.main([*line]) == 1
    assert "needs at least one limit" in capsys.readouterr().err
    saved = _text(capsys, *line, "-p", "budget.cost=5", "--profile-flow")
    assert saved.startswith("The set-up of the flow ")
    assert saved.endswith(f" was saved for the folder {workspace}.\n")

    remembered = _json(capsys, "flow", "show", TELLS_AT)["remembered"]
    assert remembered["params"] == {"about": "cats", "rounds": 4}
    assert remembered["budget"]["cost"] == 5.0
    assert remembered["profile_flow"] is True
    shown = _text(capsys, "flow", "show", TELLS_AT).splitlines()
    assert shown[-4:-2] == [
        "What this folder was last set up with",
        "  -p about=cats -p rounds=4 -p budget.cost=5.0 --profile-flow",
    ]

    assert _text(capsys, "workspace", "forget", ".") == "Forgotten\n"
    assert _json(capsys, "flow", "show", TELLS_AT)["remembered"]["budget"] == {}


def test_a_workspace_is_added_listed_and_forgotten_and_a_folder_browsed_to(
    capsys: pytest.CaptureFixture[str], workspace: Path, tmp_path: Path
) -> None:
    other = (tmp_path / "other").resolve()
    (other / "inner").mkdir(parents=True)
    (other / ".hidden").mkdir()
    (other / "notes.txt").write_text("")

    assert _text(capsys, "workspace", "list") == f"{workspace}  0  0  -\n"
    assert _text(capsys, "workspace", "add", str(other)) == f"{other}\n"
    known = _json(capsys, "workspace", "list")
    assert known["here"] == str(workspace)
    assert [(one["path"], one["here"]) for one in known["workspaces"]] == [
        (str(workspace), True),
        (str(other), False),
    ]
    assert cli.main(["workspace", "add", str(tmp_path / "nowhere")]) == 1
    assert capsys.readouterr().err.startswith(
        "hmz workspace add: There is no directory "
    )

    left = _json(capsys, "workspace", "forget", str(other))
    assert [one["path"] for one in left["workspaces"]] == [str(workspace)]

    assert _text(capsys, "workspace", "browse", str(other)) == f"{other}/inner/\n"
    assert _text(
        capsys, "workspace", "browse", str(other), "--files", "--hidden"
    ).splitlines() == [f"{other}/.hidden/", f"{other}/inner/", f"{other}/notes.txt"]
    found = _json(capsys, "workspace", "browse", str(other))
    assert found["whole"] == str(other)
    assert found["entries"] == [{"name": "inner", "dir": True}]
    assert found["more"] == 0
    assert cli.main(["workspace", "browse", str(tmp_path / "nowhere")]) == 1
    assert "cannot be read" in capsys.readouterr().err

    assert _text(capsys, "workspace", "complete", f"{other}/in") == (
        f"{other}/inner/\n"
    )
    assert _json(capsys, "workspace", "complete", f"{other}/") == {
        "paths": [f"{other}/inner/"]
    }


def test_the_same_is_asked_through_the_sdk(team: Path, workspace: Path) -> None:
    here = str(workspace)
    with Client.local() as client:
        flow = client.flows.get(TELLS_AT, here, load=True)
        assert flow.ref == _ref(workspace)
        assert flow.agents[0].name == "teller"
        assert flow.agents[0].auto
        assert flow.envs[0].auto
        assert flow.params["properties"]["rounds"]["default"] == 3
        with pytest.raises(Refused) as refused:
            client.flows.get("tells", here)
        assert refused.value.code == 400
        with pytest.raises(Refused) as refused:
            client.flows.get("./nothing", here)
        assert refused.value.code == 404

        assert "local" in client.flows.backends().envs
        set_up: dict[str, Any] = {"params": {"about": "cats"}, "budget": {"cost": 5}}
        checked = client.flows.check(here, TELLS_AT, **set_up)
        assert checked.ref == _ref(workspace)
        assert checked.budget is not None
        assert checked.budget["cost"] == 5.0
        with pytest.raises(Refused, match="requires a budget"):
            client.flows.check(here, TELLS_AT, params={"about": "cats"})
        saved = client.flows.setup(here, TELLS_AT, idem="once", **set_up)
        assert saved.remembered["params"] == {"about": "cats"}

        listing = client.catalog.list(CATALOG)
        assert [(one.id, one.versions) for one in listing.flows] == [
            (REVIEW_ID, ("v1.1.0", "v1.0.0"))
        ]
        assert [one.at for one in listing.skipped] == ["flows/broken"]

        added = client.workspaces.add(str(team.parent), here)
        assert added.kept == str(team.parent.resolve())
        assert [one.path for one in added.workspaces] == [here, added.kept]
        assert added.workspaces[0].here
        assert [
            one.path for one in client.workspaces.forget(added.kept).workspaces
        ] == [here]
        assert [one.path for one in client.workspaces.list(here).workspaces] == [here]

        found = client.paths.list(here)
        assert found.whole == here
        assert [(one.name, one.dir) for one in found.entries] == [("flows", True)]
        assert client.paths.complete(f"{here}/fl") == [f"{here}/flows/"]


def test_the_sdk_flows_and_catalog_are_the_daemons(team: Path, workspace: Path) -> None:
    from hmz.sdk import Hmz

    hmz = Hmz(workspace)
    assert hmz.flows.declared(TELLS_AT).ref == _ref(workspace)
    assert [role.name for role in hmz.flows.declared(TELLS_AT).agents] == ["teller"]
    assert hmz.flows.resumes(TELLS_AT) is False
    assert hmz.flows.running() == ()
    with pytest.raises(Refused) as refused:
        hmz.flows.declared("nothing")
    assert refused.value.code == 400

    (listed,) = hmz.catalog.flows(CATALOG)
    assert (listed.id, listed.description, listed.versions) == (
        REVIEW_ID,
        "Reviews what it is given.",
        ("v1.1.0", "v1.0.0"),
    )
    with pytest.raises(Refused) as refused:
        hmz.catalog.flows("nothing")
    assert refused.value.code == 400
