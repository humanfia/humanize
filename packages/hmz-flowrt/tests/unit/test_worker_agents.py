"""The agents a flow worker hands a flow: their turns, sessions, hooks, tools and command lines."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    package,
    seeded,
    started,
    usage,
    value,
    waited,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import Any

#: A flow of agents whose body each test writes; `Coder` may do everything, `plain` nothing.
AGENTS = """
class Ticket(pydantic.BaseModel):
    title: str
    count: int = 1
FILED = []
async def file(ticket: Ticket) -> str:
    await asyncio.sleep(0)
    FILED.append((ticket.title, current_env().workdir.name))
    return f"filed #{len(FILED)}"
def rows(): return {"rows": [1, None]}
def nothing(): return None
def fails(): raise ValueError("no such row")
def wordless(): raise ValueError
def spaced(): raise ValueError(" x \\n")
class Own(Exception): ...
class Mute(Exception):
    def __str__(self): raise RuntimeError
def own(): raise Own
def mute(): raise Mute("x")
class Nth(pydantic.BaseModel):
    n: int
def drawn(n):
    import random
    dice = random.Random(n)
    texts = "", " ", "x", " x ", "a\\nb", "\\n", "Own", "ValueError"
    text = dice.choice(texts)
    class Inner(Own): ...
    kind = dice.choice((ValueError, KeyError, OSError, asyncio.QueueEmpty, Own, Inner, None))
    if kind is None:
        error = ExceptionGroup(text, [ValueError(one) for one in dice.sample(texts, 2)])
    else:
        error = kind(*dice.choice(((), (text,), (text, 3))))
    for _ in range(dice.choice((0, 0, 1, 2))):
        error.add_note(dice.choice(texts))
    return error
def raises(nth: Nth):
    # What the Python daemon told an agent, word for word.
    import traceback
    why = drawn(nth.n)
    said = str(why).strip() or traceback.format_exception_only(why)[-1].strip()
    FILED.append(f"{type(why).__name__}: {said}" if said != type(why).__name__ else said)
    raise why
def leaves(): raise SystemExit(4)
async def waits(): await asyncio.sleep(3600)
class Slow(pydantic.BaseModel):
    n: int
    @pydantic.field_validator("n")
    @classmethod
    def reads(cls, value):
        import time
        print("reading", flush=True)
        time.sleep(0.5)
        return value
async def slowly(slow: Slow): print("called")

class Coder(Agent, SteeringAgentMixin, ForkAgentMixin, GoalCommandAgentMixin,
            PermissionRequestHookAgentMixin, AskUserHookAgentMixin,
            SubagentStartHookAgentMixin, SubagentStopHookAgentMixin):
    skills = ("review", "build")
    tools = (
        ReflectiveTool("file", "Files.", file, Ticket),
        ReflectiveTool("rows", "Rows.", rows),
        ReflectiveTool("nothing", "Nothing.", nothing),
        ReflectiveTool("fails", "Fails.", fails),
        ReflectiveTool("wordless", "Fails without a word.", wordless),
        ReflectiveTool("spaced", "Fails with blanks around its words.", spaced),
        ReflectiveTool("own", "Fails as only a flow does.", own),
        ReflectiveTool("mute", "Fails, and fails to say it.", mute),
        ReflectiveTool("raises", "Fails somehow.", raises, Nth),
        ReflectiveTool("leaves", "Leaves.", leaves),
        ReflectiveTool("waits", "Waits.", waits),
        ReflectiveTool("tix", "Files tickets.", mode="cli", commands=(
            ReflectiveCommand("file", "Files one.", file, Ticket),
            ReflectiveCommand("rows", "Rows.", rows),
            ReflectiveCommand("fails", "Fails.", fails),
            ReflectiveCommand("leaves", "Leaves.", leaves),
            ReflectiveCommand("waits", "Waits.", waits),
            ReflectiveCommand("slowly", "Reads slowly.", slowly, Slow),
        )),
    )
class Agents(AgentCollection):
    coder: Coder
    plain: Agent
class Work(LocalEnv, ShellEnvMixin, SubdirEnvMixin): ...
class Envs(EnvCollection):
    work: Work
@flow(resumable=True)
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder, plain, work = agents["coder"], agents["plain"], envs["work"]
    async def refused(making):
        try:
            await making if asyncio.iscoroutine(making) else making()
        except Exception as error:
            return type(error).__name__
"""
GIVEN = {"coder": "A1", "plain": "A2"}


def flow(at: Path, body: str, *rest: str, **entries: Any) -> Path:
    lines = body.strip("\n").splitlines()
    return package(
        at / "demo",
        AGENTS + "\n".join(f"    {one}" for one in lines) + "\n" + "\n".join(rest),
        **entries,
    )


# ----------------------------------------------------------------------------------- turns


def test_an_agent_says_what_it_is_and_takes_a_turn(tmp_path: Path) -> None:
    """REQ-FLOW-001."""
    at = flow(
        tmp_path,
        """
class Plan(pydantic.BaseModel):
    steps: list[str]
session = await coder.spawn()
said = await coder.run("hi", session=session, effort="low",
    budget=Budget(cost=2.5, output_tokens=9))
plan = await coder.run("plan", session=session, output_schema=Plan)
bare = await coder.run("bare", session=session, output_schema=Plan)
return [str(coder.harness), coder.provider, coder.model, coder.effort, coder.role, said,
        plan.steps, bare.steps, session.usage.output_tokens]
