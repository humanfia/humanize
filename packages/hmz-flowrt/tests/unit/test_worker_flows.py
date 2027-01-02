"""What a flow worker says of a flow, and how it runs one and the flows it calls."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import struct
from typing import TYPE_CHECKING

import pytest

from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    handle,
    package,
    seeded,
    started,
    value,
)

if TYPE_CHECKING:
    import random
    from pathlib import Path
    from typing import Any

NOTHING = "agents: AgentCollection, envs: EnvCollection, params: FlowParams"

#: One of everything a flow declares.
WHOLE = """
class Ticket(pydantic.BaseModel):
    title: str = pydantic.Field(description="What it says.")
def file(ticket: Ticket): return ticket.title
def ping(): return None

class Coder(Agent, SteeringAgentMixin):
    permission = Permission(preset="read-only", network=False)
    skills = ("review", "./own")
    tools = (
        ReflectiveTool("file", "Files one.", file, Ticket),
        ReflectiveTool("ping", "Pings.", ping),
        ReflectiveTool("tix", "Files tickets.", file, Ticket, mode="cli"),
    )
    default_agent = "claude/opus"
class Agents(AgentCollection):
    coder: Coder
    team: list[Agent]
    person: NotRequired[Outworlder]
class Box(Env, CPUEnvMixin, MemoryEnvMixin, ShellEnvMixin):
    _cpu_count = 2
    _memory = 1 << 30
class Work(LocalEnv, ShellEnvMixin): ...
class Envs(EnvCollection):
    work: Work
    box: NotRequired[Box]
class Pools(EnvPoolCollection):
    boxes: EnvPool[Box]
class Params(FlowParams):
    rounds: list[int] = pydantic.Field([1], description="How many.")
    key: pydantic.SecretStr | None = pydantic.Field(None, title="The key")
"""


# -------------------------------------------------------------------------- describe, params


def test_a_flow_is_described_as_it_declares_itself(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        WHOLE
        + """
@flow(hidden=True, resumable=True, env=Work)
async def main(task, *, agents: Agents, envs: Envs, params: Params, pools: Pools, ctx):
    \"\"\"Does the whole of it.

    And more.
    \"\"\"
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = daemon.call("flow.describe", at=str(at), entry="main").result()
    # A package named by a path is known by its whole path, links resolved.
    assert said["ref"] == f"{os.path.realpath(at)}:main"
    # What its files came to as it was read, for a package in no checkout.
    assert re.fullmatch("[0-9a-f]{32}", said["files"])
    assert said["name"] == "main"
    assert said["description"] == "Does the whole of it."
    assert said["hidden"] is said["resumable"] is True
    assert said["at"] == str(at)
    params = said["params"]["properties"]
    assert params["rounds"]["description"] == "How many."
    # A title the flow wrote is told, and none is made up out of a name.
    assert (params["key"]["title"], "title" in params["rounds"]) == ("The key", False)
    coder, team, person = said["agents"]
    assert coder["capabilities"] == ["SteeringAgentMixin"]
    assert coder["permission"] == {
        "preset": "read-only",
        "network": False,
        "granular": [],
    }
    assert coder["skills"] == ["review", "./own"]
    assert coder["default_agent"] == "claude/opus"
    tool, ping, program = coder["tools"]
    assert tool["takes"]["properties"]["title"]["description"] == "What it says."
    assert ping["takes"] == {"type": "object", "properties": {}}
    assert program == {"name": "tix", "about": "Files tickets.", "mode": "cli"}
    assert (team["multiple"], team["required"], person["required"]) == (
        True,
        True,
        False,
    )
    assert person["outworlder"] is True
    work, box = said["envs"]
    assert (work["local"], work["required"]) == (True, True)
    assert box["amounts"] == {"cpu_count": 2, "memory": 1 << 30}
    (pool,) = said["pools"]
    assert pool["env"]["amounts"] == {"cpu_count": 2, "memory": 1 << 30}
    assert said["flow_env"]["local"] is True


