"""`hmz flows`, `hmz flowverses` and `hmz workspaces`, asked of a real daemon over its socket.

A flow the test writes into its project, and a flowverse that is a git repository on this
disk holding one flow and pointing at another kept in a repository of several, tagged: listed,
shown, checked, set up, forked, installed, updated, uninstalled and removed, each change read
back by the command that reads it, and the same asked through the SDK's families.
"""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING, Any

import pytest

from hmz import cli
from hmz.places import data
from hmz.sdk import Refused
from hmz.sdk.client import Client
from tests.integration.doubles_daemon import hosting, project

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

#: A flow kept in a repository of several, `review/`, which a flowverse points at.
REVIEW = '''
"""Reviews what it is given."""

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams, name="review")
async def review(task, *, agents, envs, params, ctx):
    """Reviews what it is given."""
    return task
'''


def _manifest(id_: str, function: str, description: str) -> str:
    """The `hmz.toml` of a flow with one entry point, keyed by its id."""
    return (
        f'format = "0"\ntype = "flow"\nid = "{id_}"\nname = "{id_}"\n'
        f'description = "{description}"\n\n[entries.{id_}]\nfunction = "{function}"\n'
    )


def _git(at: Path, *said: str) -> str:
    """Runs git in a repository, answering what it printed."""
    git = ["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    done = subprocess.run([*git, *said], check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _committed(at: Path, message: str, *tags: str) -> str:
    """Commits everything in a directory, a repository from then on, tags it, and answers it."""
    if not (at / ".git").exists():
        _git(at, "init", "-q")
    _git(at, "add", ".")
    _git(at, "commit", "-q", "-m", message)
    for tag in tags:
        _git(at, "tag", tag)
    return _git(at, "rev-parse", "HEAD")


#: The versions of `review` the flowverse lists, as `show` orders them.
VERSIONS = ["review-v1.2.0-rc.1", "v1.1.0", "v1.0.0", "other"]


@pytest.fixture
def team(tmp_path: Path) -> Path:
    """A flowverse on this disk holding `held` and pointing at `review`, tagged four ways.

    `review` is in `flows.git/review/`, tagged `v1.0.0`, then `v1.1.0` and `other`, then
    `review-v1.2.0-rc.1`, a prerelease named the way a repository of several flows names one.
    """
    flows = tmp_path / "flows.git"
    (flows / "review").mkdir(parents=True)
    (flows / "review" / "review.py").write_text(REVIEW)
    (flows / "review" / "hmz.toml").write_text(
        _manifest("review", "review:review", "Reviews what it is given.")
    )
    _committed(flows, "one", "v1.0.0")
    (flows / "review" / "review.py").write_text(REVIEW + "\n# two\n")
    _committed(flows, "two", "v1.1.0", "other")
    (flows / "review" / "review.py").write_text(REVIEW + "\n# three\n")
    _committed(flows, "three", "review-v1.2.0-rc.1")
    index = tmp_path / "team.git"
    (index / "flows" / "review").mkdir(parents=True)
    (index / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Team"\nflows = "flows"\n'
    )
    (index / "flows" / "review" / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+file://{flows}#review"\n'
    )
    held = index / "flows" / "mine" / "held"
    held.mkdir(parents=True)
    (held / "held.py").write_text(REVIEW.replace("review", "held"))
    (held / "hmz.toml").write_text(_manifest("held", "held:held", "Holds."))
    (index / "flows" / "broken").mkdir()
    (index / "flows" / "broken" / "hmz.toml").write_text("not toml")
    _committed(index, "index")
    return index


@pytest.fixture(autouse=True)
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    at = project(tmp_path, monkeypatch)
    (at / ".hmz" / "flows").mkdir(parents=True)
    (at / ".hmz" / "flows" / "tells").mkdir()
    (at / ".hmz" / "flows" / "tells" / "__init__.py").write_text(TELLS)
    (at / ".hmz" / "flows" / "tells" / "hmz.toml").write_text(
        _manifest("tells", "__init__:tells", "Tells a story, a round at a time.")
    )
    with hosting():
        yield at.resolve()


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


def test_a_flow_of_the_project_is_listed_and_shown_well_enough_to_start_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _text(capsys, "flows", "list") == (
        "@local/tells  local  Tells a story, a round at a time.\n"
    )
    assert _json(capsys, "flows", "list") == {
        "flows": [
            {
                "whose": "local",
                "name": "@local/tells",
                "about": "Tells a story, a round at a time.",
            }
        ],
        "flow": "",
        "skipped": [],
        "running": [],
    }

    shown = _text(capsys, "flows", "show", "@local/tells").splitlines()

    assert shown[:4] == [
        "@local/tells",
        "Tells a story, a round at a time.",
        "ref        tells:tells",
        "resumable  no",
    ]
    assert "  teller (a person, answering here)" in shown
    assert "  workspace (the folder the epic runs in)" in shown
    assert "  rounds  integer  3         How many rounds it tells" in shown
    assert "  about   string   required" in shown
    assert shown[-2:] == [
        "Start the flow",
        "  hmz exec -f @local/tells -p about=VALUE -p budget.cost=USD TASK",
    ]

    declared = _json(capsys, "flows", "show", "@local/tells")

    assert declared["name"] == "@local/tells"
    assert [one["name"] for one in declared["agents"]] == ["teller"]
    assert declared["params"]["required"] == ["about"]
    assert declared["remembered"]["budget"] == {}


def test_another_folder_has_no_flow_of_this_one_and_an_unknown_flow_is_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    assert _json(capsys, "flows", "list", "-w", str(elsewhere))["flows"] == []
    assert cli.main(["flows", "show", "nothing"]) == 1
    error = capsys.readouterr().err
    missing = _json(capsys, "flows", "show", "nothing", status=1)["error"]
    assert missing["code"] == 404
    assert "nothing" in missing["message"]
    assert error == f"hmz flows show: {missing['message']}\n"


def test_the_backends_name_what_an_environment_can_be_put_on(
    capsys: pytest.CaptureFixture[str],
) -> None:
    backends = _json(capsys, "flows", "backends")

    assert set(backends) == {"clis", "installable", "adding", "envs", "swarms"}
    assert backends["envs"][:2] == ["local", "ssh"]
    assert "environments\n  local\n  ssh\n" in _text(capsys, "flows", "backends")


def test_an_epic_is_checked_as_exec_checks_it_and_starts_nothing(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    line = ("flows", "check", "@local/tells", "-p", "about=cats")

    assert _text(capsys, *line, "-p", "budget.cost=5").splitlines() == [
        "An epic set up like this can start.",
        "ref     tells:tells",
        "agents  none",
        "budget  -p budget.cost=5.0",
        "Backup  none",
    ]
    checked = _json(capsys, *line, "-p", "budget.duration=1h,budget.cost=5")
    assert checked["flow"] == "@local/tells"
    assert checked["budget"]["cost"] == 5.0
    assert checked["budget"]["duration"] == "PT1H"
    assert checked["declared"]["name"] == "@local/tells"
    assert checked["backup"] == []

    assert cli.main([*line]) == 1
    assert "requires a budget" in capsys.readouterr().err
    refused = _json(capsys, "flows", "check", "@local/tells", "-p", "x=1", status=1)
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
    at = workspace / ".hmz" / "flows" / "imaged"
    at.mkdir()
    (at / "__init__.py").write_text(IMAGED)
    (at / "hmz.toml").write_text(_manifest("imaged", "__init__:imaged", "Builds."))

    said = _text(
        capsys,
        "flows",
        "check",
        "@local/imaged",
        "-e",
        "node=slurm/srv/x",
        "-p",
        "budget.cost=5",
    )

    assert said.splitlines()[0] == "An epic set up like this can start."


def test_a_set_up_is_saved_shown_again_and_forgotten_with_the_workspace(
    capsys: pytest.CaptureFixture[str], workspace: Path
) -> None:
    line = ("flows", "setup", "@local/tells", "-p", "about=cats", "-p", "rounds=4")

    assert cli.main([*line]) == 1
    assert "needs at least one limit" in capsys.readouterr().err
    assert _text(capsys, *line, "-p", "budget.cost=5", "--profile-flow") == (
        f"The set-up of the flow @local/tells was saved for the folder {workspace}.\n"
    )

    assert _json(capsys, "flows", "list")["flow"] == "@local/tells"
    remembered = _json(capsys, "flows", "show", "@local/tells")["remembered"]
    assert remembered["params"] == {"about": "cats", "rounds": 4}
    assert remembered["budget"]["cost"] == 5.0
    assert remembered["profile_flow"] is True
    shown = _text(capsys, "flows", "show", "@local/tells").splitlines()
    assert shown[-4:-2] == [
        "What this folder was last set up with",
        "  -p about=cats -p rounds=4 -p budget.cost=5.0 --profile-flow",
    ]

    assert _text(capsys, "workspaces", "forget", ".") == "Forgotten\n"
    assert _json(capsys, "flows", "list")["flow"] == ""
    assert _json(capsys, "flows", "show", "@local/tells")["remembered"]["budget"] == {}


def test_a_flowverse_is_added_and_a_flow_installed_updated_forked_and_removed(
    capsys: pytest.CaptureFixture[str], team: Path, workspace: Path
) -> None:
    assert _json(capsys, "flowverses", "list")["installed"] == []
    url = f"git+file://{team}"
    assert _text(capsys, "flowverses", "add", url, "--name", "team") == ("added team\n")
    ref = (data() / "flows" / "team" / "hmz.toml").read_text()
    assert 'type = "ref"' in ref
    assert 'of = "flowverse"' in ref
    assert url in ref
    shown = _text(capsys, "flowverses", "show", "team").splitlines()
    assert shown[0] == f"team  {url}  user"
    assert [line.split()[:2] for line in shown[1:6]] == [
        ["@team/held", "current"],
        ["@team/review", "review-v1.2.0-rc.1"],
        ["@team/review", "v1.1.0"],
        ["@team/review", "v1.0.0"],
        ["@team/review", "other"],
    ]
    assert shown[2].split()[2] == "(pre)"
    assert shown[5].split()[2] == "*"
    assert shown[6:8] == ["Entry points", "  @team/held"]
    assert shown[8] == "1 skipped"
    assert "flows/broken" in shown[9]
    index = _json(capsys, "flowverses", "show", "team")
    assert index["error"] == ""
    assert (index["source"], index["origin"]) == ("git", "user")
    held, review = index["flows"]
    assert [one["key"] for one in held["entries"]] == ["held"]
    # Not fetched to be listed: a ref's are known once its default version is here.
    assert review["entries"] == []
    assert (held["kind"], held["path"], held["default"]) == (
        "flow",
        "flows/mine/held",
        "current",
    )
    assert (review["flow"], review["kind"], review["default"]) == (
        "@team/review",
        "ref",
        "v1.1.0",
    )
    assert [one["version"] for one in review["versions"]] == VERSIONS
    assert [one["semver"] for one in review["versions"]] == [True, True, True, False]

    line = ("flowverses", "install", "@team/review")
    assert _text(capsys, *line, "--version", "v1.0.0") == "@team/review v1.0.0\n"
    listed = _text(capsys, "flowverses", "list").splitlines()
    assert listed[-2:] == ["Installed", "  @team/review  v1.0.0  team  v1.1.0 out"]
    assert _json(capsys, "flowverses", "list")["updates"] == [
        {"flow": "@team/review", "from": "v1.0.0", "to": "v1.1.0"}
    ]
    assert "@team/review  team   Reviews what it is given." in _text(
        capsys, "flows", "list"
    )

    updated = _json(capsys, *line)
    assert updated["said"] == "@team/review v1.1.0"
    assert updated["updates"] == []
    assert _text(capsys, *line, "--version", "other") == "@team/review other\n"
    assert _json(capsys, "flowverses", "list")["updates"] == []
    assert _text(capsys, *line, "--version", "review-v1.2.0-rc.1") == (
        "@team/review review-v1.2.0-rc.1\n"
    )
    assert _text(capsys, "flowverses", "install", "@team/held") == (
        "@team/held current\n"
    )
    assert cli.main(["flowverses", "install", "@team/review", "--version", "v9"]) == 1
    assert "no version v9 of review" in capsys.readouterr().err

    forked = _json(capsys, "flows", "fork", "@team/review")
    assert forked["at"].startswith(str(workspace / ".hmz" / "flows"))
    assert forked["said"] == f"copied @team/review to {forked['at']}"
    assert cli.main(["flows", "fork", "nothing"]) == 1
    assert capsys.readouterr().err == (
        "hmz flows fork: there is no flow called nothing to copy\n"
    )

    assert _text(capsys, "flowverses", "fetch", "team") == "fetched team\n"
    assert cli.main(["flowverses", "uninstall", "@team/review"]) == 1
    assert "run it again with `-y`" in capsys.readouterr().err
    assert _json(capsys, "flowverses", "list")["verses"][-1]["installed"] == 2
    assert _text(capsys, "flowverses", "uninstall", "@team/review", "-y") == (
        "uninstalled @team/review\n"
    )
    assert [one["id"] for one in _json(capsys, "flowverses", "list")["installed"]] == [
        "held"
    ]

    assert _text(capsys, *line) == "@team/review v1.1.0\n"
    removed = _json(capsys, "flowverses", "remove", "team", "-y")
    assert removed["said"] == "removed team"
    assert [one["name"] for one in removed["verses"]] == ["official"]
    assert removed["installed"] == []
    assert not (data() / "flows" / "team").exists()
    assert _json(capsys, "flowverses", "show", "team", status=1) == {
        "error": {"code": 404, "message": "There is no flowverse team."}
    }
    assert cli.main(["flowverses", "remove", "official", "-y"]) == 1
    assert capsys.readouterr().err.startswith("hmz flowverses remove: official is")
    assert cli.main(["flowverses", "add", str(team / "flows" / "mine")]) == 1
    assert "is no flowverse" in capsys.readouterr().err
    assert not (data() / "flows" / "mine").exists()


def test_workspaces_fetch_different_refs_of_one_repository_independently(
    capsys: pytest.CaptureFixture[str],
    team: Path,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alternate = "refs/pull/1/head"
    _git(team, "update-ref", alternate, "HEAD")
    fresh = team / "flows" / "fresh"
    fresh.mkdir()
    (fresh / "hmz.toml").write_text(_manifest("fresh", "fresh:fresh", "New on HEAD."))
    head = _committed(team, "add a flow on the default branch")

    other = workspace.parent / "other"
    url = f"git+{team.as_uri()}"
    for folder, source in ((workspace, url), (other, f"{url}@{alternate}")):
        directory = folder / ".hmz" / "flows" / "team"
        directory.mkdir(parents=True)
        (directory / "hmz.toml").write_text(
            f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{source}"\n'
        )

    fetch = ("flowverses", "fetch", "team")
    show = ("flowverses", "show", "team")
    install = ("flowverses", "install", "@team/held")
    _json(capsys, *fetch)
    _json(capsys, *install)

    monkeypatch.chdir(other)
    assert not _json(capsys, *show)["fetched"]
    _json(capsys, *fetch)
    assert "fresh" not in {one["id"] for one in _json(capsys, *show)["flows"]}
    error = _json(capsys, *install, status=1)["error"]
    assert error["code"] == 400
    assert alternate in error["message"]

    monkeypatch.chdir(workspace)
    assert _json(capsys, *install)["touched"][0]["commit"] == head
    new = _json(capsys, "flowverses", "install", "@team/fresh")
    assert new["touched"][0]["commit"] == head


def test_a_flowverse_is_read_from_an_archive_and_named_by_a_ref_of_yours(
    capsys: pytest.CaptureFixture[str], team: Path, workspace: Path
) -> None:
    import tarfile

    packed = team.parent / "team.tar.gz"
    with tarfile.open(packed, "w:gz") as packing:
        packing.add(
            team,
            arcname="team",
            filter=lambda one: None if "/.git" in one.name else one,
        )
    assert _text(capsys, "flowverses", "add", str(packed)) == "added team\n"
    index = _json(capsys, "flowverses", "show", "team")
    assert [one["id"] for one in index["flows"]] == ["held", "review"]
    ref = data() / "flows" / "deep" / "u"
    ref.mkdir(parents=True)
    (ref / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{team}"\n'
    )
    near = workspace / ".hmz" / "flows" / "near"
    near.mkdir()
    (near / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{team}"\n'
    )
    clash = data() / "flows" / "deep" / "team"
    clash.mkdir(parents=True)
    (clash / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{team}"\n'
    )
    listed = _json(capsys, "flowverses", "list")
    names = [one["name"] for one in listed["verses"]]
    assert names == ["official", "near", "team", "u"]
    assert [(one["source"], one["origin"]) for one in listed["verses"]] == [
        ("git", "builtin"),
        ("local", "workspace"),
        ("local", "user"),
        ("local", "user"),
    ]
    assert [one["at"] for one in listed["skipped"]] == [str(clash)]
    assert "names a flowverse team already" in listed["skipped"][0]["why"]
    assert (
        _text(capsys, "flowverses", "install", "@near/held") == "@near/held current\n"
    )
    assert "@near/held" in _text(capsys, "flows", "list")
    assert [one["id"] for one in _json(capsys, "flowverses", "show", "u")["flows"]] == [
        "held",
        "review",
    ]


def test_a_workspace_is_added_listed_and_forgotten_and_a_folder_browsed_to(
    capsys: pytest.CaptureFixture[str], workspace: Path, tmp_path: Path
) -> None:
    other = (tmp_path / "other").resolve()
    (other / "inner").mkdir(parents=True)
    (other / ".hidden").mkdir()
    (other / "notes.txt").write_text("")

    assert _text(capsys, "workspaces", "list") == f"{workspace}  0  0  -\n"
    assert _text(capsys, "workspaces", "add", str(other)) == f"{other}\n"
    known = _json(capsys, "workspaces", "list")
    assert known["here"] == str(workspace)
    assert [(one["path"], one["here"]) for one in known["workspaces"]] == [
        (str(workspace), True),
        (str(other), False),
    ]
    assert cli.main(["workspaces", "add", str(tmp_path / "nowhere")]) == 1
    assert capsys.readouterr().err.startswith(
        "hmz workspaces add: There is no directory "
    )

    left = _json(capsys, "workspaces", "forget", str(other))
    assert [one["path"] for one in left["workspaces"]] == [str(workspace)]

    assert _text(capsys, "workspaces", "browse", str(other)) == f"{other}/inner/\n"
    assert _text(
        capsys, "workspaces", "browse", str(other), "--files", "--hidden"
    ).splitlines() == [f"{other}/.hidden/", f"{other}/inner/", f"{other}/notes.txt"]
    found = _json(capsys, "workspaces", "browse", str(other))
    assert found["whole"] == str(other)
    assert found["entries"] == [{"name": "inner", "dir": True}]
    assert found["more"] == 0
    assert cli.main(["workspaces", "browse", str(tmp_path / "nowhere")]) == 1
    assert "cannot be read" in capsys.readouterr().err

    assert _text(capsys, "workspaces", "complete", f"{other}/in") == (
        f"{other}/inner/\n"
    )
    assert _json(capsys, "workspaces", "complete", f"{other}/") == {
        "paths": [f"{other}/inner/"]
    }


def test_the_same_is_asked_through_the_sdk(team: Path, workspace: Path) -> None:
    here = str(workspace)
    with Client.local() as client:
        offered = client.flows.list(here)
        assert [(one.name, one.whose) for one in offered.flows] == [
            ("@local/tells", "local")
        ]
        assert client.flows.list().flows == ()

        flow = client.flows.get("@local/tells", here)
        assert flow.agents[0].name == "teller"
        assert flow.agents[0].auto
        assert flow.envs[0].auto
        assert flow.params["properties"]["rounds"]["default"] == 3
        with pytest.raises(Refused, match="not a flow on offer") as refused:
            client.flows.get("nothing", here)
        assert refused.value.code == 404

        assert "local" in client.flows.backends().envs
        set_up: dict[str, Any] = {"params": {"about": "cats"}, "budget": {"cost": 5}}
        checked = client.flows.check(here, "@local/tells", **set_up)
        assert checked.declared.name == "@local/tells"
        assert checked.budget is not None
        assert checked.budget["cost"] == 5.0
        with pytest.raises(Refused, match="requires a budget"):
            client.flows.check(here, "@local/tells", params={"about": "cats"})
        saved = client.flows.setup(here, "@local/tells", idem="once", **set_up)
        assert saved.remembered["params"] == {"about": "cats"}
        assert client.flows.list(here).flow == "@local/tells"

        assert client.flowverses.add(str(team), "team").said == "added team"
        index = client.flowverses.get("team")
        assert [one.flow for one in index.flows] == ["@team/held", "@team/review"]
        assert [each.version for each in index.flows[1].versions] == VERSIONS
        kept = client.flowverses.install("@team/review", "v1.0.0")
        assert [(one.flow, one.version) for one in kept.installed] == [
            ("@team/review", "v1.0.0")
        ]
        assert [(one.flow, one.was, one.to) for one in kept.updates] == [
            ("@team/review", "v1.0.0", "v1.1.0")
        ]
        assert client.flowverses.install("@team/review").updates == ()
        forked = client.flows.fork(here, "@team/review")
        assert forked.at.startswith(here)
        assert forked.name == "@local/review"
        assert client.flowverses.fetch("team").said == "fetched team"
        assert client.flowverses.uninstall("@team/review").installed == ()
        assert [one.name for one in client.flowverses.remove("team").verses] == [
            "official"
        ]
        with pytest.raises(Refused, match="There is no flowverse team") as refused:
            client.flowverses.get("team")
        assert refused.value.code == 404

        added = client.workspaces.add(str(team.parent), here)
        assert added.kept == str(team.parent.resolve())
        assert [one.path for one in added.workspaces] == [here, added.kept]
        assert added.workspaces[0].here
        assert [
            one.path for one in client.workspaces.forget(added.kept).workspaces
        ] == [here]
        assert [one.path for one in client.workspaces.list(here).workspaces] == [here]

        found = client.paths.list(here, hidden=True)
        assert found.whole == here
        assert [(one.name, one.dir) for one in found.entries] == [(".hmz", True)]
        assert client.paths.complete(f"{here}/.h") == [f"{here}/.hmz/"]


def test_the_sdk_flows_and_flowverses_are_the_daemons(
    team: Path, workspace: Path
) -> None:
    from hmz.sdk import Hmz

    hmz = Hmz(workspace)
    assert [(one.whose, one.name) for one in hmz.flows.all()] == [
        ("local", "@local/tells")
    ]
    assert hmz.flows.about("@local/tells") == "Tells a story, a round at a time."
    assert [role.name for role in hmz.flows.declared("@local/tells").agents] == [
        "teller"
    ]
    assert hmz.flows.resumes("@local/tells") is False
    assert hmz.flows.running() == ()
    with pytest.raises(Refused) as refused:
        hmz.flows.declared("nothing")
    assert refused.value.code == 404

    verses = hmz.verses
    assert verses is hmz.flows.verses
    assert [one.name for one in verses.all()] == ["official", "local", "user"]
    added = verses.add(str(team), "team")
    assert (added.name, added.fixed) == ("team", False)
    assert verses.whence(added) == str(team)
    index = verses.index("team")
    assert [one.id for one in index.flows] == ["held", "review"]
    review = index.find("review")
    assert review is not None
    newest = review.default()
    assert newest is not None
    assert (newest.version, newest.semver, newest.prerelease) == ("v1.1.0", True, False)
    assert len(newest.commit) == 40
    assert review.url == f"git+file://{team.parent / 'flows.git'}#review"
    first = review.version("v1.0.0")
    assert first is not None
    assert tuple(verses.index("nobody")) == ("nobody", (), (), "")

    (installed,) = verses.install("@team/review", "v1.0.0")
    assert (installed.called, installed.verse, installed.id, installed.path) == (
        "@team/review",
        "team",
        "review",
        "review",
    )
    assert installed.commit == first.commit
    assert verses.installed() == [installed]
    (newer,) = verses.updates()
    assert (newer.installed, newer.version) == (installed, "v1.1.0")
    assert [one.name for one in verses.holds(added)] == ["@team/review"]

    at = hmz.flows.fork("@team/review")
    assert at.startswith(str(workspace / ".hmz" / "flows"))
    with pytest.raises(Refused):
        hmz.flows.fork("nothing")

    assert verses.fetch("team").name == "team"
    assert verses.edited(added) is False
    assert verses.uninstall("@team/review") is True
    assert verses.uninstall("@team/review") is False
    assert verses.remove("team") is True
    assert verses.remove("team") is False
    with pytest.raises(Refused):
        verses.remove("official")


def test_the_new_fields_of_the_flowverses_are_on_the_wire(team: Path) -> None:
    with Client.local() as client:
        client.call("flowverses.add", {"url": str(team), "name": "team"})
        (verse,) = [
            one
            for one in client.call("flowverses.list", {})["verses"]
            if one["name"] == "team"
        ]
        assert verse["error"] == ""
        held, review = client.call("flowverses.get", {"name": "team"})["flows"]
        assert held["versions"] == [
            {
                "version": "current",
                "semver": False,
                "prerelease": False,
                "ref": "",
                "commit": "",
            }
        ]
        version = review["versions"][1]
        assert {key: version[key] for key in ("version", "semver", "prerelease")} == {
            "version": "v1.1.0",
            "semver": True,
            "prerelease": False,
        }
        assert len(version["commit"]) == 40

        done = client.call("flowverses.install", {"flow": "@team/review"})
        (touched,) = done["touched"]
        assert touched == done["installed"][0]
        assert {key: touched[key] for key in ("flow", "id", "version", "path")} == {
            "flow": "@team/review",
            "id": "review",
            "version": "v1.1.0",
            "path": "review",
        }
        assert touched["commit"] == version["commit"]
        assert touched["skills"] == {}
        assert "touched" not in client.call("flowverses.fetch", {"name": "team"})
        client.call("flowverses.remove", {"name": "team"})