""",
    )

    def turns(ask: Ask) -> Any:
        if ask.params.get("prompt") == "bare":
            return {"text": 'It is {"steps": ["b"]}, as you asked.'}
        if "output_schema" in ask.params:
            return {"text": 'Here:\n```json\n{"steps": ["a"]}\n```\nDone.'}
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        run = started(daemon, at, agents=GIVEN)
        assert run.result()["value"] == [
            "claude",
            "acct",
            "opus",
            "high",
            "coder",
            "said hi",
            ["a"],
            ["b"],
            3,
        ]
        first, second, _ = daemon.seen("agent.run")
        assert first["effort"] == "low"
        assert first["budget"]["cost"] == 2.5
        assert "duration" not in first["budget"]
        assert first["session"] == second["session"]
        assert second["output_schema"]["required"] == ["steps"]


def test_an_answer_that_does_not_fit_is_refused(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
class Plan(pydantic.BaseModel):
    steps: list[str]
return await refused(coder.run("x", session=await coder.spawn(), output_schema=Plan))
""",
    )
    assert value(at, tmp_path / "h", agents=GIVEN) == "OutputSchemaError"


def test_what_a_role_was_not_granted_never_reaches_the_daemon(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
async def hook(params): ...
session = await plain.spawn()
theirs = await coder.spawn()
return [
    await refused(plain.fork(session)),
    await refused(plain.run("/goal win", session=session)),
    await refused(coder.run("/loop", session=theirs)),
    await refused(plain.steer("x", session=session)),
    await refused(coder.steer("x", session=theirs)),
    await refused(plain.run("x", session=theirs)),
    await refused(coder.fork(theirs)),
    await refused(lambda: plain.on_permission_request(hook)),
    await refused(lambda: plain.on_ask_user(hook)),
    await refused(lambda: plain.derive(skills=("review",))),
    await refused(lambda: plain.derive(permission=Permission(preset="danger-full-access"))),
    await refused(lambda: plain.derive(permission=3)),
    await refused(plain.run("x", session=session, effort=3)),
]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents=GIVEN)
        assert run.result()["value"] == [
            *["CapabilityNotGranted"] * 4,
            *["SessionError"] * 3,
            *["CapabilityNotGranted"] * 4,
            *["TypeError"] * 2,
        ]
        assert not daemon.seen("agent.run", "agent.steer", "agent.hook", "agent.derive")