def test_what_a_flow_wants_and_prefers_of_its_machines_is_described(
    tmp_path: Path,
) -> None:
    """Of the machine it runs on, of each of its own and of an agent."""
    at = package(
        tmp_path / "demo",
        """
class Gpu(LocalEnv, GPUEnvMixin):
    default_env = "ssh@big"
    _gpu_count = 2
class Desk(LocalEnv, ShellEnvMixin):
    default_env = "local/desk"
class Box(Env, ShellEnvMixin):
    default_env = "docker@one/w"
class Envs(EnvCollection):
    box: Box
    plain: Env
class Coder(Agent):
    default_agent = "claude/opus:high"
class Agents(AgentCollection):
    coder: Coder
@flow(env=Gpu)
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams):
    wants = load(":main").expected_flow_env
    return [wants.__name__, GPUEnvMixin in wants.__mro__, wants._gpu_count,
            wants.default_env]
class Desks(EnvCollection):
    desk: Desk
@flow
async def desk(task, *, agents: AgentCollection, envs: Desks, params: FlowParams): ...
""",
        main="__init__:main",
        desk="__init__:desk",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = daemon.call("flow.describe", at=str(at), entry="main").result()
        desk = daemon.call("flow.describe", at=str(at), entry="desk").result()
        run = started(
            daemon, at, agents={"coder": "a0"}, envs={"box": "e1", "plain": "e2"}
        )
        assert run.result() == {"value": ["Gpu", True, 2, "ssh@big"]}
    wants = said["flow_env"]
    assert (wants["local"], wants["default_env"]) == (True, "ssh@big")
    assert wants["amounts"] == {"gpu_count": 2}
    box, plain = said["envs"]
    assert box["default_env"] == "docker@one/w"
    assert plain.get("default_env") is None
    assert said["agents"][0]["default_agent"] == "claude/opus:high"
    assert desk["envs"][0]["default_env"] == "local/desk"


def test_the_harness_of_a_driver_somebody_installed_is_what_the_driver_says(
    tmp_path: Path,
) -> None:
    """Its mixins and its modes are its own, and so are a role's typed by it."""
    asked: list[Any] = []

    def drivers(ask: Ask) -> Any:
        asked.append(ask.params)
        return {
            "agent_mixins": ["ForkInPlaceAgentMixin"],
            "reflective": ["cli"],
            "environment": False,
        }

    at = package(
        tmp_path / "demo",
        f"""
echo = HarnessKind("echo-cli")
class Agents(AgentCollection):
    coder: HARNESS_AGENTS[echo]
print("takes", sorted(REFLECTIVE_MODES[echo]), echo in tuple(HarnessKind))
@flow
async def main(task, *, {NOTHING.replace("AgentCollection", "Agents")}): ...
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["driver.get"] = drivers
        said = daemon.call("flow.describe", at=str(at), entry="main").result()
        assert "takes ['cli'] False" in worker.log
    (coder,) = said["agents"]
    assert coder["harness"] == "echo-cli"
    assert coder["capabilities"] == ["ForkInPlaceAgentMixin"]
    assert {"type": "harness", "id": "echo-cli"} in asked


def test_every_mixin_an_environment_is_declared_with_is_told(tmp_path: Path) -> None:
    """Those of its machine too, of a role, of a pool's and of the flow's own."""
    at = package(
        tmp_path / "demo",
        f"""
class Box(Env, ShellEnvMixin, AcceleratedEnvMixin, ImageEnvMixin): ...
class Work(LocalEnv, ImageEnvMixin): ...
class Envs(EnvCollection):
    box: Box
class Pools(EnvPoolCollection):
    boxes: EnvPool[Box]
@flow(env=Work)
async def main(task, *, {NOTHING.replace("envs: EnvCollection", "envs: Envs")}, pools: Pools): ...
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = daemon.call("flow.describe", at=str(at), entry="main").result()
    box = [
        "CPUEnvMixin",
        "GPUEnvMixin",
        "ImageEnvMixin",
        "MemoryEnvMixin",
        "ShellEnvMixin",
    ]
    assert said["envs"][0]["capabilities"] == box
    assert said["pools"][0]["env"]["capabilities"] == box
    assert "ImageEnvMixin" in said["flow_env"]["capabilities"]


def test_the_manifest_says_what_a_flow_is_shown_as(tmp_path: Path) -> None:
    at = package(tmp_path / "demo", f"@flow\nasync def main(task, *, {NOTHING}): ...")
    manifest = at / "hmz.toml"
    text = manifest.read_text().replace(
        "[entries.main]\n", '[entries.main]\nname = "Shown"\n'
    )
    manifest.write_text('description = "All of it"\n' + text)
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = daemon.call("flow.describe", at=str(at), entry="main").result()
        assert (said["name"], said["description"]) == ("Shown", "All of it")


@pytest.mark.parametrize(
    ("entry", "source", "kind", "says"),
    [
        (
            "other",
            f"@flow\nasync def main(task, *, {NOTHING}): ...",
            "FlowNotFound",
            "main",
        ),
        ("main", "main = 3", "FlowDefinitionError", "@flow"),
        ("main", "", "FlowDefinitionError", "not there"),
        ("main", "raise ValueError('at import')", "FlowDefinitionError", "at import"),
        ("main", "raise SessionError('its own')", "SessionError", "its own"),
        (
            "main",
            (
                "class A(AgentCollection):\n    x: Missing\n"
                "@flow\nasync def main(task: str, agents: A): ..."
            ),
            "FlowDefinitionError",
            "Missing",
        ),
        (
            "main",
            (
                "class W(Env, ShellEnvMixin): ...\n"
                "@flow(env=W)\nasync def main(task: str): ..."
            ),
            "FlowDefinitionError",
            "LocalEnv",
        ),
        (
            "main",
            (
                "class W(LocalEnv, GPUEnvMixin): ...\n"
                "class O(LocalEnv, BashEnvMixin): ...\n"
                "class E(EnvCollection):\n    here: O\n"
                "@flow(env=W)\nasync def main(task: str, envs: E): ..."
            ),
            "FlowDefinitionError",
            "conflicts",
        ),
        (
            "main",
            (
                "class P(EnvPoolCollection): ...\n@flow(agents=AgentCollection, "
                "envs=EnvCollection, params=FlowParams, pools=P)\n"
                "async def main(task, *, agents, envs, params, ctx): ..."
            ),
            "FlowDefinitionError",
            "`pools`",
        ),
        (
            "main",
            "@flow(pools=dict)\nasync def main(task: str, *, pools): ...",
            "FlowDefinitionError",
            "not an EnvPoolCollection",
        ),
        (
            "main",
            (
                "class P(EnvPoolCollection):\n    boxes: LocalEnv\n"
                "@flow(pools=P)\nasync def main(task: str, *, pools): ..."
            ),
            "FlowDefinitionError",
            "not an EnvPool of one",
        ),
    ],
)
def test_a_flow_that_is_none_is_refused(
    tmp_path: Path, entry: str, source: str, kind: str, says: str
) -> None:
    at = package(tmp_path / "demo", source)
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        asked: list[tuple[str, dict[str, Any]]] = [("flow.describe", {})]
        # What a role declares is no part of what its params are.
        if says not in ("Missing", "conflicts", "not an EnvPool of one"):
            asked.append(("flow.params", {"params": {}}))
        for method, more in asked:
            with pytest.raises(Failed, match=says) as failed:
                daemon.call(method, at=str(at), entry=entry, **more).result()
            assert failed.value.kind == kind


def test_params_are_checked_and_written_as_the_model_does(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        """
class Params(FlowParams):
    rounds: list[int] = [1]
    key: pydantic.SecretStr | None = None
    ratio: float = 1.5
    @pydantic.field_validator("rounds")
    @classmethod
    def few(cls, value):
        if len(value) > 3: raise ValueError("too many")
        return value
@flow
async def main(task, *, agents: AgentCollection, envs: EnvCollection, params: Params):
    return [params.rounds, params.key.get_secret_value()]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):

        def params(**said: Any) -> Any:
            return daemon.call(
                "flow.params", at=str(at), entry="main", params=said
            ).result()["params"]

        assert params(rounds="[1, 2]") == {"rounds": [1, 2], "key": None, "ratio": 1.5}
        assert params(key="abc", ratio="2")["key"] == "**********"
        for said, path, message in (
            ({"other": 1}, ["other"], "Extra"),
            ({"rounds": "[1,"}, ["rounds"], "list"),
            ({"rounds": [1, "x"]}, ["rounds", 1], "integer"),
            ({"rounds": [1, 2, 3, 4]}, ["rounds"], "too many"),
        ):
            with pytest.raises(Failed) as failed:
                params(**said)
            assert failed.value.kind == "ParamsError"
            (fault,) = failed.value.data["errors"]
            assert fault["path"] == path
            assert message in fault["message"]
        run = started(daemon, at, params={"rounds": "[4]", "key": "abc"})
        assert run.result() == {"value": [[4], "abc"]}


def test_a_param_that_is_refused_is_said_nowhere(tmp_path: Path) -> None:
    """One that is a secret among them."""
    at = package(
        tmp_path / "demo",
        """
class Keys(FlowParams):
    key: pydantic.SecretStr = pydantic.Field(min_length=9)
    @pydantic.model_validator(mode="after")
    def whole(self):
        raise ValueError("not these")
@flow
async def main(task: str, params: Keys): ...
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        for given in ("hunter2", "hunter2hunter2"):
            with pytest.raises(Failed) as failed:
                daemon.call(
                    "flow.params", at=str(at), entry="main", params={"key": given}
                ).result()
            assert failed.value.kind == "ParamsError"
            assert "validation error for Keys" in failed.value.message
            assert "hunter2" not in failed.value.message + str(failed.value.data)
        with pytest.raises(Failed) as failed:
            started(daemon, at, params={"key": "hunter2"}).result()
        assert "hunter2" not in failed.value.message + str(failed.value.data)


def test_a_flow_of_format_1_need_not_say_what_it_is_called(tmp_path: Path) -> None:
    """REQ-FLOW-012."""
    at = package(tmp_path / "demo", "@flow\nasync def main(task: str): return task\n")
    said = 'format = "1"\ntype = "flow"\nexec.command = ["x"]\n'
    (at / "hmz.toml").write_text(said + "[entries.main]\n", "utf-8")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at).result() == {"value": "the task"}
        spec = daemon.call("flow.describe", at=str(at), entry="main").result()
        assert spec["name"] == "main"
        (at / "hmz.toml").write_text(said, "utf-8")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        with pytest.raises(Failed, match=r"hmz\.toml has none") as failed:
            started(daemon, at).result()
        assert failed.value.kind == "FlowNotFound"


# --------------------------------------------------------------------------------- subflows


def test_a_subflow_runs_here_and_hands_back_the_very_object(tmp_path: Path) -> None:
    """A flow of an id, fetched as it is called."""
    root = tmp_path / "checkout"
    other = package(
        root / "other",
        "class Odd: ...\nODD = Odd()\n"
        f"@flow\nasync def main(task, *, {NOTHING}, ctx):\n"
        "    if task == 'raise': raise KeyError(ODD)\n"
        "    return ODD\n",
    )
    at = package(
        tmp_path / "demo",
        f"""
import sys
sub = load("git.test/team/flows//other:main")
@flow
async def main(task, *, {NOTHING}):
    given = {{"agents": {{}}, "envs": {{}}, "params": {{}}}}
    value = await sub("x", **given)
    same = value is sys.modules[type(value).__module__].ODD
    try:
        await sub("raise", **given)
    except KeyError as error:
        return [same, error.args[0] is value, sub.name,
                load("git.test/team/flows//other") is not sub]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.found["git.test/team/flows//other"] = str(other), str(root)
        assert started(daemon, at).result() == {"value": [True, True, "main", True]}
        assert daemon.seen("flow.fetch") == [{"id": "git.test/team/flows//other"}]
        begun = daemon.seen("call.begin")
        assert [one["flow"]["ref"] for one in begun] == [
            f"{os.path.realpath(at)}:main",
            "git.test/team/flows//other:main",
            "git.test/team/flows//other:main",
        ]
        assert begun[0]["parent"] == "epic"
        assert begun[1]["parent"] == begun[2]["parent"] == "c1"
        assert "digest" not in begun[0]
        assert "files" in begun[0]["flow"]
        assert "files" not in begun[1]["flow"]
        assert [one["ok"] for one in daemon.seen("call.end")] == [True, False, True]


def test_a_flow_the_daemon_names_by_its_id_is_known_by_its_place(
    tmp_path: Path,
) -> None:
    """`place` and `root` of flow.describe, flow.params and flow.run."""
    root = tmp_path / "checkout"
    package(
        root / "near", f"@flow\nasync def main(task, *, {NOTHING}): return 'near'\n"
    )
    at = package(
        root / "tool",
        f"""
near = load("../near")
@flow
async def main(task, *, {NOTHING}):
    return [near.ref, await near("x", agents={{}}, envs={{}}, params={{}})]
""",
    )
    placed = {"place": "git.test/team/flows//tool", "root": str(root)}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = daemon.call("flow.describe", at=str(at), entry="main", **placed).result()
        assert said["ref"] == "git.test/team/flows//tool:main"
        assert "files" not in said
        assert started(daemon, at, **placed).result() == {
            "value": ["git.test/team/flows//near:main", "near"]
        }
        assert daemon.seen("flow.fetch") == []


def test_a_flow_no_manifest_names_has_the_files_it_is_among(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        f"""
from .helpers.loop import helper
@flow
async def main(task, *, {NOTHING}):
    return await helper("x", agents={{}}, envs={{}}, params={{}})
""",
        files={
            "helpers/__init__.py": "",
            "helpers/loop.py": "from hmz.flows import *\n@flow\n"
            f"async def helper(task, *, {NOTHING}): return task\n",
        },
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at).result() == {"value": "x"}
        _, helper = daemon.seen("call.begin")
        assert helper["flow"]["at"] == str(at)


def test_a_flow_of_a_repository_is_asked_for_only_as_it_is_used(tmp_path: Path) -> None:
    """What the switch to paths and ids asks."""
    other = package(
        tmp_path / "check", f"@flow\nasync def main(task, *, {NOTHING}):\n    return 7"
    )
    ref = "example.com/flows//check"
    at = package(
        tmp_path / "demo",
        f"""
sub = load("{ref}")
@flow
async def main(task, *, {NOTHING}):
    if task == "calls":
        return await sub("x", agents={{}}, envs={{}}, params={{}})
    if task == "asks":
        return sub.expected_params.__name__
""",
    )
    for task, answer, times in (
        ("calls", 7, 1),
        ("asks", "FlowParams", 1),
        ("", None, 0),
    ):
        with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
            daemon.found[ref] = str(other), str(tmp_path)
            assert started(daemon, at, task=task).result() == {"value": answer}
            assert daemon.seen("flow.fetch") == [{"id": ref}] * times


def test_an_entry_without_a_function_cannot_be_loaded(tmp_path: Path) -> None:
    other = package(
        tmp_path / "other", f"@flow\nasync def main(task, *, {NOTHING}): ...", main=None
    )
    at = package(
        tmp_path / "demo",
        f"""
@flow
async def main(task, *, {NOTHING}):
    said = []
    for ref in ({str(other)!r}, "./nothing", "a/b/c", ":missing", "other:main"):
        try:
            load(ref)
        except FlowException as error:
            said.append(type(error).__name__)
    return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at).result()["value"] == [
            "FlowDefinitionError",
            "FlowNotFound",
            "FlowRefError",
            "FlowNotFound",
            "FlowRefError",
        ]
        assert daemon.seen("flow.fetch") == []


def test_a_callee_does_not_begin_before_the_daemon_says_so(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        f"""
@flow
async def main(task, *, {NOTHING}):
    try:
        await load(":inner")("x", agents={{}}, envs={{}}, params={{}})
    except FlowDepthExceeded as error:
        return str(error)
@flow
async def inner(task, *, {NOTHING}):
    print("inner ran")
""",
        main="__init__:main",
        inner="__init__:inner",
    )

    def begins(ask: Ask) -> Any:
        if "digest" in ask.params:
            raise Refused("FlowDepthExceeded", "too deep")
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["call.begin"] = begins
        assert started(daemon, at).result() == {"value": "too deep"}
        assert "inner ran" not in worker.log
        assert len(daemon.seen("call.end")) == 1


CALLS = """
class Coder(Agent, SteeringAgentMixin):
    permission = Permission(preset="read-only",
                            granular=(deny("~/.ssh/"), allow("./out")))
    skills = ("a", "b")
class Agents(AgentCollection):
    coder: Coder
    team: tuple[Agent, ...]
    person: NotRequired[Outworlder]
class Work(LocalEnv, ShellEnvMixin): ...
class Box(Env, ShellEnvMixin, SubdirEnvMixin): ...
class Envs(EnvCollection):
    work: Work
    box: NotRequired[Box]
class Params(FlowParams):
    n: int = 1
    word: str = ""
class Mine(AgentCollection):
    one: Agent
    two: Agent
class Boxes(EnvCollection):
    box: Box
@flow
async def main(task, *, agents: Mine, envs: Boxes, params: FlowParams):
    sub = load(":inner")
    one, two = agents["one"], agents["two"]
"""
INNER = """
@flow
async def inner(task, *, agents: Agents, envs: Envs, params: Params):
    return [agents["person"].role if "person" in agents else None,
            [one.role for one in agents["team"]], type(agents["team"]).__name__]
"""


def digest(ref: str, task: str, lines: list[str], params: str) -> str:
    """As it is written there."""
    said = "\0".join((ref, task, *lines)).encode(errors="surrogatepass")
    return hashlib.blake2b(said + b"\0" + params.encode(), digest_size=16).hexdigest()


def test_a_call_is_told_from_others_by_what_it_is_given(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        CALLS
        + """
    team = {"coder": one, "team": [two, one]}
    said = [await sub("t\\udc80", agents=team, envs={}, params={"n": 2})]
    said.append(await sub("t", agents={**team, "person": Outworlder.new()},
        envs={"box": envs["box"]}, params={}, flow_env=envs["box"]))
    with envs["box"] as here:
        said.append(await sub("t", agents=team, envs={}, params={}))
        here = await here.derive_subdir(subdir="x")
        said.append(await sub("t", agents=team, envs={"work": here}, params={}))
    return said
"""
        + INNER,
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.model.agents["A2"] = {"harness": "codex", "effort": ""}
        daemon.model.envs["E2"] = {**handle("E2"), "chain": "ssh:box:/srv"}
        run = started(daemon, at, agents={"one": "A1", "two": "A2"}, envs={"box": "E2"})
        assert (
            run.result()["value"]
            == [
                ["person", ["team[0]", "team[1]"], "tuple"],
            ]
            * 4
        )
        begun = daemon.seen("call.begin")[1:]
    open_ = '{"preset":"workspace-write","network":true,"granular":[]}'
    # The rules in the order they were said, tidied, and never those the preset comes to.
    rules = '[["~/.ssh","none"],["./out","write"]]'
    tight = f'{{"preset":"read-only","network":true,"granular":{rules}}}'
    opus = "claude@acct/opus:high"
    agents = [
        f"coder={opus}|{tight}|a,b",
        "person=outworlder",
        f"team[0]=codex@acct/opus:|{open_}|",
        f"team[1]={opus}|{open_}|",
    ]
    new = [agents[0], "person=outworlder:new", *agents[2:]]
    plain = '{"n":1,"word":""}'
    box = "ssh:box:/srv"
    # Over the callee's ref.
    inner = f"{os.path.realpath(at)}:inner"
    assert [one["digest"] for one in begun] == [
        digest(
            inner,
            "t\udc80",
            [*agents, "work=local:/work"],
            '{"n":2,"word":""}',
        ),
        digest(inner, "t", [*new, f"box={box}", f"work={box}"], plain),
        digest(inner, "t", [*agents, "work=local:/work"], plain),
        digest(inner, "t", [*agents, f"work={box}/subdir"], plain),
    ]
    assert begun[0]["default_env"] == begun[1]["default_env"]
    assert begun[1]["flow_env"] == begun[2]["default_env"]
    assert begun[1]["agents"]["person"] == {"made": True}


@pytest.mark.parametrize(
    ("given", "kind", "says"),
    [
        ("agents={}, envs={}, params={}", "MissingRole", "coder"),
        ("agents={'coder': one}, envs={}, params={}", "MissingRole", "team"),
        (
            "agents={'coder': one, 'team': []}, envs={}, params={}",
            "MissingRole",
            "team",
        ),
        (
            "agents={'coder': one, 'team': one}, envs={}, params={}",
            "RequirementError",
            "sequence",
        ),
        (
            "agents={'coder': 'one', 'team': [one]}, envs={}, params={}",
            "RequirementError",
            "handed out",
        ),
        (
            "agents={**all, 'person': one}, envs={}, params={}",
            "CapabilityMissing",
            "Outworlder",
        ),
        (
            "agents={**all, 'coder': Outworlder.new()}, envs={}, params={}",
            "CapabilityMissing",
            "outworlder",
        ),
        ("agents=all, envs={'box': 3}, params={}", "RequirementError", "handed out"),
        ("agents=all, envs={}, params={'n': 'x'}", "ParamsError", "n"),
        ("agents=all, envs={}, params=3", "ParamsError", "mapping"),
        ("agents=all, envs={}, params={}, budget=3", "Raised", "not a Budget"),
        ("agents=all, envs={}, params={}, flow_env=3", "Raised", "not an environment"),
    ],
)
def test_a_call_that_cannot_be_is_refused_before_it_begins(
    tmp_path: Path, given: str, kind: str, says: str
) -> None:
    body = f"\n    all = {{'coder': one, 'team': [two]}}\n    await sub('t', {given})\n"
    at = package(
        tmp_path / "demo",
        CALLS + body + INNER,
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"one": "A1", "two": "A2"}, envs={"box": "e0"})
        with pytest.raises(Failed, match=says) as failed:
            run.result()
        assert failed.value.kind == kind
        assert len(daemon.seen("call.begin")) == 1


def test_a_flow_env_of_no_run_never_begins_a_call(tmp_path: Path) -> None:
    """120 random things that are no environment of the epic's."""
    seed, _ = seeded()
    at = package(
        tmp_path / "demo",
        f"""
import random
@flow
async def main(task, *, {NOTHING}):
    dice = random.Random(int(task))
    sub, refused = load(":inner"), 0
    real = current_env()
    class Like:
        def __getattr__(self, name): return getattr(real, name)
    def one():
        return dice.choice([
            lambda: dice.random(), lambda: "e0", lambda: dice.randbytes(3), lambda: real.machine,
            Like, lambda: [real], lambda: type(real), lambda: {{"env": real.workdir}},
        ])()
    for _ in range(120):
        try:
            await sub("x", agents={{}}, envs={{}}, params={{}}, flow_env=one())
        except TypeError:
            refused += 1
    return refused
@flow
async def inner(task, *, {NOTHING}): ...
""",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at, task=str(seed)).result() == {"value": 120}, seed
        assert len(daemon.seen("call.begin")) == 1


def test_what_an_ended_call_was_handed_does_nothing_more(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        f"""
class One(AgentCollection):
    coder: Agent
async def refused(making):
    try:
        await making
    except FlowCancelled as error:
        return str(error)
@flow
async def main(task, *, agents: One, envs: EnvCollection, params: FlowParams):
    given = {{"agents": {{"coder": agents["coder"]}}, "envs": {{}}, "params": {{}}}}
    left, over, coder, session = await load(":inner")("x", **given)
    over.set()
    late = coder.run("x", session=session)
    return [await left, await refused(coder.spawn()), await refused(late)]
@flow
async def inner(task, *, agents: One, envs: EnvCollection, params: FlowParams):
    over = asyncio.Event()
    async def left():
        await over.wait()
        return await refused(load(":last")("y", agents={{}}, envs={{}}, params={{}}))
    session = await agents["coder"].spawn()
    return asyncio.create_task(left()), over, agents["coder"], session
@flow
async def last(task, *, {NOTHING}): ...
""",
        main="__init__:main",
        inner="__init__:inner",
        last="__init__:last",
    )
    said = value(at, tmp_path / "home", agents={"coder": "a0"})
    demo = os.path.realpath(at)
    assert said == [
        f"{demo}:last: {demo}:inner has ended",
        f"{demo}:inner: {demo}:inner has ended",
        f"{demo}:inner: {demo}:inner has ended",
    ]


# ------------------------------------------------------------------------------------ state


STATE = f"""
@flow(resumable=True)
async def main(task, *, {NOTHING}, ctx):
"""


def test_a_resumed_run_reads_what_the_last_one_kept(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        STATE
        + """
    held = {key: ctx.state[key] for key in ctx.state}
    ctx.state["n"] = {"at": held.get("n", {"at": 0})["at"] + 1}
    ctx.state["gone"] = 1
    del ctx.state["gone"]
    changed = ctx.state["n"]
    changed["at"] = 99
    assert len(ctx.state) == 1 and "gone" not in ctx.state and ctx.state.get("no", 3) == 3
    return [ctx.resumed, ctx.state["n"], held]
""",
    )
    kept: dict[str | None, dict[str, str]] = {}
    for at_ in range(2):
        with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
            daemon.kept, daemon.resumes = kept, bool(at_)
            said = started(daemon, at).result()["value"]
            assert said == [bool(at_), {"at": at_ + 1}, {"n": {"at": 1}} if at_ else {}]
    assert kept == {None: {"n": '{"at":2}'}}


def test_state_takes_what_json_holds_and_nothing_else(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        STATE
        + """
    refused = 0
    loop = []; loop.append(loop)
    for key, value in ((1, 1), ("a", object()), ("b", {1, 2}), ("c", loop), ("d", "\\udc80"),
                       ("\\udc80", 1), ("e", {"x": b"1"}), ("f", {(1, 2): 3})):
        try:
            ctx.state[key] = value
        except StateNotSerializable:
            refused += 1
    try:
        del ctx.state["nothing"]
    except KeyError:
        refused += 1
    try:
        ctx.state[1] = 1
    except StateNotSerializable as error:
        why = str(error)
    return refused, len(ctx.state), why
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at).result()
        assert said == {"value": [9, 0, "a state key is a string, not 1"]}
        assert not daemon.seen("state.set", "state.delete")


def test_a_state_the_daemon_could_not_write_is_not_kept(tmp_path: Path) -> None:
    """The assignment, or the removal, raises why."""
    at = package(
        tmp_path / "demo",
        STATE
        + """
    ctx.state["n"] = 1
    said = []
    for change in (lambda: ctx.state.__setitem__("n", 2), lambda: ctx.state.__delitem__("n")):
        try:
            change()
        except FlowRuntimeError as why:
            said.append(str(why))
    return said, ctx.state["n"]
""",
    )

    def full(_: Ask) -> Any:
        raise Refused("FlowRuntimeError", "no space left")

    def sets(ask: Ask) -> Any:
        return full(ask) if ask.params["value"] == "2" else {}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["state.set"], daemon.on["state.delete"] = sets, full
        said = started(daemon, at).result()
        assert said == {"value": [["no space left"] * 2, 1]}


def random_json(dice: random.Random, depth: int = 0) -> Any:
    """A random JSON value, infinities and NaN included."""
    kind = dice.randrange(6 if depth > 3 else 8)
    match kind:
        case 0:
            return dice.choice((None, True, False))
        case 1:
            return dice.randrange(-(10**20), 10**20)
        case 2:
            bits: float = struct.unpack("d", dice.randbytes(8))[0]
            return bits
        case 3:
            return dice.choice((math.inf, -math.inf, math.nan, 0.0, -0.0, 1e300))
        case 4 | 5:
            letters = 'ab\0\n"\\é語😀\u2028$'
            return "".join(dice.choices(letters, k=dice.randrange(12)))
        case 6:
            return [random_json(dice, depth + 1) for _ in range(dice.randrange(4))]
        case _:
            return {
                str(random_json(dice, 9)): random_json(dice, depth + 1)
                for _ in range(dice.randrange(4))
            }


def test_a_value_comes_back_out_of_a_state_as_it_went_in(tmp_path: Path) -> None:
    """200 random JSON values, here and in a run that resumes it."""
    seed, dice = seeded()
    values = [random_json(dice) for _ in range(200)]
    at = package(
        tmp_path / "demo",
        STATE
        + """
    values = json.loads(task)
    for at, one in enumerate(values):
        if not ctx.resumed:
            ctx.state[str(at)] = one
        assert json.dumps(ctx.state[str(at)]) == json.dumps(one), at
    return len(ctx.state)
""",
    )
    kept: dict[str | None, dict[str, str]] = {}
    for at_ in range(2):
        with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
            daemon.kept, daemon.resumes = kept, bool(at_)
            run = started(daemon, at, task=json.dumps(values))
            assert run.result() == {"value": 200}, seed


# ---------------------------------------------------------------------- what a context gives


def test_a_context_asks_the_daemon_from_wherever_it_is(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        f"""
@flow
async def main(task, *, {NOTHING}, ctx):
    def asks():
        ctx.progress(1, 4)
        ctx.progress(2)
        ctx.artifacts.add("a.bin", bytes(range(256)))
        return ctx.usage.output_tokens, ctx.budget.output_tokens
    said = asks()
    return [said, await asyncio.to_thread(asks), asyncio.run_coroutine_threadsafe is not None,
            ctx.state is None, ctx.attempt, ctx.resumed, ctx.depth]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at).result()["value"]
        assert said == [[7, 100], [7, 100], True, True, "try-1", False, 1]
        assert daemon.seen("call.progress")[:2] == [
            {"call": "c1", "done": 1, "total": 4},
            {"call": "c1", "done": 2},
        ]
        assert len(daemon.seen("artifact.add")) == 2


def test_how_far_a_call_is_never_fails_it(tmp_path: Path) -> None:
    """It is only shown, so what is no number is passed over."""
    at = package(
        tmp_path / "demo",
        f"""
import decimal, fractions
@flow
async def main(task, *, {NOTHING}, ctx):
    for done in (True, decimal.Decimal("1.5"), fractions.Fraction(1, 2), None, "all", [1],
                 10 ** 400, b"x"):
        ctx.progress(done)
        ctx.progress(1, done)
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        started(daemon, at).result()
        told = [(one["done"], one.get("total")) for one in daemon.seen("call.progress")]
        assert told == [
            *((1, None), (1, 1), (1.5, None), (1, 1.5), (0.5, None), (1, 0.5)),
            (1, None),
        ]
        assert not any(isinstance(one, bool) for pair in told for one in pair)


def test_what_is_called_outside_a_run_is_refused(tmp_path: Path) -> None:
    at = package(
        tmp_path / "demo",
        f"""
@flow
async def main(task, *, {NOTHING}):
    import contextvars
    said = []
    def outside():
        try:
            current_env()
        except FlowRuntimeError as error:
            said.append(str(error))
    contextvars.Context().run(outside)
    async def calls():
        try:
            await main("x", agents={{}}, envs={{}}, params={{}})
        except FlowRuntimeError as error:
            said.append(str(error))
    await asyncio.create_task(calls(), context=contextvars.Context())
    return said
""",
    )
    first, second = value(at, tmp_path / "home")
    assert "outside every flow call" in first
    assert "from inside a run" in second


def test_an_artifact_is_named_and_made_of_bytes_before_it_is_told(
    tmp_path: Path,
) -> None:
    """As a flow is refused one, and with whatever `bytes` takes."""
    at = package(
        tmp_path / "demo",
        """
@flow
async def main(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams, ctx):
    said = []
    for name, data in ((None, "x"), (b"a", b""), ("\\ud800", b""), ("a", "x"), ("a", None),
                       ("a", ["x"])):
        try:
            ctx.artifacts.add(name, data)
        except Exception as error:
            said.append(f"{type(error).__name__}: {error}")
    ctx.artifacts.add("a", [97, 98])
    ctx.artifacts.add("a", (one for one in (97, 98)))
    return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at).result()["value"]
        ref = said[0].split(": ")[1]
        assert said == [
            f"FlowRuntimeError: {ref}: an artifact's name is a string",
            f"FlowRuntimeError: {ref}: an artifact's name is a string",
            (
                f"FlowRuntimeError: {ref}: an artifact's name is made of characters that are "
                "drawn"
            ),
            "TypeError: string argument without an encoding",
            "TypeError: cannot convert 'NoneType' object to bytes",
            "TypeError: 'str' object cannot be interpreted as an integer",
        ]
        kept = [base64.b64decode(one["data"]) for one in daemon.seen("artifact.add")]
        assert kept == [b"ab", b"ab"]
