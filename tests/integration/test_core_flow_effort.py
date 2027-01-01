"""One flow turn's effort, from its validation to the CLI taking the turn at it.

Each flow here says back what each of its turns raised or answered, for the test to read
beside what the stand-in `claude` was started with.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk import Ask, Hmz
from tests.support.doubles_acp import PLAIN, install_plain, plainly
from tests.support.doubles_core import AGENT, heard, install, started, write_flow
from tests.support.doubles_daemon import until as _until

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("daemon")

#: The other model the stand-in runs, which alone of the two takes the effort `max`.
OTHER = "claude-opus-4-1"

#: What every flow here starts with: `told` awaits a turn and says what it answered or raised.
SHARED = """
import asyncio
import pathlib
from typing import Any

import pydantic

from hmz.flows import (
    Agent, AgentCollection, EnvCollection, FlowParams, ForkAgentMixin, Outworlder,
    Permission, ReflectiveTool, SessionStartHookResult, UserPromptSubmitHookResult, flow,
)


async def told(turn):
    try:
        said = await turn
    except Exception as why:
        return f"{type(why).__name__}: {why}"
    return said if isinstance(said, str) else said.model_dump_json()


class Coder(Agent, ForkAgentMixin):
    permission = Permission(preset="danger-full-access")


class Agents(AgentCollection):
    coder: Coder


def hears(coder, fired):
    async def starts(params):
        fired.append("start")
        return SessionStartHookResult()

    async def submits(params):
        fired.append(params.prompt)
        return UserPromptSubmitHookResult()

    coder.on_session_start(starts)
    coder.on_user_prompt_submit(submits)
"""

CHECKED = (
    SHARED
    + """

class Answer(pydantic.BaseModel):
    done: bool


@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def checked(task, *, agents, envs, params, ctx):
    coder, fired = agents["coder"], []
    hears(coder, fired)
    session = await coder.spawn()
    said = [await told(coder.run(task, session=session, effort=42)), list(fired)]
    await coder.run(task, session=session, effort="auto")
    child = await coder.fork(session)
    said.append(await told(coder.run("bad", session=session, env=42, effort="bogus")))
    said.append(
        await told(coder.run(task, session=child, effort="high", output_schema=Answer))
    )
    return [*said, coder.effort, fired]
"""
)

INELIGIBLE = (
    SHARED
    + """

@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def ineligible(task, *, agents, envs, params, ctx):
    coder, fired = agents["coder"], []
    hears(coder, fired)
    parent = await coder.spawn()
    said = [
        await told(coder.run("bad", session=parent, env=object(), effort="xhigh")),
        await told(coder.run("bad", session=parent, effort="xhigh")),
        list(fired),
    ]
    await coder.run("seed", session=parent, effort="low")
    child = await coder.fork(parent)
    said.append(await told(coder.run("bad", session=child, effort="xhigh")))
    said.append(await told(coder.run("bad", session=parent, effort="xhigh")))
    await coder.run("branch", session=child, effort="low")
    return [*said, fired]
"""
)

ASKS = (
    SHARED
    + """

class Everybody(AgentCollection):
    agent: Agent
    human: Outworlder


async def asked(role):
    session = await role.spawn()
    return [
        await told(role.run(said, session=session, effort=effort))
        for said, effort in (("no", False), ("no", "high"), ("auto", "auto"), ("ok", ""))
    ]


@flow(agents=Everybody, envs=EnvCollection, params=FlowParams)
async def asks(task, *, agents, envs, params, ctx):
    return [await asked(agents["agent"]), await asked(agents["human"])]
"""
)

TOOLED = (
    SHARED
    + """

class Tooled(Agent):
    permission = Permission(preset="danger-full-access")
    tools = (ReflectiveTool("ping", "Ping.", lambda: "pong", mode="cli"),)


class Tooling(AgentCollection):
    coder: Tooled


@flow(agents=Tooling, envs=EnvCollection, params=FlowParams)
async def tooled(task, *, agents, envs, params, ctx):
    coder = agents["coder"]
    session = await coder.spawn()
    return [
        await told(coder.run("/goal do it", session=session, effort="xhigh")),
        await told(coder.run(task, session=session, effort="xhigh")),
    ]
"""
)

SNAPSHOT = (
    SHARED
    + """

@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def snapshot(task, *, agents, envs, params, ctx):
    pathlib.Path("begun").touch()
    while not pathlib.Path("cleared").exists():
        await asyncio.sleep(0.05)
    coder = agents["coder"]
    return await coder.run(task, session=await coder.spawn(), effort="max")
"""
)

GRANTED = (
    SHARED
    + """

@flow(agents=Agents, envs=EnvCollection, params=FlowParams)
async def granted(task, *, agents, envs, params, ctx):
    coder, fired = agents["coder"], []
    hears(coder, fired)
    offline = coder.derive(
        permission=Permission(preset="danger-full-access", network=False)
    )
    said = [
        await told(coder.run("offline", session=await offline.spawn(), effort="max")),
        list(fired),
    ]
    parent = await coder.spawn()
    await coder.run("seed", session=parent, effort="low")
    child = await offline.fork(parent)
    said.append(await told(coder.run("child", session=child, effort="max")))
    said.append(
        await told(offline.run(task, session=await coder.spawn(), effort="max"))
    )
    return [*said, fired]
"""
)

#: `mcode`, which answers each prompt with the effort it was started at.
MCODE = """
import json
import sys