def test_an_agent_narrowed_shares_its_sessions(tmp_path: Path) -> None:
    """REQ-FLOW-001."""
    at = flow(
        tmp_path,
        """
narrow = coder.derive(permission=Permission(preset="read-only"), skills=("build",))
session = await narrow.spawn()
await coder.run("one", session=session)
return await refused(lambda: narrow.derive(skills=("review",)))
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": "CapabilityNotGranted"}
        (derived,) = daemon.seen("agent.derive")
        assert derived["skills"] == ["build"]
        assert derived["permission"]["preset"] == "read-only"
        (opened,), (turn,) = daemon.seen("session.open"), daemon.seen("agent.run")
        assert opened["agent"] != turn["agent"]


def test_an_agent_says_what_it_was_granted(tmp_path: Path) -> None:
    """REQ-FLOW-001: `Agent.permission` and `Agent.skills` are what its sessions run under."""
    at = package(
        tmp_path / "agents",
        """
def look(): return "seen"
class Reader(Agent):
    permission = Permission(preset="read-only", network=False)
    skills = ("review", "build")
    tools = (ReflectiveTool("look", "Looks.", look),)
class Fenced(Agent):
    permission = Permission(granular=(deny("~/.ssh"), read_only("."), allow("./out")))
class Earlier(Agent):
    _permission = Permission(preset="read-only")
    _skills = ("review",)
class Agents(AgentCollection):
    reader: Reader
    fenced: Fenced
    earlier: Earlier
    plain: Agent
    many: tuple[Reader, ...]
@flow
async def main(task, *, agents: Agents, envs: EnvCollection, params: FlowParams, ctx):
    reader, fenced, plain = agents["reader"], agents["fenced"], agents["plain"]
    earlier, (one,) = agents["earlier"], agents["many"]
    narrower = Permission(preset="read-only", network=False, granular=(deny("./x"),))
    narrow = reader.derive(permission=narrower, skills=("build",))
    # What an agent says is what may be asked of it, and what one may ask less than.
    same = fenced.derive(permission=fenced.permission, skills=fenced.skills)
    less = fenced.permission
    less = Permission(less.preset, less.network, (*less.granular, deny("./out/x")))
    again = fenced.derive(permission=less)
    return {
        "a read-only one": reader.permission == Reader.permission,
        "one of a tuple": one.permission == Reader.permission,
        "one with rules": fenced.permission == Fenced.permission,
        "one that asks for nothing": plain.permission == Permission(),
        "a derived one": narrow.permission == narrower,
        "one derived from what it said": same.permission == Fenced.permission,
        "one derived from less": again.permission == less,
        "that it was derived from": reader.permission == Reader.permission,
        "its type": Reader.permission == Permission(preset="read-only", network=False),
        "by the names before": earlier.permission == Earlier._permission
        and (reader._permission, reader._skills) == (reader.permission, reader.skills),
        "skills": [reader.skills, narrow.skills, fenced.skills, earlier.skills]
        == [("review", "build"), ("build",), (), ("review",)],
        "tools": [reader.tools, narrow.tools, plain.tools]
        == [Reader.tools, Reader.tools, ()],
    }
""",
    )
    given = {"reader": "A1", "fenced": "A2", "earlier": "A3", "plain": "A4"}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={**given, "many": ["A5"]})
        said = run.result()["value"]
        assert [one for one, is_so in said.items() if not is_so] == []
        assert len(said) == 12


def test_a_turn_is_steered_while_it_is_under_way(tmp_path: Path) -> None:
    """REQ-FLOW-033."""
    at = flow(
        tmp_path,
        """
session = await coder.spawn()
turn = asyncio.create_task(coder.run("on", session=session))
while not await asyncio.to_thread(lambda: session.usage.output_tokens): pass
said = [await refused(coder.run("two", session=session))]
await coder.steer("left", session=session)
await coder.steer("right", session=session, queued=False)
return [*said, await turn, await refused(coder.steer("late", session=session))]
""",
    )

    def turns(ask: Ask) -> Any:
        daemon.until("agent.steer", 2)
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        daemon.on["session.status"] = lambda _: {
            "usage": usage(output_tokens=len(daemon.seen("agent.run")))
        }
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": ["SessionError", "said on", "SessionError"]}
        steered = [(one["prompt"], one["queued"]) for one in daemon.seen("agent.steer")]
        assert steered == [("left", True), ("right", False)]


def test_where_a_turn_works_and_where_its_harness_runs(tmp_path: Path) -> None:
    """REQ-FLOW-003, REQ-FLOW-009.

    And the half of REQ-FLOW-004, REQ-FLOW-005, REQ-FLOW-006 and REQ-FLOW-007 a worker has: the
    harness's environment is named to the daemon exactly where the flow named one, and is the
    very handle of the environment worked in where the two are one. Placing it is the daemon's.
    """
    at = flow(
        tmp_path,
        """
session = await coder.spawn()
await coder.run("a", session=session)
with work:
    await coder.run("b", session=session)
    async def other(): await coder.run("c", session=await coder.spawn())
    await asyncio.create_task(other())
    ctx.state["in"] = str(current_env().workdir)
await coder.run("d", session=session, env=work, harness_env=work)
said = [await refused(coder.run("e", session=session, harness_env=one))
        for one in (3, "docker", work.machine)]
try:
    await coder.run("e", session=session, harness_runtime="docker")
except TypeError as error:
    said.append("harness_runtime" in str(error))
return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": ["TypeError"] * 3 + [True]}
        a, b, c, d, *misplaced = daemon.seen("agent.run")
        # Refused by the daemon, which has what comes before that to say.
        assert len(misplaced) == 3
        assert not {one["harness_env"] for one in misplaced} & {
            d["env"],
            a["default_env"],
        }
        assert "env" not in a
        assert "harness_env" not in a
        assert b["default_env"] == c["default_env"] == d["env"] == d["harness_env"]
        assert a["default_env"] == d["default_env"] != b["default_env"]


# --------------------------------------------------------------------------------- sessions


def test_a_session_is_forked_as_it_stands(tmp_path: Path) -> None:
    """REQ-FLOW-001."""
    at = flow(
        tmp_path,
        """
session = await coder.spawn()
await coder.run("one", session=session)
first, second = await coder.fork(session), await coder.fork(session)
await coder.run("two", session=first)
await coder.run("three", session=session)
return await refused(coder.run("four", session=second))
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at, agents=GIVEN).result() == {"value": "SessionError"}
        whole, *forks = daemon.seen("session.open")
        first = daemon.seen("agent.run")[0]["session"]
        assert "fork_of" not in whole
        assert [one["fork_of"] for one in forks] == [first, first]


@pytest.mark.parametrize("kind", ["ValueError", "HarnessMissing"])
def test_a_turn_refused_before_it_begins_moves_no_session(
    tmp_path: Path, kind: str
) -> None:
    """REQ-FLOW-001."""
    at = flow(
        tmp_path,
        """
session = await coder.spawn()
await coder.run("one", session=session)
first, second = await coder.fork(session), await coder.fork(session)
said = [await refused(coder.run("bad", session=one)) for one in (session, second)]
said.append(await coder.run("two", session=first))
await coder.run("three", session=session)
return [*said, await refused(coder.run("four", session=second))]
""",
    )

    def turns(ask: Ask) -> Any:
        if ask.params["prompt"] == "bad":
            raise Refused(kind, "not this one")
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        said = started(daemon, at, agents=GIVEN).result()["value"]
        assert said == [kind, kind, "said two", "SessionError"]


def test_an_effort_and_a_budget_are_refused_before_where_the_turn_works(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-001, REQ-FLOW-016."""
    at = flow(
        tmp_path,
        """
session = await coder.spawn()
await coder.run("one", session=session)
child = await coder.fork(session)
said = []
for effort in ("unmet", "spent", "high", "auto", None):
    for where in ({"env": 3}, {"harness_env": 3}, {"env": 3, "harness_env": 4}):
        said.append(await refused(coder.run("bad", session=session, effort=effort, **where)))
return [*said, await coder.run("two", session=child)]
""",
    )

    def turns(ask: Ask) -> Any:
        if ask.params["prompt"] != "bad":
            return daemon.model.answers(ask)
        effort = ask.params.get("effort")
        if effort == "unmet":
            raise Refused("HarnessMissing", "no model for it")
        if effort == "spent":
            raise Refused("OutputTokensExceeded", "its budget is spent")
        assert ask.params["default_env"] not in {
            ask.params.get(one) for one in ("env", "harness_env")
        }
        raise Refused("NotFound", "There is no such environment.")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        said = started(daemon, at, agents=GIVEN).result()["value"]
        assert said == [
            *["HarnessMissing"] * 3,
            *["OutputTokensExceeded"] * 3,
            *["TypeError"] * 9,
            "said two",
        ]
        # What a budget has left is the daemon's to say, whatever the effort.
        assert len(daemon.seen("agent.run")) == 1 + 15 + 1


def test_an_effort_is_refused_before_a_command_the_role_has_not(tmp_path: Path) -> None:
    """REQ-FLOW-001."""
    at = flow(
        tmp_path,
        """
session, said = await plain.spawn(), []
for effort in ("unmet", "auto", "", None):
    for command in ("/goal be done", " /loop 5m look"):
        said.append(await refused(plain.run(command, session=session, effort=effort)))
return said
""",
    )

    def turns(ask: Ask) -> Any:
        assert ask.params["effort"] == "unmet"
        raise Refused("ValueError", "it cannot be asked to think at 'unmet'")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        said = started(daemon, at, agents=GIVEN).result()["value"]
        assert said == [*["ValueError"] * 2, *["CapabilityNotGranted"] * 6]


def test_a_session_nothing_holds_is_closed_while_the_flow_goes_on(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-030."""
    at = flow(
        tmp_path,
        """
async def stop(params): raise SessionError("not this one")
coder.on_stop(stop)
for _ in range(3):
    session = await coder.spawn()
    try:
        await coder.run("x", session=session)
    except SessionError:
        pass
session = None
return await coder.run("on", session=await coder.spawn())
""",
    )

    def turns(ask: Ask) -> Any:
        if ask.params["prompt"] == "on":
            waited(lambda: len(daemon.closing) >= 3)
            return daemon.model.answers(ask)
        with pytest.raises(Failed) as failed:
            daemon.call(
                "hook.fire",
                session=ask.params["session"],
                moment={"hook": "stop", "said": "s", "again": 0},
            ).result()
        error = failed.value
        raise Refused(error.kind, error.message, raised=error.data["raised"])

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, agents=GIVEN).result() == {"value": "said on"}
        assert len(daemon.closing) == 3


def test_a_session_that_cannot_be_kept_is_told_of_with_what_held_it(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-023."""
    at = flow(
        tmp_path,
        """
session, said = await coder.spawn(), []
for value in (session, {"here": [session]}, object()):
    try:
        ctx.state["no"] = value
    except StateNotSerializable as why:
        said.append([str(why), type(why.__cause__).__name__])
return said
""",
    )
    none = "coder: the session to keep has taken no turn to carry on from"
    kept = "cannot be kept in a flow's state"
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at, agents=GIVEN).result()["value"] == [
            [f"SessionView {kept}: {none}", "StateNotSerializable"],
            [f"dict {kept}: {none}", "StateNotSerializable"],
            [
                f"object {kept}: Object of type object is not JSON serializable",
                "TypeError",
            ],
        ]


def test_a_session_kept_in_a_state_is_carried_on_from_there(tmp_path: Path) -> None:
    """REQ-FLOW-023."""
    at = flow(
        tmp_path,
        """
if ctx.resumed:
    held = ctx.state["held"]["here"][0]
    ctx.state["again"] = held
    return await coder.run("on", session=held)
session = await coder.spawn()
said = [await refused(lambda: ctx.state.__setitem__("no", session))]
await coder.run("one", session=session)
ctx.state["held"] = {"here": [session, 1]}
said.append(await refused(lambda: ctx.state.__setitem__("no", object())))
turn = asyncio.create_task(coder.run("two", session=session))
await asyncio.sleep(0)
said.append(await refused(lambda: ctx.state.__setitem__("no", session)))
await turn
return [*said, "no" in ctx.state]
""",
    )
    kept: dict[str | None, dict[str, str]] = {}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.kept = kept
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": ["StateNotSerializable"] * 3 + [False]}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.kept, daemon.resumes = kept, True
        assert started(daemon, at, agents=GIVEN).result() == {"value": "said on"}
        (opened,) = daemon.seen("session.open")
        assert opened["kept"] == {
            "harness": "claude",
            "id": "native",
            "at": "",
            "role": "coder",
        }
        assert not daemon.seen("session.keep")
        assert kept[None]["again"] in kept[None]["held"]


def test_a_kept_session_of_a_role_that_has_changed_is_refused(tmp_path: Path) -> None:
    """REQ-FLOW-023."""
    at = flow(
        tmp_path,
        """
return [await refused(lambda key=key: ctx.state[key]) for key in sorted(ctx.state)]
""",
    )
    kept = {"harness": "claude", "id": "native", "at": ""}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.resumes = True
        # Of one agent now, and of none.
        daemon.kept = {
            None: {
                role: json.dumps({"\0session": {**kept, "role": role}})
                for role in ("coder[0]", "gone[0]", "gone")
            }
        }
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": ["SessionError"] * 3}


# ------------------------------------------------------------------------------------ hooks

MOMENTS: list[tuple[str, dict[str, Any], str, dict[str, Any]]] = [
    (
        "session_start",
        {},
        "SessionStartHookResult(context='c')",
        {"context": "c"},
    ),
    (
        "user_prompt_submit",
        {"prompt": "p"},
        "UserPromptSubmitHookResult(block=True, reason='r', context='c')",
        {"block": True, "reason": "r", "context": "c"},
    ),
    (
        "pre_tool_use",
        {"tool": "Bash", "input": {"command": "ls"}},
        "PreToolUseHookResult(block=True, reason='no')",
        {"block": True, "reason": "no"},
    ),
    (
        "permission_request",
        {"tool": "Bash", "input": {}},
        "PermissionRequestHookResult(allow=False, reason='no')",
        {"allow": False, "reason": "no"},
    ),
    ("notification", {"message": "m"}, "NotificationHookResult()", {}),
    (
        "stop",
        {"said": "s", "again": 2},
        "StopHookResult(block=True, reason='go on')",
        {"block": True, "reason": "go on"},
    ),
    ("session_end", {}, "SessionEndHookResult()", {}),
    (
        "subagent_start",
        {"subagent": "x", "task": "t"},
        "SubagentStartHookResult(context='c')",
        {"context": "c"},
    ),
    (
        "subagent_stop",
        {"subagent": "x", "said": "s"},
        "SubagentStopHookResult(block=False, reason='')",
        {"block": False, "reason": ""},
    ),
    (
        "ask_user",
        {"question": "q", "options": ["a", "b"]},
        "AskUserHookResult(answer='a')",
        {"answer": "a"},
    ),
]


def test_each_hook_is_told_its_moment_and_answers_it(tmp_path: Path) -> None:
    """REQ-FLOW-025."""
    names = [one for one, *_ in MOMENTS]
    lines = [
        "from contextvars import ContextVar",
        "MARK = ContextVar('MARK')",
        "heard = []",
    ]
    for name, _, result, _ in MOMENTS:
        lines += [
            f"async def {name}(params):",
            "    fields = {n: getattr(params, n) for n in params.__slots__}",
            "    where = current_env().workdir.name",
            "    held = [params.ctx is ctx, params.session is session]",
            "    heard.append([MARK.get(), *held, where, fields])",
            f"    return {result}",
            f"coder.on_{name}({name})",
        ]
    lines += [
        "MARK.set('at spawn')",
        "session = await coder.spawn()",
        "MARK.set('at the turn')",
        "await coder.run('x', session=session)",
        "coder.on_stop(None)",
        "coder.on_stop(None)",
        "return heard",
    ]
    at = flow(tmp_path, "\n".join(lines))
    said: dict[str, Any] = {}

    def turns(ask: Ask) -> Any:
        for name, fields, *_ in MOMENTS:
            fired = daemon.call(
                "hook.fire",
                session=ask.params["session"],
                moment={"hook": name, **fields},
            )
            said[name] = fired.result()
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        heard = started(daemon, at, agents=GIVEN).result()["value"]
        hung = [(one["hook"], one["hung"]) for one in daemon.seen("agent.hook")]
        assert hung == [*((name, True) for name in names), ("stop", False)]
    for (name, fields, _, verdict), told in zip(MOMENTS, heard, strict=True):
        assert said[name] == {"hook": name, **verdict}
        assert told[:4] == ["at the turn", True, True, "work"]
        assert told[4] == fields


@pytest.mark.parametrize("own", [False, True])
def test_what_a_hook_raises_is_raised_by_the_turn(tmp_path: Path, *, own: bool) -> None:
    """REQ-FLOW-019, REQ-FLOW-025."""
    made = "class Stop(Exception): ..." if own else "class Stop(SessionError): ..."
    at = flow(
        tmp_path,
        f"""
{made}
THE = Stop("enough")
async def stop(params): raise THE
coder.on_stop(stop)
try:
    await coder.run("x", session=await coder.spawn())
except Stop as error:
    return error is THE
""",
    )
    seen: list[Failed] = []

    def turns(ask: Ask) -> Any:
        with pytest.raises(Failed) as failed:
            daemon.call(
                "hook.fire",
                session=ask.params["session"],
                moment={"hook": "stop", "said": "s", "again": 0},
            ).result()
        seen.append(failed.value)
        data = failed.value.data
        raise Refused(data["kind"], failed.value.message, raised=data["raised"])

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, agents=GIVEN).result() == {"value": True}
    assert seen[0].kind == ("Raised" if own else "SessionError")


def test_a_deadline_a_hook_let_out_is_raised_by_the_turn_at_once(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-025: it is that of a flow the hook called, and no cancel is to come."""
    at = flow(
        tmp_path,
        """
async def stop(params): raise DurationExceeded("another's")
coder.on_stop(stop)
loop, session = asyncio.get_running_loop(), await coder.spawn()
before, said = loop.time(), []
for _ in range(5):
    try:
        await coder.run("x", session=session)
    except DurationExceeded as error:
        said.append(str(error))
return [said, loop.time() - before]
""",
    )
    graces = {"duration": False, "cost": True, "output_tokens": True}
    status = {"budget": {"duration": 60, "graceful": graces}, "usage": usage()}

    def turns(ask: Ask) -> Any:
        moment = {"hook": "stop", "said": "s", "again": 0}
        with pytest.raises(Failed) as failed:
            daemon.call(
                "hook.fire", session=ask.params["session"], moment=moment
            ).result()
        raised = failed.value.data["raised"]
        raise Refused("DurationExceeded", failed.value.message, raised=raised)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        daemon.on["call.status"] = lambda _: status
        said, took = started(daemon, at, agents=GIVEN).result()["value"]
        assert said == ["another's"] * 5
        assert took < 5


def test_a_hook_given_up_is_cancelled_and_the_turn_goes_on(tmp_path: Path) -> None:
    """REQ-FLOW-025, REQ-FLOW-017."""
    at = flow(
        tmp_path,
        """
heard = []
async def hook(params):
    try:
        await asyncio.sleep(3600)
    finally:
        heard.append("cancelled")
coder.on_pre_tool_use(hook)
said = await coder.run("x", session=await coder.spawn())
return [said, heard]
""",
    )

    def turns(ask: Ask) -> Any:
        session = ask.params["session"]
        moment: dict[str, Any] = {"hook": "pre_tool_use", "tool": "Bash", "input": {}}
        fired = daemon.call("hook.fire", session=session, moment=moment)
        waited(lambda: daemon.taken)
        daemon.tells("rpc.cancel", id=fired.id)
        with pytest.raises(Failed) as failed:
            fired.result()
        assert failed.value.kind == "Cancelled"
        nothing = {"hook": "notification", "message": "m"}
        assert daemon.call("hook.fire", session=session, moment=nothing).result() == {
            "hook": "notification"
        }
        with pytest.raises(Failed) as failed:
            daemon.call("hook.fire", session="none", moment=nothing).result()
        assert failed.value.kind == "NotFound"
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": ["said x", ["cancelled"]]}


def test_a_hook_that_answers_with_no_result_has_no_opinion(tmp_path: Path) -> None:
    """REQ-FLOW-025: every moment goes on as if none were hung, and a wrong answer is logged."""
    names = [one for one, *_ in MOMENTS]
    lines = [
        "def other(moment):",
        "    return NotificationHookResult() if moment != 'notification' else 3",
        *(
            f"coder.on_{one}(lambda params: asyncio.sleep(0, "
            f"other('{one}') if params.session is wrong else None))"
            for one in names
        ),
        "wrong = None",
        "said = await coder.run('x', session=await coder.spawn())",
        "print('from here')",
        "wrong = await coder.spawn()",
        "return [said, await coder.run('y', session=wrong)]",
    ]
    at = flow(tmp_path, "\n".join(lines))
    said: list[dict[str, Any]] = []

    def turns(ask: Ask) -> Any:
        session = ask.params["session"]
        for name, fields, *_ in MOMENTS:
            moment = {"hook": name, **fields}
            fired = daemon.call("hook.fire", session=session, moment=moment)
            said.append(fired.result())
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = turns
        run = started(daemon, at, agents=GIVEN)
        assert run.result() == {"value": ["said x", "said y"]}
        before, after = worker.log.split("from here")
    blank: dict[str, dict[str, Any]] = {
        "session_start": {"context": ""},
        "user_prompt_submit": {"block": False, "reason": "", "context": ""},
        "pre_tool_use": {"block": False, "reason": ""},
        "permission_request": {"allow": True, "reason": ""},
        "stop": {"block": False, "reason": ""},
        "subagent_start": {"context": ""},
        "subagent_stop": {"block": False, "reason": ""},
        "ask_user": {"answer": None},
    }
    assert said == [{"hook": one, **blank.get(one, {})} for one in names] * 2
    assert before == ""
    assert all(f"a {one} hook answered" in after for one in names)


def test_what_a_hook_says_that_is_empty_is_nothing(tmp_path: Path) -> None:
    """REQ-FLOW-025: a reason or a context of no text says as much as none, whatever it is."""
    at = flow(
        tmp_path,
        """
def says(result):
    return lambda params: asyncio.sleep(0, result)
coder.on_user_prompt_submit(
    says(UserPromptSubmitHookResult(block=1, reason=0, context=[]))
)
coder.on_session_start(says(SessionStartHookResult(context=False)))
coder.on_ask_user(says(AskUserHookResult(answer=0)))
return await coder.run('x', session=await coder.spawn())
""",
    )
    said: list[dict[str, Any]] = []

    def turns(ask: Ask) -> Any:
        for name in ("user_prompt_submit", "session_start", "ask_user"):
            fields = next(fields for one, fields, *_ in MOMENTS if one == name)
            moment = {"hook": name, **fields}
            fired = daemon.call(
                "hook.fire", session=ask.params["session"], moment=moment
            )
            said.append(fired.result())
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, agents=GIVEN).result() == {"value": "said x"}
    assert said == [
        {"hook": "user_prompt_submit", "block": True, "reason": "", "context": ""},
        {"hook": "session_start", "context": ""},
        {"hook": "ask_user", "answer": "0"},
    ]


def test_a_hook_cancelled_by_itself_has_no_opinion_inside_a_turn(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-025: the CLI that waits for it goes on, where a turn that does is cancelled."""
    names = [one for one, *_ in MOMENTS if one != "session_end"]
    lines = [
        "async def gone(params):",
        "    other = asyncio.create_task(asyncio.sleep(9))",
        "    asyncio.get_running_loop().call_soon(other.cancel)",
        "    await other",
        *(f"coder.on_{one}(gone)" for one in names),
        "return await coder.run('x', session=await coder.spawn())",
    ]
    at = flow(tmp_path, "\n".join(lines))
    said: dict[str, Any] = {}

    def turns(ask: Ask) -> Any:
        for name, fields, *_ in MOMENTS:
            if name not in names:
                continue
            moment = {"hook": name, **fields}
            fired = daemon.call(
                "hook.fire", session=ask.params["session"], moment=moment
            )
            try:
                said[name] = fired.result()
            except Failed as why:
                said[name] = why.kind
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, agents=GIVEN).result() == {"value": "said x"}
    around = {"session_start", "user_prompt_submit", "stop"}
    assert {one for one in names if said[one] == "Cancelled"} == around
    assert said["pre_tool_use"] == {
        "hook": "pre_tool_use",
        "block": False,
        "reason": "",
    }
    assert said["ask_user"] == {"hook": "ask_user", "answer": None}


def test_what_a_hook_on_an_end_raises_is_logged_with_where(tmp_path: Path) -> None:
    """REQ-FLOW-025: no turn is there to raise it."""
    at = flow(
        tmp_path,
        """
async def leaves(params):
    raise RuntimeError("as it ended")
coder.on_session_end(leaves)
return await coder.run('x', session=await coder.spawn())
""",
    )

    def turns(ask: Ask) -> Any:
        fired = daemon.call(
            "hook.fire", session=ask.params["session"], moment={"hook": "session_end"}
        )
        with pytest.raises(Failed):
            fired.result()
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = turns
        assert started(daemon, at, agents=GIVEN).result() == {"value": "said x"}
        waited(lambda: "RuntimeError: as it ended" in worker.log)
        assert "a session_end hook raised\nTraceback" in worker.log
        assert ", in leaves" in worker.log


def test_what_a_turn_calls_runs_where_the_turn_does(tmp_path: Path) -> None:
    """REQ-FLOW-025, REQ-FLOW-026: not where its session was opened, which holds before it."""
    at = flow(
        tmp_path,
        """
where = []
async def stop(params):
    where.append(current_env().workdir.name)
coder.on_stop(stop)
with await work.derive_subdir(subdir="spawned"):
    session = await coder.spawn()
with await work.derive_subdir(subdir="turn"):
    await coder.run("one", session=session)
await coder.run("two", session=session)
return [where, FILED]
""",
    )

    def turns(ask: Ask) -> Any:
        session = ask.params["session"]
        ticket = {"title": ask.params["prompt"]}
        said = daemon.call("tool.call", session=session, tool="file", arguments=ticket)
        assert said.result()["failed"] is False
        stop = {"hook": "stop", "said": "", "again": 0}
        daemon.call("hook.fire", session=session, moment=stop).result()
        return daemon.model.answers(ask)

    def derives(ask: Ask) -> Any:
        at = f"/work/{ask.params['how']['subdir']}"
        return {**daemon.model.answers(ask), "workdir": at}

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"], daemon.on["env.derive"] = turns, derives
        run = started(daemon, at, agents=GIVEN)
        assert run.result()["value"] == [
            ["turn", "work"],
            [["one", "turn"], ["two", "work"]],
        ]


def test_a_session_ending_is_heard_though_nothing_holds_it(tmp_path: Path) -> None:
    """REQ-FLOW-030, REQ-FLOW-025."""
    at = flow(
        tmp_path,
        """
async def ended(params):
    print("ended", type(params.session).__name__)
    return SessionEndHookResult()
coder.on_session_end(ended)
await coder.run("x", session=await coder.spawn())
await asyncio.sleep(0.2)
kept = await coder.spawn()
""",
    )

    def ends(session: str) -> None:
        moment: dict[str, Any] = {"hook": "session_end"}
        daemon.call("hook.fire", session=session, moment=moment).result()

    def closes(ask: Ask) -> Any:
        ends(ask.params["session"])

    def over(ask: Ask) -> Any:
        assert ask.params["ok"] is True
        ends(list(daemon.model.sessions)[-1])

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["session.close"] = closes
        daemon.on["call.end"] = over
        assert started(daemon, at, agents=GIVEN).result() == {"value": None}
        assert worker.log.count("ended") == 2


def test_a_session_outlives_its_call_until_every_call_under_it_ends(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-030, REQ-FLOW-025."""
    at = flow(
        tmp_path,
        """
given = {"envs": {}, "params": {}}
left = await load(":inner")("x", agents={"coder": coder}, **given)
await coder.run("under", session=await coder.spawn())
await left
await coder.run("over", session=await coder.spawn())
""",
        "class One(AgentCollection):",
        "    coder: Agent",
        "async def notified(params):",
        "    print('notified')",
        "    return NotificationHookResult()",
        "async def ended(params):",
        "    print('ended')",
        "    return SessionEndHookResult()",
        "@flow",
        "async def inner(task, *, agents: One, envs: EnvCollection, params: FlowParams):",
        "    coder = agents['coder']",
        "    coder.on_notification(notified)",
        "    coder.on_session_end(ended)",
        "    await coder.run('x', session=await coder.spawn())",
        "    given = {'agents': {}, 'envs': {}, 'params': {}}",
        "    left = asyncio.create_task(load(':last')('y', **given))",
        "    await asyncio.sleep(0.1)",
        "    return left",
        "@flow",
        "async def last(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: FlowParams):",
        "    await asyncio.sleep(1)",
        main="__init__:main",
        inner="__init__:inner",
        last="__init__:last",
    )
    said: list[Any] = []
    moments: dict[str, dict[str, Any]] = {
        "under": {"hook": "notification", "message": "m"},
        "over": {"hook": "session_end"},
    }

    def turns(ask: Ask) -> Any:
        moment = moments.get(ask.params["prompt"])
        if moment is not None:
            session = daemon.seen("agent.run")[0]["session"]
            fired = daemon.call("hook.fire", session=session, moment=moment)
            said.append((fired.result(), len(daemon.seen("call.end"))))
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = turns
        daemon.on["session.close"] = lambda ask: ask.held()
        assert started(daemon, at, agents=GIVEN).result() == {"value": None}
        assert said == [({"hook": "notification"}, 1), ({"hook": "session_end"}, 2)]
        assert "notified" in worker.log
        assert "ended" in worker.log


# ------------------------------------------------------------------- tools and command lines


def _served(
    tmp_path: Path, serves: Callable[[Daemon, str, Worker], None], body: str = ""
) -> Any:
    """Runs a flow whose one turn does this to the worker, by the daemon and the session."""
    at = flow(
        tmp_path,
        body
        + """
session = await coder.spawn()
with await work.derive_subdir(subdir="x"):
    await coder.run("x", session=session)
return FILED
""",
    )
    wrong: list[BaseException] = []

    def turns(ask: Ask) -> Any:
        try:
            serves(daemon, ask.params["session"], worker)
        except BaseException as error:  # noqa: BLE001 -- raised below, on the test's thread
            wrong.append(error)
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home") as worker:
        daemon.on["agent.run"] = turns
        said = started(daemon, at, agents=GIVEN).result()["value"]
        if wrong:
            raise wrong[0]
        return said


def test_an_agent_reads_of_a_tool_that_raised_what_it_did_of_python(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-026: 200 random exceptions, of the flow's own and not, with and without notes."""
    seed, dice = seeded()
    read: list[str] = []

    def serves(daemon: Daemon, session: str, worker: Worker) -> None:
        del worker
        for _ in range(200):
            given = {"n": dice.randrange(1 << 32)}
            asked = {"session": session, "tool": "raises", "arguments": given}
            said = daemon.call("tool.call", **asked).result()
            assert said["failed"], given
            read.append(said["text"])

    assert _served(tmp_path, serves) == read, seed


def test_an_agent_reads_what_a_tool_of_the_flow_answers(tmp_path: Path) -> None:
    """REQ-FLOW-026."""

    def serves(daemon: Daemon, session: str, worker: Worker) -> None:
        del worker

        def used(tool: str, **arguments: Any) -> Any:
            return daemon.call(
                "tool.call", session=session, tool=tool, arguments=arguments
            ).result()

        assert used("file", title="a") == {"text": "filed #1", "failed": False}
        assert used("rows") == {"text": '{"rows": [1, null]}', "failed": False}
        assert used("nothing") == {"text": "done", "failed": False}
        assert used("fails") == {"text": "ValueError: no such row", "failed": True}
        assert used("wordless") == {"text": "ValueError", "failed": True}
        assert used("spaced") == {"text": "ValueError: x", "failed": True}
        # By its whole name, where that is all there is to say.
        text = used("own")["text"]
        assert text.startswith("Own: ")
        assert text.endswith(".Own")
        assert used("mute")["text"].startswith("Mute: ")
        assert used("leaves") == {"text": "SystemExit: 4", "failed": True}
        refused = used("file", title=3)
        assert refused["failed"]
        assert refused["text"].startswith("ValidationError: ")
        for tool in ("tix", "none"):
            with pytest.raises(Failed) as failed:
                used(tool)
            assert failed.value.kind == "NotFound"
        waiting = daemon.call("tool.call", session=session, tool="waits", arguments={})
        waited(lambda: daemon.taken)
        daemon.tells("rpc.cancel", id=waiting.id)
        with pytest.raises(Failed) as failed:
            waiting.result()
        assert failed.value.kind == "Cancelled"

    # Run as the call they are of, where the session was opened.
    assert _served(tmp_path, serves) == [["a", "work"]]


def test_an_agent_runs_a_program_of_the_flow(tmp_path: Path) -> None:
    """REQ-FLOW-026."""

    def serves(daemon: Daemon, session: str, worker: Worker) -> None:
        def ran(*argv: str) -> Any:
            return daemon.call(
                "cli.run", session=session, tool="tix", argv=list(argv)
            ).result()

        done = ran("file", "--title", "a")
        assert done == {"code": 0, "out": "filed #1\n", "err": ""}
        assert ran("rows")["out"] == '{\n  "rows": [\n    1,\n    null\n  ]\n}\n'
        assert ran("leaves") == {"code": 4, "out": "", "err": ""}
        failed = ran("fails")
        assert (failed["code"], failed["err"]) == (1, "tix: ValueError: no such row\n")
        refused = ran("file", "--tilte", "a")
        assert refused["code"] == 2
        assert "usage: tix" in refused["err"]
        assert "--tilte" in refused["err"] or "--title" in refused["err"]
        assert "Files tickets." in ran("--help")["out"]
        waiting = daemon.call("cli.run", session=session, tool="tix", argv=["waits"])
        waited(lambda: daemon.taken)
        daemon.tells("rpc.cancel", id=waiting.id)
        with pytest.raises(Failed) as given_up:
            waiting.result()
        assert given_up.value.kind == "Cancelled"
        # Given up while its arguments are read, it never comes to call its function.
        argv = ["slowly", "--n", "1"]
        waiting = daemon.call("cli.run", session=session, tool="tix", argv=argv)
        waited(lambda: "reading" in worker.log)
        daemon.tells("rpc.cancel", id=waiting.id)
        with pytest.raises(Failed) as given_up:
            waiting.result()
        assert given_up.value.kind == "Cancelled"
        assert "called" not in worker.log
        with pytest.raises(Failed) as missing:
            daemon.call("cli.run", session=session, tool="file", argv=[]).result()
        assert missing.value.kind == "NotFound"

    assert _served(tmp_path, serves) == [["a", "work"]]
