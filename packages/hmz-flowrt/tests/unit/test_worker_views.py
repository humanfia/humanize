"""What a flow is handed does what its roles declared, and says why where it does not."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Worker,
    package,
    started,
    value,
    waited,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

#: Views of every kind, whose use each test writes.
VIEWS = """
import collections.abc
class Ticket(pydantic.BaseModel):
    title: str
def filed(ticket: Ticket):
    return {(1, 2): 3} if ticket.title == "odd" else f"filed {ticket.title}"
class Goer(Agent, GoalCommandAgentMixin, ForkAgentMixin):
    tools = (ReflectiveTool("file", "Files.", filed, Ticket),
             ReflectiveTool("file-one", "Files one.", filed, Ticket, mode="cli"))
class Agents(AgentCollection):
    coder: Goer
    plain: Agent
    person: Outworlder
    other: Outworlder
class Box(Env, BashEnvMixin, FilesEnvMixin, GitWorktreeEnvMixin, ScratchDirEnvMixin,
          TemporaryClonedDirEnvMixin): ...
class Shell(Env, ShellEnvMixin): ...
class Notes(Env, FilesEnvMixin, SubdirEnvMixin): ...
class Envs(EnvCollection):
    box: Box
    shell: Shell
    files: Notes
class Bench(Env, FilesEnvMixin, GPUEnvMixin):
    _gpu_count = 1
class Benches(EnvPool[Bench], GPUEnvPoolMixin):
    max_gpu_count = 4
class Pools(EnvPoolCollection):
    benches: Benches
async def refused(making):
    try:
        if callable(making): making()
        else: await making
    except Exception as error:
        return [type(error).__name__, str(error)]
@flow(resumable=True)
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams, pools: Pools, ctx):
    coder, plain, person, other = (agents[one] for one in ("coder", "plain", "person", "other"))
    box, shell, files, benches = envs["box"], envs["shell"], envs["files"], pools["benches"]
"""
GIVEN: dict[str, Any] = {
    "agents": {"coder": "A1", "plain": "A2"},
    "envs": {"box": "e0", "shell": "e0", "files": "e0"},
    "pools": {"benches": "p0"},
}


def flow(at: Path, body: str, rest: str = "", **entries: Any) -> Path:
    lines = body.strip("\n").splitlines()
    source = VIEWS + "\n".join(f"    {one}" for one in lines) + "\n" + rest
    return package(at / "demo", source, **entries)


def said_by(tmp_path: Path, body: str, rest: str = "", **entries: Any) -> Any:
    return value(flow(tmp_path, body, rest, **entries), tmp_path / "home", **GIVEN)


# ---------------------------------------------------------------------------- environments


def test_what_an_environments_role_did_not_declare_is_not_granted(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-019."""
    doing = [
        ("files", "exec", 'exec(["make"])'),
        ("files", "getenv", 'getenv("A")'),
        ("files", "environ", "environ()"),
        ("files", "setenv", 'setenv("A", "1")'),
        ("shell", "a script exec", 'exec("make")'),
        ("shell", "read", 'read("x")'),
        ("shell", "write", 'write("x", b"")'),
        ("shell", "derive_subdir", 'derive_subdir(subdir="x")'),
        ("shell", "derive_worktree", "derive_worktree()"),
        ("shell", "snapshot", "snapshot()"),
        ("shell", "rewind", 'rewind("HEAD")'),
        ("shell", "snapshots", "snapshots()"),
        ("shell", "derive_temp_clone", 'derive_temp_clone("t")'),
        ("shell", "destroy_temp_clone", 'destroy_temp_clone("t")'),
        ("shell", "derive_scratch", 'derive_scratch("s")'),
        ("shell", "destroy_scratch", 'destroy_scratch("s")'),
    ]
    each = ", ".join(f"await refused({role}.{call})" for role, _, call in doing)
    at = flow(tmp_path, f"return [{each}]")
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        for (role, what, _), (kind, message) in zip(doing, said, strict=True):
            assert kind == "CapabilityNotGranted", what
            assert message.startswith(f"{role}: {what} needs "), message
        reached = {one.split(".")[0] for one in daemon.order()}
        assert "env" not in reached


