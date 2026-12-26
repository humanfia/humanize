"""The daemon's flows family over its socket, as a client calls it.

`flows.*`, `paths.*` and `notices.*`: the flows and backends of a workspace, `flows.check`
refusing what `hmz run` refuses in the same words, `-a` and `-e` read in the workspace named,
a directory listed, and notices followed, dropped and taken up again from the last one heard.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import threading
from typing import TYPE_CHECKING, Any

import pytest

from hmz.cli import main
from hmz.sdk import Hmz
from hmz.sdk._internal.errors import FlowException
from hmz.sdk._internal.rpc import (
    Call,
    Code,
    Dispatcher,
    RpcError,
)
from tests.support.doubles_core import AGENT, MODEL, declare, install, started
from tests.support.doubles_daemon import dialed, until, written

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


pytestmark = pytest.mark.usefixtures("daemon", "loops")

#: An agent run as an account nobody made.
NOBODY = f"claude@nobody/{MODEL}"


class Client:
    """A session with the daemon, and what it was sent."""

    def __init__(self) -> None:
        self.told: list[dict[str, Any]] = []
        self.heard = threading.Condition()
        listening = Dispatcher()
        listening.register("notices.event", self._told)
        self.peer = dialed(serving=listening)

    def call(self, method: str, **params: Any) -> Any:
        return self.peer.call(method, params, timeout=30)

    def refused(self, method: str, **params: Any) -> RpcError:
        with pytest.raises(RpcError) as refused:
            self.call(method, **params)
        return refused.value

    def notices(self, count: int) -> list[dict[str, Any]]:
        """Waits for `count` notices in all to have been sent, and answers them."""
        with self.heard:
            assert self.heard.wait_for(lambda: len(self.told) >= count, 10)
            return list(self.told)

    def close(self) -> None:
        self.peer.close()

    def _told(self, call: Call) -> None:
        with self.heard:
            self.told.append(call.params)
            self.heard.notify_all()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return install(tmp_path, monkeypatch)


@pytest.fixture
def client(project: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Client]:
    # Called from elsewhere: the workspace a call names is where it is about.
    monkeypatch.chdir(project.parent)
    made = Client()
    yield made
    made.close()


def _run_refuses(project: Path, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    """What `hmz run` prints after `hmz run: error: ` for a line, run in the workspace."""
    with contextlib.chdir(project), pytest.raises(SystemExit) as stopped:
        main(["run", *argv])
    assert stopped.value.code == 2
    said = capsys.readouterr().err.strip()
    assert said.startswith("hmz run: error: ")
    return said.removeprefix("hmz run: error: ")


def test_a_workspace_lists_its_flows_and_the_backends_installed(
    client: Client, project: Path
) -> None:
    listed = client.call("flows.list", workspace=str(project))
    names = {one["name"] for one in listed["flows"]}
    assert {"goal", "ralph_loop"} <= names
    # A chat is no flow, and is not offered as one (Section 17.1 of daemon/agents.md).
    assert "chat" not in names
    assert listed["running"] == []

    goal = client.call("flows.get", workspace=str(project), name="goal")
    assert goal["name"] == "goal"
    assert "worker" in [one["name"] for one in goal["agents"]]

    backends = client.call("flows.backends")
    assert set(backends) == {"clis", "installable", "adding", "envs", "swarms"}
    assert "claude" in backends["clis"]
    assert isinstance(backends["clis"]["claude"]["ready"], bool)
    assert backends["adding"]["claude"]

    missing = client.refused("flows.get", workspace=str(project), name="./elsewhere")
    assert missing.code == Code.NOT_FOUND
    assert missing.message == "./elsewhere is not a flow on offer here."

    relative = client.refused("flows.list", workspace="project")
    assert relative.code == Code.REFUSED
    assert relative.message == "Say the workspace as a whole path, not project."


#: A flow of the workspace's own whose one environment asks for a machine with a GPU.
_SIZED = """
from hmz.flows import (
    Agent, AgentCollection, Env, EnvCollection, FlowContext, FlowParams, GPUEnvMixin,
    ShellEnvMixin, flow,
)