sys.stdin.read()
effort = sys.argv[sys.argv.index("--effort") + 1]
message = {"type": "agent_message", "content": effort}
print('{"type":"exec.started","sessionId":"mini"}')
print(json.dumps({"type": "item.completed", "item": message}))
print('{"type":"exec.completed","result":{"status":"succeeded"}}')
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose daemon knows what the stand-in runs, and at which efforts."""
    project = install(tmp_path, monkeypatch)
    assert Hmz(project).accounts.ask("claude")
    return project


def _ran(project: Path, name: str, source: str, task: str = "go", **said: Any) -> Any:
    """What a flow of `source` returned, its `coder` the stand-in unless `agents` says."""
    flow = write_flow(project.parent / "flows", name, source)
    said.setdefault("agents", {"coder": AGENT})
    return Hmz(project).run(flow, task, budget={"cost": 1}, **said).run()


def _flags(start: dict[str, Any], flag: str) -> str:
    """What one start of the stand-in was given for a flag, or ""."""
    argv: list[str] = start["argv"]
    return argv[argv.index(flag) + 1] if flag in argv else ""


def test_effort_is_checked_before_open_or_advancing_a_fork(
    tmp_path: Path, project: Path
) -> None:
    mistyped, before, bogus, answered, effort, fired = _ran(project, "checked", CHECKED)

    assert mistyped.startswith("TypeError: coder: effort")
    assert before == []
    assert bogus.startswith("ValueError: coder: claude ")
    assert "'bogus'" in bogus
    assert "expected one of" in bogus
    assert answered == '{"done":true}'
    # What a turn was asked to take is that turn's alone, and the role's is as it was.
    assert effort == ""
    assert fired == ["start", "go", "start", "go"]
    assert [one["said"].splitlines()[0] for one in heard(tmp_path)] == ["go", "go"]
    starts = started(tmp_path)
    assert [_flags(one, "--effort") for one in starts] == ["", "high"]
    assert len({one["session"] for one in starts}) == 2


def test_no_eligible_model_does_not_open_fire_hooks_or_advance(
    tmp_path: Path, project: Path
) -> None:
    Hmz(project).nous.then(AGENT, [f"claude/{OTHER}"])

    placed, first, before, forked, again, fired = _ran(
        project, "ineligible", INELIGIBLE
    )

    for said in (placed, first, forked, again):
        assert said.startswith("HarnessMissing: ")
        assert "effort" in said
    assert "Refresh models" in forked
    assert before == []
    assert fired == ["start", "seed", "start", "branch"]
    assert [one["said"] for one in heard(tmp_path)] == ["seed", "branch"]


def test_a_role_with_no_effort_of_its_own_accepts_empty_and_auto(
    tmp_path: Path, project: Path
) -> None:
    class Person:
        asked: list[str]

        def __init__(self) -> None:
            self.asked = []

        def away_for(self, role: str) -> bool:
            del role
            return False

        async def run(self, ask: Ask, role: str) -> str:
            del role
            self.asked.append(ask.prompt)
            return "yes"

    install_plain(tmp_path / "bin")
    person = Person()
    agent, human = _ran(
        project, "asks", ASKS, agents={"agent": PLAIN}, outworlder=person
    )

    for mistyped, high, *_ in (agent, human):
        assert mistyped.startswith("TypeError: ")
        assert high.startswith("UnsupportedOperation: ")
        assert "effort" in mistyped
        assert "effort" in high
    assert agent[2:] == ["heard auto", "heard ok"]
    assert human[2:] == ["yes", "yes"]
    # Neither was asked anything at an effort it does not take.
    assert plainly(project)[1] == person.asked == ["auto", "ok"]


def test_preflight_checks_the_tools_the_fallback_would_have_to_serve(
    tmp_path: Path, project: Path
) -> None:
    Hmz(project).nous.then(AGENT, ["litellm/plain"])

    goal, plain = _ran(project, "tooled", TOOLED)

    assert goal.startswith("CapabilityNotGranted: ")
    assert "/goal" in goal
    assert plain.startswith("HarnessMissing: ")
    assert "effort" in plain
    assert not started(tmp_path)


def test_first_turn_preflight_uses_the_nous_the_run_began_with(
    tmp_path: Path, project: Path
) -> None:
    Hmz(project).nous.then(AGENT, [f"claude/{OTHER}"])
    flow = write_flow(tmp_path / "flows", "snapshot", SNAPSHOT)
    run = Hmz(project).run(flow, "go", agents={"coder": AGENT}, budget={"cost": 1})
    run.start()
    try:
        assert _until((project / "begun").exists)
        Hmz(project).nous.then(AGENT, [])
        (project / "cleared").touch()
        assert run.wait(60)
    finally:
        run.close()

    (start,) = started(tmp_path)
    assert _flags(start, "--model") == OTHER
    assert _flags(start, "--effort") == "max"


def test_preflight_uses_the_owner_grant_even_for_a_pending_fork(
    tmp_path: Path, project: Path
) -> None:
    mcode = tmp_path / "bin" / "mcode"
    mcode.write_text(f"#!{sys.executable}\n{MCODE}")
    mcode.chmod(0o755)
    Hmz(project).nous.then(AGENT, ["mcode/plain"])

    offline, before, child, answered, fired = _ran(project, "granted", GRANTED)

    assert offline.startswith("HarnessMissing: ")
    assert before == []
    assert child.startswith("HarnessMissing: ")
    # Run in a session another role owns, a turn is held to what that role was granted.
    assert answered == "max"
    assert fired == ["start", "seed", "start", "go"]
    assert [one["said"] for one in heard(tmp_path)] == ["seed"]