def test_what_is_not_a_variable_is_refused(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
names = ("", "A=B", "A\\0")
return [*[(await refused(shell.setenv(one, "1")))[0] for one in names],
    *[(await refused(shell.getenv(one)))[0] for one in names],
    (await refused(shell.setenv("A", "1\\0")))[0]]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        assert started(daemon, at, **GIVEN).result() == {"value": ["ValueError"] * 7}
        assert not daemon.seen("env.setenv", "env.exec")


def test_a_machine_that_cannot_say_its_variables_is_an_env_error(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-019."""
    at = flow(tmp_path, "return await refused(shell.environ())")
    failed = {"returncode": 127, "stdout": "", "stderr": "env: not found"}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.exec"] = lambda ask: failed if ask else None
        kind, message = started(daemon, at, **GIVEN).result()["value"]
        assert kind == "EnvError"
        assert "env: not found" in message


def test_what_is_on_its_way_is_a_coroutine_that_starts_only_when_driven(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-009, REQ-FLOW-017."""
    at = flow(
        tmp_path,
        """
def thrown(pending):
    try:
        pending.throw(LookupError)
    except LookupError: return True
said = []
for makes in (benches.acquire, lambda: box.derive_scratch("s"),
              lambda: box.derive_subdir(subdir="d")):
    pending = makes()
    pending.close()
    said.append([isinstance(pending, collections.abc.Coroutine), thrown(makes())])
env = await asyncio.ensure_future(benches.acquire())
await env.release()
return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [[True, True]] * 3
        assert len(daemon.seen("pool.acquire")) == 1
        assert not daemon.seen("env.derive")


def test_a_command_answers_a_result_that_reads_as_a_tuple(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    said = said_by(
        tmp_path,
        """
ran, shelled = await box.exec(["true"]), await box.shell("true")
code, out, err = ran
return [type(ran) is type(shelled) is ExecResult, [code, out, err] == [ran.returncode,
    ran.stdout, ran.stderr], shelled[0] == shelled.returncode]
""",
    )
    assert said == [True, True, True]


def test_a_scratch_directory_is_typed_as_asked(tmp_path: Path) -> None:
    """REQ-FLOW-009."""
    said = said_by(
        tmp_path,
        """
class Scratch(Env, FilesEnvMixin, SubdirEnvMixin): ...
class Bare(Env, ShellEnvMixin): ...
class Repo(Env, GitEnvMixin): ...
notes = await box.derive_scratch("n", as_=Scratch)
deeper = await notes.derive_subdir(subdir="deeper")
await deeper.write("x", b"1")
bare = await box.derive_scratch("b", as_=Bare)
return [deeper.role, await refused(notes.exec(["true"])),
    await refused(bare.derive_subdir(subdir="x")), await refused(box.derive_scratch("g", as_=Repo))]
""",
    )
    role, unshelled, undivided, no_repository = said
    assert role == "box"
    assert unshelled[0] == undivided[0] == "CapabilityNotGranted"
    assert "SubdirEnvMixin" in undivided[1]
    assert no_repository[0] == "CapabilityMissing"
    assert "no git repository" in no_repository[1]


def test_each_block_is_the_default_until_it_is_left(tmp_path: Path) -> None:
    """REQ-FLOW-009: for the turns taken in it, and in no other task."""
    at = flow(
        tmp_path,
        """
async def turn(says, **given):
    await plain.run(says, session=await plain.spawn(), **given)
await turn("0")
with box as same:
    assert same is box
    await turn("1")
    with shell:
        await turn("2")
        await turn("3", env=box)
    await turn("4")
await turn("5")
one, two = asyncio.Event(), asyncio.Event()
async def branch(env, go, wait):
    with env:
        go.set()
        await wait.wait()
        return current_env().role
with files:
    said = await asyncio.gather(branch(box, one, two), branch(shell, two, one))
    said.append(current_env().role)
return [*said, current_env().role]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == ["box", "shell", "files", ""]
        turns = daemon.seen("agent.run")
        assert [one["prompt"] for one in turns] == list("012345")
        (no, box, shell, given, again, left) = (one["default_env"] for one in turns)
        assert no == left
        assert box == again == turns[3]["env"]
        assert shell == given
        assert len({no, box, shell}) == 3


# ---------------------------------------------------------------------------------- pools


def test_a_callee_is_held_to_the_caps_of_its_own_pool(tmp_path: Path) -> None:
    """REQ-FLOW-011."""
    at = flow(
        tmp_path,
        """
inner, given = load(":inner"), {"agents": {}, "envs": {}, "params": {}}
return [await inner("x", **given, pools={"mine": benches}),
    await refused(inner("x", **given)), await refused(inner("x", **given, pools={"mine": 1}))]
""",
        """
class Small(EnvPool[Bench], GPUEnvPoolMixin):
    max_gpu_count = 1
class SmallPools(EnvPoolCollection):
    mine: Small
@flow
async def inner(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams,
                pools: SmallPools):
    async with pools["mine"].acquire() as env:
        return [env.gpu_count, *await refused(lambda: pools["mine"].acquire(gpu_count=2))]
""",
        main="__init__:main",
        inner="__init__:inner",
    )
    given, missing, wrong = value(at, tmp_path / "home", **GIVEN)
    assert given[:2] == [2, "ValueError"]
    assert "1 at most" in given[2]
    assert missing[0] == "MissingRole"
    assert wrong[0] == "RequirementError"


@pytest.mark.parametrize(
    ("declares", "says"),
    [
        ("envs: Clash, pools: Pools", "both an environment and a pool"),
        ("envs: EnvCollection, pools: Undercut", "under the 1"),
        ("envs: EnvCollection, pools: Halved", "whole number"),
        ("envs: EnvCollection, pools: Workspaces", "LocalEnv"),
    ],
)
def test_a_flow_whose_pools_cannot_be_is_refused(
    tmp_path: Path, declares: str, says: str
) -> None:
    """REQ-FLOW-013."""
    rest = f"""
class Here(LocalEnv): ...
class Clash(EnvCollection):
    benches: Bench
class Under(EnvPool[Bench], GPUEnvPoolMixin):
    total_gpu_count = 0
class Undercut(EnvPoolCollection):
    p: Under
class Half(EnvPool[Bench], CPUEnvPoolMixin):
    max_cpu_count = 1.5
class Halved(EnvPoolCollection):
    p: Half
class Workspaces(EnvPoolCollection):
    p: EnvPool[Here]
@flow
async def inner(task, *, agents: AgentCollection, params: FlowParams, {declares}): ...
"""
    entries = {"main": "__init__:main", "inner": "__init__:inner"}
    at = flow(tmp_path, "pass", rest, **entries)
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        with pytest.raises(Failed, match=says) as failed:
            daemon.call("flow.describe", at=str(at), entry="inner").result()
        assert failed.value.kind == "FlowDefinitionError"


# --------------------------------------------------------------------------------- agents


def test_a_prompt_is_a_command_only_where_it_is_the_whole_word(tmp_path: Path) -> None:
    """REQ-FLOW-019."""
    at = flow(
        tmp_path,
        """
session = await plain.spawn()
said = [(await refused(plain.run(one, session=session)))[0]
        for one in ("/goal ship", "/loop again", "  /goal x", "/goal")]
for one in ("/goals", "/help", "plain"):
    await plain.run(one, session=session)
await coder.run("/goal ship", session=await coder.spawn())
return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == ["CapabilityNotGranted"] * 4
        prompts = [one["prompt"] for one in daemon.seen("agent.run")]
        assert prompts == ["/goals", "/help", "plain", "/goal ship"]


def test_an_effort_goes_on_in_the_flows_own_words(tmp_path: Path) -> None:
    """REQ-FLOW-001."""
    at = flow(
        tmp_path,
        """
session = await plain.spawn()
for one in ("auto", "xhigh", "", None):
    await plain.run("x", session=session, effort=one)
return [(await refused(plain.run("x", session=session, effort=one)))[0] for one in (False, 42)]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == ["TypeError", "TypeError"]
        efforts = [one.get("effort") for one in daemon.seen("agent.run")]
        assert efforts == ["auto", "xhigh", None, None]


def test_a_session_says_what_it_is_and_has_nothing_to_fork_at_first(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-001."""
    said = said_by(
        tmp_path,
        """
session = await coder.spawn()
said = [repr(session), session.agent is coder, repr(coder)]
said.append(await refused(coder.fork(session)))
return said
""",
    )
    shown, own, agent, fork = said
    assert shown == "<session of coder>"
    assert own is True
    assert agent == "<agent coder: claude/opus:high>"
    assert fork[0] == "SessionError"
    assert "taken no turn" in fork[1]


def test_a_hook_taken_down_is_heard_no_more(tmp_path: Path) -> None:
    """REQ-FLOW-025."""
    at = flow(
        tmp_path,
        """
heard = []
async def stops(params):
    heard.append(params.said)
    return StopHookResult(block=True, reason="more")
session = await plain.spawn()
plain.on_stop(stops)
await plain.run("one", session=session)
plain.on_stop(None)
await plain.run("two", session=session)
return heard
""",
    )
    verdicts: list[Any] = []

    def turns(ask: Ask) -> Any:
        moment = {"hook": "stop", "said": ask.params["prompt"], "again": 0}
        fired = daemon.call("hook.fire", session=ask.params["session"], moment=moment)
        verdicts.append(fired.result()["block"])
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, **GIVEN).result() == {"value": ["one"]}
        assert verdicts == [True, False]


#: A callee that offers functions of its own to an agent whose caller's role has none.
OFFERS = """
class Offered(AgentCollection):
    worker: Goer
@flow
async def inner(task, *, agents: Offered, envs: EnvCollection, params: FlowParams):
    worker = agents["worker"].derive(permission=Permission())
    return await worker.run(task, session=await worker.spawn())
"""


def test_a_callee_offers_its_own_roles_functions_at_every_call(tmp_path: Path) -> None:
    """REQ-FLOW-026."""
    at = flow(
        tmp_path,
        """
inner = load(":inner")
return [await inner("x", agents={"worker": plain}, envs={}, params={}) for _ in range(2)]
""",
        OFFERS,
        main="__init__:main",
        inner="__init__:inner",
    )
    ran: list[Any] = []

    def turns(ask: Ask) -> Any:
        session = ask.params["session"]

        def used(**arguments: Any) -> str:
            return daemon.call(
                "tool.call", session=session, tool="file", arguments=arguments
            ).result()["text"]

        ran.append(used(title="t"))
        ran.append(used().splitlines()[0])
        for argv in (["--title", "alone"], [], ["--help"]):
            said = daemon.call("cli.run", session=session, tool="file-one", argv=argv)
            ran.append(said.result())
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, **GIVEN).result() == {"value": ["said x"] * 2}
    assert len(ran) == 10
    for filed, lacking, alone, without, helped in (ran[:5], ran[5:]):
        assert filed == "filed t"
        assert lacking.startswith("ValidationError: ")
        assert alone == {"code": 0, "out": "filed alone\n", "err": ""}
        assert without["code"] == 2
        assert "--title" in without["err"]
        assert helped["code"] == 0
        assert "--title" in helped["out"]


def test_a_program_that_answers_with_what_cannot_be_printed_fails(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-026: with its name, and what it is of, as where its function raises."""
    at = flow(tmp_path, "return await coder.run('x', session=await coder.spawn())")
    said: list[Any] = []

    def turns(ask: Ask) -> Any:
        session = ask.params["session"]
        argv = ["--title", "odd"]
        ran = daemon.call("cli.run", session=session, tool="file-one", argv=argv)
        said.append(ran.result())
        return daemon.model.answers(ask)

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["agent.run"] = turns
        assert started(daemon, at, **GIVEN).result() == {"value": "said x"}
    why = "keys must be str, int, float, bool or None, not tuple"
    assert said == [{"code": 1, "out": "", "err": f"file-one: TypeError: {why}\n"}]


# ----------------------------------------------------------------------------- outworlders


def test_an_outworlder_says_what_it_is_and_is_not_narrowed(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    said = said_by(
        tmp_path,
        """
session = await person.spawn()
for one in ("auto", "", None):
    await person.run("x", session=session, effort=one)
return [
    [person.role, str(person.harness), person.model, person.provider, person.effort],
    session.usage == Usage(), hasattr(person, "fork"), person.derive() is person,
    person.derive(permission=Permission(preset="read-only")) is person,
    *[await refused(one) for one in (
        lambda: person.derive(permission=Permission(granular=(allow("~"),))),
        lambda: person.derive(permission="all"), lambda: person.derive(skills=("x",)))]]
""",
    )
    what, unspent, forks, same, narrowed, wider, untyped, skilled = said
    assert what == ["person", "acp", "", "", ""]
    assert [unspent, forks, same, narrowed] == [True, False, True, True]
    assert wider[0] == skilled[0] == "CapabilityNotGranted"
    assert "wider" in wider[1]
    assert untyped[0] == "TypeError"


def test_a_session_is_with_the_outworlder_that_opened_it(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    at = flow(
        tmp_path,
        """
made = Outworlder.new()
theirs, of_made, of_agent = await other.spawn(), await made.spawn(), await plain.spawn()
context = [Markdown(text="x")]
return [(await refused(one))[0] for one in (
    made.run("x", session=theirs), person.run("x", session=of_made),
    person.show(context, session=of_made), person.run("x", session=of_agent),
    plain.run("x", session=theirs))]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == ["SessionError"] * 5
        assert not daemon.seen("outworlder.run", "outworlder.show", "agent.run")


def test_a_face_is_given_by_either_way_and_is_one(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    at = flow(
        tmp_path,
        """
face = Face(html="<p>", title="t")
await person.spawn(face)
await person.spawn(face=face)
return [await refused(person.spawn("<p>")), await refused(person.show("x", session=None))]
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        unlike, text = started(daemon, at, **GIVEN).result()["value"]
        assert unlike[0] == text[0] == "TypeError"
        assert "not a Face" in unlike[1]
        assert "is text" in text[1]
        first, second = daemon.seen("outworlder.open")
        assert first["face"] == second["face"]
        assert first["face"]["html"] == "<p>"


def test_a_context_past_its_limit_is_refused_whoever_is_there(tmp_path: Path) -> None:
    """REQ-FLOW-028."""
    at = flow(
        tmp_path,
        """
async def answers(params): return OutworlderRunHookResult(output="yes")
nobody, hooked = Outworlder.new(), Outworlder.new()
hooked.on_outworlder_run(answers)
big, said = [Markdown(text="x" * (16 << 20))], []
for one in (person, nobody, hooked):
    session = await one.spawn()
    said += [await refused(one.run("x", session=session, context=big)),
             await refused(one.show(big, session=session))]
await nobody.show([Markdown(text="nobody")], session=await nobody.spawn())
return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert [one[0] for one in said] == ["ValueError"] * 6
        assert all("past 16 MiB" in one[1] for one in said)
        assert not daemon.seen("outworlder.run", "outworlder.show")


def test_a_hook_may_answer_what_its_model_reads(tmp_path: Path) -> None:
    """REQ-FLOW-028: and nobody there answers what a model has by default, or nothing."""
    said = said_by(
        tmp_path,
        """
class Note(pydantic.BaseModel):
    note: str = "none"
class Chosen(pydantic.BaseModel):
    note: str = "none"
    @pydantic.model_validator(mode="after")
    def chosen(self):
        if self.note == "none": raise ValueError("choose one")
        return self
made, told = Outworlder.new(), []
session = await made.spawn()
said = [await made.run("x", session=session)]
said.append((await made.run("x", session=session, output_schema=Note)).note)
said.append((await refused(made.run("x", session=session, output_schema=Chosen)))[0])
async def answers(params):
    told.append(params.output_schema is Note)
    return OutworlderRunHookResult(output={"note": "seen"})
made.on_outworlder_run(answers)
said.append((await made.run("x", session=session, output_schema=Note)).note)
return [*said, *told]
""",
    )
    assert said == ["", "none", "OutworlderAway", "seen", True]


# ----------------------------------------------------------------------------------- state


def test_a_session_that_cannot_be_kept_is_refused_as_it_is_written(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-023."""
    at = flow(
        tmp_path,
        """
async def keeps(session, state=ctx.state):
    state["s"] = session
turned = await plain.spawn()
await plain.run("go", session=turned)
said = [await refused(keeps(await plain.spawn())), await refused(keeps(await person.spawn()))]
HANDED.append(turned)
said.append(await refused(load(":inner")("x", agents={}, envs={}, params={})))
return [*said, "s" in ctx.state]
""",
        """
HANDED = []
@flow(resumable=True)
async def inner(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams, ctx):
    ctx.state["s"] = HANDED[0]
""",
        main="__init__:main",
        inner="__init__:inner",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        *refusals, kept = started(daemon, at, **GIVEN).result()["value"]
        assert [one[0] for one in refusals] == ["StateNotSerializable"] * 3
        for one, why in zip(
            refusals,
            ("taken no turn", "an outworlder's session", "of the flow call it is of"),
            strict=True,
        ):
            assert why in one[1]
        assert kept is False
        assert not daemon.seen("state.set")


def test_a_session_read_back_is_one_of_its_own_from_where_it_was_kept(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-023."""
    at = flow(
        tmp_path,
        """
session = await coder.spawn()
await coder.run("one", session=session)
ctx.state["at"] = {"round": 1, "held": [session, "text"]}
await coder.run("two", session=session)
first, again = ctx.state["at"]["held"][0], ctx.state.get("at")["held"][0]
ctx.state["again"] = again
third = ctx.state["again"]
said = [first is session, first is again, third is again, ctx.state["at"]["held"][1]]
await coder.run("on", session=third)
return said
""",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        said = started(daemon, at, **GIVEN).result()["value"]
        assert said == [False, False, False, "text"]
        assert len(daemon.seen("session.keep")) == 1
        fresh, carried = daemon.seen("session.open")
        assert "kept" not in fresh
        assert carried["kept"]["id"] == "native"
        one, two, on = (turn["session"] for turn in daemon.seen("agent.run"))
        assert one == two != on


def test_a_state_reads_as_the_json_it_is_kept_as(tmp_path: Path) -> None:
    """REQ-FLOW-023."""
    said = said_by(
        tmp_path,
        """
state, held = ctx.state, [1, 2]
state["list"], state["tuple"], state["dict"] = held, (1, "a"), {1: "one"}
held.append(3)
said = [state["list"], state["tuple"], state["dict"], len(state), list(state)]
state["list"].append(4)
state.get("list").append(5)
said.append(state["list"])
log = state["list"]
log.append(6)
state["list"] = log
said += [state["list"], "nothing" in state, state.get("nothing", 7), repr(state)]
missing = await refused(lambda: state["nothing"])
state["list"] = own = {"\\0session": "a flow's own", "and": "more"}
said.append(state["list"] == own)
return [*said, missing[0]]
""",
    )
    assert said[:9] == [
        [1, 2],
        [1, "a"],
        {"1": "one"},
        3,
        ["list", "tuple", "dict"],
        [1, 2],
        [1, 2, 6],
        False,
        7,
    ]
    held = {"list": [1, 2, 6], "tuple": [1, "a"], "dict": {"1": "one"}}
    assert said[9] == f"FlowState({held!r})"
    assert said[10:] == [True, "KeyError"]


# ------------------------------------------------------------------------- roles of several


def test_a_role_of_several_comes_in_the_container_it_was_declared_as(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-013."""
    at = flow(
        tmp_path,
        """
inner, given = load(":inner"), {"envs": {}, "params": {}}
team = {"lead": plain, "several": (plain, coder), "many": [coder]}
return [await inner("x", agents={**team, "more": [plain]}, **given),
    await inner("x", agents=team, **given),
    await refused(inner("x", agents={**team, "lead": [plain]}, **given))]
""",
        """
from collections.abc import Sequence
class Team(AgentCollection):
    lead: Agent
    several: list[Agent]
    many: Sequence[Agent]
    more: NotRequired[tuple[Agent, ...]]
    none: list[Agent] | None = None
@flow
async def inner(task, *, agents: Team, envs: EnvCollection, params: FlowParams):
    said = []
    for one in (agents.several, agents.many, agents.get("more", ())):
        said.append([type(one).__name__, [each.role for each in one]])
    return [*said, agents.none]
""",
        main="__init__:main",
        inner="__init__:inner",
    )
    whole, less, listed = value(at, tmp_path / "home", **GIVEN)
    several = ["list", ["several[0]", "several[1]"]]
    many = ["tuple", ["many[0]"]]
    assert whole == [several, many, ["tuple", ["more[0]"]], None]
    assert less == [several, many, ["tuple", []], None]
    assert listed[0] == "RequirementError"


# --------------------------------------------------------------------- what a call was told


def test_a_callee_hears_its_params_as_its_model_reads_them(tmp_path: Path) -> None:
    """REQ-FLOW-021, REQ-FLOW-027."""
    said = said_by(
        tmp_path,
        """
inner = load(":inner")
return [await inner("x", agents={}, envs={}, params=one) for one in (
    {}, {"rounds": "3"}, {"rounds": 2, "tags": '["a", "b"]'}, Rounds(rounds=5), FlowParams())]
""",
        """
class Rounds(FlowParams):
    rounds: int = 1
    tags: list[str] = []
@flow
async def inner(task, *, agents: AgentCollection, envs: EnvCollection, params: Rounds):
    return [params.rounds, params.tags]
""",
        main="__init__:main",
        inner="__init__:inner",
    )
    assert said == [[1, []], [3, []], [2, ["a", "b"]], [5, []], [1, []]]


def test_a_flow_that_fails_partway_has_kept_what_it_wrote(tmp_path: Path) -> None:
    """REQ-FLOW-023."""
    at = flow(
        tmp_path,
        """
ctx.state["round"] = ctx.state.get("round", 0) + 1
if task == "fail": raise RuntimeError("partway")
return [ctx.resumed, ctx.state["round"]]
""",
    )
    kept: dict[str | None, dict[str, str]] = {}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.kept = kept
        with pytest.raises(Failed, match="partway"):
            started(daemon, at, task="fail", **GIVEN).result()
        waited(lambda: bool(daemon.seen("call.end")))
        assert daemon.seen("call.end")[0]["ok"] is False
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.kept, daemon.resumes = kept, True
        assert started(daemon, at, **GIVEN).result() == {"value": [True, 2]}