class Agents(AgentCollection):
    coder: Agent


class Box(Env, ShellEnvMixin, GPUEnvMixin):
    gpu_count = 2
    gpu_memory = 24 << 30


class Envs(EnvCollection):
    box: Box


@flow(agents=Agents, envs=Envs, params=FlowParams)
async def sized(
    task: str, *, agents: Agents, envs: Envs, params: FlowParams, ctx: FlowContext
) -> None:
    pass
"""


def test_a_missing_install_is_explained_before_the_workspace_copy(
    client: Client, project: Path, tmp_path: Path
) -> None:
    catalog = tmp_path / "catalog"
    local = project / ".hmz" / "flows"
    for root in (catalog / "flows", local):
        (root / "sized").mkdir(parents=True)
        declare(root / "sized", _SIZED)
    (catalog / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "Team"\nflows = "flows"\n'
    )
    (local / "team").mkdir()
    (local / "team" / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "{catalog}"\n'
    )
    for method, params in (
        ("flows.get", {"name": "sized"}),
        ("flows.params", {"flow": "sized"}),
        ("flows.setup", {"flow": "sized", "idem": "setup"}),
    ):
        refused = client.refused(method, workspace=str(project), **params)
        assert refused.code == Code.NOT_FOUND
        assert refused.message.index("flowverse team") < refused.message.index(
            "@local/sized"
        )


def test_parsing_options_loads_no_flow_and_only_an_explicit_name_selects_a_project_flow(
    client: Client, project: Path
) -> None:
    local = project / ".hmz" / "flows" / "sized"
    local.mkdir(parents=True)
    marker = project / "loaded"
    (local / "__init__.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).touch()\n" + _SIZED
    )
    declare(local, _SIZED)
    workspace = str(project)
    read = client.call("flows.parse", workspace=workspace, agents=[f"coder={AGENT}"])
    assert read["agents"][0]["role"] == "coder"
    assert (
        client.refused("flows.parse", workspace=workspace, flow="@local/sized").code
        == Code.INVALID_PARAMS
    )
    for method, field, code in (
        ("flows.get", "name", Code.NOT_FOUND),
        ("flows.params", "flow", Code.NOT_FOUND),
        ("flows.check", "flow", Code.REFUSED),
    ):
        refused = client.refused(method, workspace=workspace, **{field: "sized"})
        assert refused.code == code
        assert "@local/sized" in refused.message
    assert not marker.exists()
    client.call("flows.get", workspace=workspace, name="@local/sized")
    assert marker.exists()


def test_an_environment_role_says_what_it_grants_and_the_memory_of_each_gpu(
    client: Client, project: Path
) -> None:
    flows_dir = project / ".hmz" / "flows"
    (flows_dir / "sized").mkdir(parents=True, exist_ok=True)
    (flows_dir / "sized" / "__init__.py").write_text(_SIZED)
    declare(flows_dir / "sized", _SIZED)

    declared = client.call("flows.get", workspace=str(project), name="@local/sized")

    (box,) = declared["envs"]
    assert box["name"] == "box"
    assert box["gpu"] == 2
    assert box["gpu_memory"] == 24 << 30
    # What it may do there; what it asks of the machine is said apart, above.
    assert box["capabilities"] == ["ShellEnvMixin"]


def test_backends_say_which_cli_is_fallen_back_on_in_the_workspace_named(
    client: Client, project: Path
) -> None:
    here = client.call("flows.backends", workspace=str(project))
    # An installed CLI on the path is one somebody chose to run agents on, wherever it runs.
    assert here["clis"]["claude"]["ready"] is True
    assert client.call("flows.backends")["clis"]["claude"]["ready"] is True
    # Every CLI hmz drives says what adds it, whichever workspace is named.
    assert here["adding"] == client.call("flows.backends")["adding"]

    relative = client.refused("flows.backends", workspace="project")
    assert relative.code == Code.REFUSED


def test_flows_are_read_with_no_workspace_and_for_one_since_removed(
    client: Client, project: Path, tmp_path: Path
) -> None:
    client.call("flows.fork", workspace=str(project), flow="goal")
    listed = client.call("flows.list", workspace=str(project))["flows"]
    assert "local" in {one["whose"] for one in listed}
    mine = next(one["name"] for one in listed if one["whose"] == "local")

    # Naming no workspace reads what is on offer whatever the project: none of its own.
    bare = client.call("flows.list")
    assert set(bare) == {"flows", "flow", "skipped", "running"}
    assert {"goal", "ralph_loop"} <= {one["name"] for one in bare["flows"]}
    assert "local" not in {one["whose"] for one in bare["flows"]}
    assert client.call("flows.get", name="goal")["name"] == "goal"
    assert client.call("flows.get", workspace=str(project), name=mine)["name"] == mine
    assert client.refused("flows.get", name=mine).code == Code.NOT_FOUND

    # A directory since removed is a workspace with no flows of its own, not a refusal.
    gone = tmp_path / "gone"
    removed = client.call("flows.list", workspace=str(gone))
    assert {"goal", "ralph_loop"} <= {one["name"] for one in removed["flows"]}
    assert "local" not in {one["whose"] for one in removed["flows"]}
    assert client.call("flows.get", workspace=str(gone), name="goal")["name"] == "goal"
    for method in ("flows.fork", "flows.setup", "flows.check"):
        missing = client.refused(method, workspace=str(gone), flow="goal")
        assert missing.code == Code.NOT_FOUND
        assert missing.message == f"There is no directory {gone}."


#: A flow whose param, and what it writes down as it runs, are of a module beside it.
_EDITED = """
from pathlib import Path

from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow

from .words import SIZE


class Params(FlowParams):
    size: int = SIZE


@flow(agents=AgentCollection, envs=EnvCollection, params=Params)
async def edited(task, *, agents, envs, params, ctx):
    \"\"\"It is number 1.\"\"\"
    Path("ran").write_text(f"{SIZE} {params.size}")
"""


def test_a_flow_edited_between_two_questions_is_asked_as_it_is_now(
    client: Client, project: Path
) -> None:
    flows = project / ".hmz" / "flows"
    flows.mkdir(parents=True)
    written(flows, "edited", _EDITED)
    at = flows / "edited"
    manifest = at / "hmz.toml"
    said = manifest.read_text().splitlines()
    # Described by its function alone.
    kept = [one for one in said if not one.startswith("description")]
    manifest.write_text("\n".join(kept))

    def edits(number: int) -> None:
        # Of one length and one time each, as two edits within a second are.
        for name, text in (
            ("words.py", f"SIZE = {number}\n"),
            ("__init__.py", _EDITED.replace("number 1", f"number {number}")),
        ):
            (at / name).write_text(text)
            os.utime(at / name, (1_000_000_000, 1_000_000_000))

    named = {"workspace": str(project), "flow": "@local/edited"}
    for number in (1, 2, 3):
        edits(number)
        got = client.call("flows.get", workspace=str(project), name="@local/edited")
        assert got["description"] == f"It is number {number}."
        assert got["params"]["properties"]["size"]["default"] == number
        assert client.call("flows.params", **named, params={})["params"] == {
            "size": number
        }
        checked = client.call("flows.check", **named, budget={"cost": 1})
        assert checked["declared"]["description"] == f"It is number {number}."

    # What a check was told is not gone by once the flow is another.
    edits(4)
    Hmz(project).run("@local/edited", "x", budget={"cost": 1}).run()
    assert (project / "ran").read_text() == "4 4"


def test_a_line_checks_as_hmz_run_would_without_starting_anything(
    client: Client, project: Path, tmp_path: Path
) -> None:
    checked = client.call(
        "flows.check",
        workspace=str(project),
        flow="goal",
        agents={"worker": AGENT},
        # A limit every model can be held to, priced or not.
        budget={"duration": 3600},
    )

    assert checked["flow"] == "goal"
    # A check says nothing of chats, which are no flows.
    assert "chats" not in checked
    assert checked["names"]["worker"]
    assert checked["declared"]["name"] == "goal"
    assert checked["unreadable"] == ""
    assert not started(tmp_path)


def test_a_relative_path_names_a_flow_of_the_workspace_the_call_names(
    client: Client, project: Path
) -> None:
    # The daemon is run in one directory and holds every workspace of its machine,
    # so `./done` is the workspace's and not the daemon's.
    (project / "done").mkdir()
    done = (
        "from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow\n\n\n"
        "@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)\n"
        "async def done(task, *, agents, envs, params, ctx):\n"
        '    return "did " + task\n'
    )
    (project / "done" / "__init__.py").write_text(done)
    declare(project / "done", done)

    checked = client.call(
        "flows.check", workspace=str(project), flow="./done", budget={"duration": 3600}
    )

    assert checked["flow"] == "./done"
    assert checked["ref"] == "done:done"


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (
            ["-f", "ralph_loop", "-a", f"agent={AGENT}", "work"],
            {"flow": "ralph_loop", "agents": {"agent": AGENT}},
        ),
        (
            [
                "-f",
                "goal",
                "-a",
                f"worker={AGENT},stranger={AGENT}",
                "-p",
                "budget.cost=1",
                "hello",
            ],
            {
                "flow": "goal",
                "agents": {"worker": AGENT, "stranger": AGENT},
                "budget": {"cost": 1},
            },
        ),
        (
            ["-f", "goal", "-a", f"worker={NOBODY}", "-p", "budget.cost=1", "hello"],
            {"flow": "goal", "agents": {"worker": NOBODY}, "budget": {"cost": 1}},
        ),
        (
            ["-f", "./no_such_flow", "-p", "budget.cost=1", "work"],
            {"flow": "./no_such_flow", "budget": {"cost": 1}},
        ),
        (
            [
                "-f",
                "goal",
                "-a",
                f"worker={AGENT}",
                "-p",
                "budget.cost=1",
                "--backup",
                "nowhere",
                "x",
            ],
            {
                "flow": "goal",
                "agents": {"worker": AGENT},
                "budget": {"cost": 1},
                "backup": ["nowhere"],
            },
        ),
    ],
)
def test_a_line_is_refused_in_the_words_hmz_run_refuses_it(
    client: Client,
    project: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    said: dict[str, Any],
) -> None:
    refused = client.refused("flows.check", workspace=str(project), **said)

    assert refused.code == Code.REFUSED
    assert refused.message == _run_refuses(project, capsys, *argv)
    assert not started(tmp_path)


def test_specs_use_the_named_workspace_for_install_hints_and_require_an_active_driver(
    client: Client, project: Path
) -> None:
    toy = project / ".hmz" / "envdrivers" / "toy"
    toy.mkdir(parents=True)
    (toy / "hmz.toml").write_text(
        'format = "0"\ntype = "env-driver"\nid = "toy"\nname = "Toy"\n'
        'dependencies = []\n\n[driver]\nobject = "toy_driver:Toy"\n'
        'env-mixins = ["image"]\npool = "compute"\nhere-default = true\n'
    )
    (toy / "toy_driver.py").write_text("class Toy:\n    pass\n")
    line = {"agents": [f"worker={AGENT}"], "envs": ["box=toy/srv"]}

    path = str(toy.resolve())
    refused = client.refused("flows.parse", workspace=str(project), **line)
    assert refused.code == Code.REFUSED
    assert f"hmz driver env install {shlex.quote(path)}" in refused.message
    home = client.refused("flows.parse", **line)
    assert home.code == Code.REFUSED
    assert path not in home.message

    client.call("envdrivers.install", source=path)
    read = client.call("flows.parse", workspace=str(project), **line)

    assert [one["role"] for one in read["agents"]] == ["worker"]
    assert read["envs"] == [
        {"role": "box", "driver": "toy", "provider": "", "workdir": "/srv"}
    ]
    for workspace in ("", "project"):
        assert client.refused("flows.parse", workspace=workspace).code == Code.REFUSED


def test_a_directory_is_listed_and_a_typed_path_completed(
    client: Client, project: Path
) -> None:
    (project / "src").mkdir()
    (project / "README").write_text("")

    listed = client.call("paths.list", at=str(project), files=True)
    assert listed["whole"] == str(project.resolve())
    assert [one["name"] for one in listed["entries"]] == ["src", "README"]

    completed = client.call("paths.complete", typed=f"{project}/s")
    assert completed == {"paths": [f"{project}/src/"]}

    gone = client.refused("paths.list", at=str(project / "nowhere"))
    assert gone.code == Code.NOT_FOUND


def test_a_workspace_is_written_down_and_forgotten(
    client: Client, project: Path, tmp_path: Path
) -> None:
    kept = client.call("workspaces.add", workspace=str(project), here=str(tmp_path))
    assert kept["kept"] == str(project.resolve())
    assert kept["here"] == str(tmp_path.resolve())
    rows = {one["path"]: one for one in kept["workspaces"]}
    assert rows[str(project.resolve())]["there"] is True
    assert kept["workspaces"][0]["here"] is True

    client.call("workspaces.forget", workspace=str(project))
    listed = client.call("workspaces.list")
    assert str(project.resolve()) not in {one["path"] for one in listed["workspaces"]}

    gone = client.refused("workspaces.add", workspace=str(project / "nowhere"))
    assert gone.code == Code.NOT_FOUND

    verses = client.call("flowverses.list")
    assert set(verses) == {"verses", "installed", "updates", "skipped"}
    official = verses["verses"][0]
    assert (official["name"], official["source"], official["origin"]) == (
        "official",
        "git",
        "builtin",
    )
    unknown = client.refused("flowverses.get", name="nowhere")
    assert unknown.code == Code.NOT_FOUND
    assert unknown.message == "There is no flowverse nowhere."


#: A flow of no agents, which ends done, or failed where its task says to.
_QUICK = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def quick(task, *, agents, envs, params, ctx):
    if task.startswith("fail"):
        raise RuntimeError("it broke")
"""


def _ran(project: Path, task: str) -> str:
    """Runs `quick` on a task to its end, and names its epic."""
    run = Hmz(project).run("./quick", task, budget={"cost": 1})
    with contextlib.suppress(FlowException, RuntimeError):
        run.run()
    assert run.epic is not None
    return run.epic


def test_notices_are_followed_dropped_and_taken_up_after_the_last_heard(
    project: Path,
) -> None:
    written(project, "quick", _QUICK)
    first = Client()
    try:
        opened = first.call("notices.subscribe")
        epics = [_ran(project, "win"), _ran(project, "fail it")]
        told = first.notices(2)
    finally:
        first.close()

    assert [one["sub"] for one in told] == [opened["sub"]] * 2
    assert [(one["notice"]["epic"], one["notice"]["kind"]) for one in told] == [
        (epics[0], "done"),
        (epics[1], "failed"),
    ]
    assert opened["last"] < told[0]["notice"]["id"] < told[1]["notice"]["id"]

    # Said while nobody follows, and sent first to whoever takes it up after the last heard.
    epics.append(_ran(project, "win again"))
    again = Client()
    try:
        heard = told[1]["notice"]["id"]
        assert until(lambda: again.call("notices.list", after=heard)["notices"])
        resumed = again.call("notices.subscribe", after=heard)
        (third,) = again.notices(1)
        assert third["sub"] == resumed["sub"]
        assert third["notice"]["epic"] == epics[2]
        assert resumed["last"] == third["notice"]["id"]
        kept = again.call("notices.list", after=told[0]["notice"]["id"])
        assert [one["epic"] for one in kept["notices"]] == epics[1:]

        assert again.call("notices.unsubscribe", sub=resumed["sub"]) == {}
        unknown = again.refused("notices.unsubscribe", sub=resumed["sub"])
        assert unknown.code == Code.UNKNOWN_SUBSCRIPTION
        assert unknown.message == f"There is no subscription {resumed['sub']}."
    finally:
        again.close()
