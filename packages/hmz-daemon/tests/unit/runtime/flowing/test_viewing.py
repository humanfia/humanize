"""What a flow is handed: views that let it do exactly what its roles declared."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, cast

import pydantic
import pytest

from hmz.flows import (
    Agent,
    AgentCollection,
    BashEnvMixin,
    Budget,
    CapabilityMissing,
    CapabilityNotGranted,
    ClaudeCodeAgent,
    CostUnknown,
    Env,
    EnvCollection,
    EnvDriverKind,
    EnvError,
    FilesEnvMixin,
    FlowContext,
    FlowParams,
    ForkAgentMixin,
    ForkInPlaceAgentMixin,
    GitEnvMixin,
    GitWorktreeEnvMixin,
    HarnessKind,
    HookKind,
    LiteLLMAgent,
    Machine,
    OutputSchemaError,
    OutworlderAway,
    OutworlderRunHookResult,
    Permission,
    PreToolUseHookResult,
    ReflectiveCommand,
    ReflectiveTool,
    ScratchDirEnvMixin,
    SessionError,
    ShellEnvMixin,
    SteeringAgentMixin,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
    UnsupportedOperation,
    Usage,
    allow,
    flow,
)
from hmz.model.budget import Counting, Strictness
from hmz.runtime.flowing.declaring import Grant
from hmz.runtime.flowing.fakes import (
    FakeAgentDriver,
    FakeEnvDriver,
    FakeOutworlder,
    run_fake,
)
from hmz.runtime.flowing.spi import (
    ENV_CAPABILITIES,
    Harnessing,
    Limits,
    Placement,
    default_result,
)
from hmz.runtime.flowing.viewing import (
    CALLING,
    AgentView,
    EnvView,
    HeldEnv,
    MachineView,
    Made,
    OutworlderView,
    SessionView,
    Source,
    Uncounted,
    limits_of,
)


class Run:
    """What a view reaches of the run: what was derived in it, and what it holds."""

    def __init__(self) -> None:
        self.derived: dict[int, object] = {}
        self.releases: dict[int, object] = {}
        self.held: list[HeldEnv] = []
        self.forgot: list[tuple[object, str, str]] = []
        self.variables: dict[int, tuple[object, dict[str, str | None]]] = {}

    def holds(self, env: HeldEnv) -> None:
        self.held.append(env)

    def forget(self, driver: object, kind: str, name: str) -> None:
        self.forgot.append((driver, kind, name))


class Node:
    """The flow call a view belongs to, as far as a view asks it anything."""

    def __init__(self) -> None:
        self.run = Run()
        self.checks = 0
        self.made_here: list[tuple[str, str]] = []
        self.unmade_here: list[tuple[str, str]] = []

    def check(self) -> None:
        self.checks += 1

    def made(self, view: object, kind: str, id: str, derived: object) -> None:  # noqa: A002
        self.made_here.append((kind, id))

    def unmade(self, driver: object, kind: str, id: str) -> None:  # noqa: A002
        self.unmade_here.append((kind, id))


def _node() -> Any:
    return Node()


def _env(
    capabilities: frozenset[type] = ENV_CAPABILITIES, **files: str
) -> tuple[EnvView, Any]:
    node = _node()
    driver = FakeEnvDriver(files, run={("make",): (0, "built", "")})
    return EnvView(
        driver, Grant.of(capabilities), node, "repo", "repo=local/work"
    ), node


# ----------------------------------------------------------------------------- environments


async def test_an_env_view_says_what_its_driver_is() -> None:
    view, _ = _env()

    assert (view.driver, view.provider, view.workdir, view.role) == (
        EnvDriverKind.LOCAL,
        "",
        PurePosixPath("/work"),
        "repo",
    )
    assert (view.cpu_count, view.memory, view.gpu_count, view.gpu_memory) == (
        8,
        64 << 30,
        0,
        0,
    )
    assert view.available
    assert view.chain == "repo=local/work"
    assert isinstance(view.spi, FakeEnvDriver)
    assert repr(view) == "<env repo: repo=local/work>"


@pytest.mark.parametrize(
    ("capabilities", "doing"),
    [
        (frozenset[type](), "exec"),
        (frozenset({FilesEnvMixin}), "getenv"),
        (frozenset({FilesEnvMixin}), "environ"),
        (frozenset({FilesEnvMixin}), "setenv"),
        (frozenset({ShellEnvMixin}), "a script exec"),
        (frozenset({ShellEnvMixin}), "read"),
        (frozenset({ShellEnvMixin}), "write"),
        (frozenset({ShellEnvMixin}), "derive_worktree"),
        (frozenset({ShellEnvMixin}), "snapshot"),
        (frozenset({ShellEnvMixin}), "rewind"),
        (frozenset({ShellEnvMixin}), "snapshots"),
        (frozenset({ShellEnvMixin}), "derive_temp_clone"),
        (frozenset({ShellEnvMixin}), "destroy_temp_clone"),
        (frozenset({ShellEnvMixin}), "derive_scratch"),
        (frozenset({ShellEnvMixin}), "destroy_scratch"),
    ],
)
async def test_what_the_role_did_not_declare_is_not_granted(
    capabilities: frozenset[type], doing: str
) -> None:
    view, node = _env(capabilities)
    calls: dict[str, Any] = {
        "exec": lambda: view.exec(["make"]),
        "getenv": lambda: view.getenv("A"),
        "environ": view.environ,
        "setenv": lambda: view.setenv("A", "1"),
        "a script exec": lambda: view.exec("make"),
        "read": lambda: view.read("x"),
        "write": lambda: view.write("x", b""),
        "derive_worktree": view.derive_worktree,
        "snapshot": view.snapshot,
        "rewind": lambda: view.rewind("HEAD"),
        "snapshots": view.snapshots,
        "derive_temp_clone": lambda: view.derive_temp_clone("t"),
        "destroy_temp_clone": lambda: view.destroy_temp_clone("t"),
        "derive_scratch": lambda: view.derive_scratch("s"),
        "destroy_scratch": lambda: view.destroy_scratch("s"),
    }

    with pytest.raises(CapabilityNotGranted, match=f"repo: {doing} needs"):
        await calls[doing]()
    assert node.checks == 0


async def test_what_was_declared_is_done_by_the_driver() -> None:
    view, node = _env(
        frozenset({ShellEnvMixin, BashEnvMixin, FilesEnvMixin, GitEnvMixin}),
        a="1",
    )

    assert await view.exec(argv=("make",)) == (0, "built", "")
    assert (await view.exec(script="echo hi"))[0] == 127
    await view.write("b", b"2")
    assert await view.read("b") == b"2"
    ref = await view.snapshot("s")
    await view.rewind(ref)
    assert await view.snapshots() == [ref]
    assert node.checks == 7


@pytest.mark.parametrize(
    ("args", "named"),
    [((), {}), ((["a"], "b"), {}), ((["a"],), {"script": "b"}), ((), {"cmd": ["a"]})],
)
async def test_exec_takes_one_command(
    args: tuple[Any, ...], named: dict[str, Any]
) -> None:
    view, _ = _env()

    with pytest.raises(TypeError, match="one command"):
        await view.exec(*args, **named)


def _shell(**variables: str) -> tuple[EnvView, FakeEnvDriver, Any]:
    node = _node()
    driver = FakeEnvDriver(variables=variables)
    grant = Grant.of(frozenset({ShellEnvMixin, BashEnvMixin, SubdirEnvMixin}))
    return EnvView(driver, grant, node, "repo", "repo=local/work"), driver, node


async def test_variables_are_the_machines_until_one_is_set() -> None:
    view, driver, _ = _shell(HOME="/home/me", LANG="C")

    assert await view.environ() == {"HOME": "/home/me", "LANG": "C"}
    assert await view.getenv("LANG") == "C"
    assert await view.getenv("NONE") is None
    # Asked with nothing laid over the machine's, every program is run as it was before.
    await view.exec(["true"])
    assert driver.given[-1] == {}


async def test_what_is_set_is_laid_over_the_machines_for_every_later_command() -> None:
    view, driver, node = _shell(HOME="/home/me", LANG="C")

    await view.setenv("LANG", "en_US.UTF-8")
    await view.setenv("TOKEN", "a=b c")
    await view.setenv("HOME", None)
    await view.exec(["true"])
    await view.shell("echo $LANG")

    assert (
        driver.given[-2:]
        == [{"LANG": "en_US.UTF-8", "TOKEN": "a=b c", "HOME": None}] * 2
    )
    assert await view.environ() == {"LANG": "en_US.UTF-8", "TOKEN": "a=b c"}
    assert await view.getenv("HOME") is None
    assert await view.getenv("TOKEN") == "a=b c"
    await view.setenv("HOME", "/elsewhere")
    assert await view.getenv("HOME") == "/elsewhere"
    assert node.checks == 10


async def test_another_view_of_the_same_environment_sees_what_was_set() -> None:
    view, driver, node = _shell()
    await view.setenv("A", "1")

    # As a callee handed the environment sees it: another view of the same driver.
    callee = EnvView(driver, view.grant, node, "callee", "repo=local/work")

    assert await callee.getenv("A") == "1"


async def test_a_derived_environment_starts_with_a_copy_of_the_variables() -> None:
    view, _, _ = _shell()
    await view.setenv("A", "1")

    sub = await view.derive_subdir(subdir="sub")
    await sub.setenv("A", "2")
    await view.setenv("B", "3")

    assert await view.getenv("A") == "1"
    assert await sub.getenv("A") == "2"
    assert await sub.getenv("B") is None


@pytest.mark.parametrize(
    ("name", "value"),
    [("", "1"), ("A=B", "1"), ("A\0", "1"), ("A", "1\0")],
)
async def test_what_is_not_a_variable_is_refused(name: str, value: str) -> None:
    view, _, node = _shell()

    with pytest.raises(ValueError, match="not a"):
        await view.setenv(name, value)
    if value == "1":
        with pytest.raises(ValueError, match="not a variable"):
            await view.getenv(name)
    assert node.run.variables == {}


async def test_a_machine_that_cannot_say_its_variables_is_an_env_error() -> None:
    node = _node()
    driver = FakeEnvDriver(run={("env", "-0"): (127, "", "env: not found")})
    view = EnvView(driver, Grant.of(frozenset({ShellEnvMixin})), node, "r", "r=x")

    with pytest.raises(EnvError, match="env: not found"):
        await view.environ()


async def test_what_is_derived_is_a_view_of_the_same_role_named_by_how_it_was_derived() -> (
    None
):
    capabilities = frozenset(
        {
            GitWorktreeEnvMixin,
            TemporaryClonedDirEnvMixin,
            ScratchDirEnvMixin,
            SubdirEnvMixin,
        }
    )
    view, node = _env(capabilities)

    sub = await view.derive_subdir(subdir="sub")
    tree = await view.derive_worktree(ref="main")
    copy = await view.derive_temp_clone("t")
    scratch = await view.derive_scratch("s")
    await view.destroy_temp_clone("t")
    await view.destroy_scratch("s")

    assert [one.chain for one in (sub, tree, copy, scratch)] == [
        "repo=local/work#subdir(sub)",
        "repo=local/work#worktree(main,)",
        "repo=local/work#temp_clone(t)",
        "repo=local/work#scratch(s)",
    ]
    assert all(
        type(one) is EnvView and one.role == "repo"
        for one in (sub, tree, copy, scratch)
    )
    assert all(one.grant is view.grant for one in (sub, tree, copy, scratch))
    assert sub.workdir == PurePosixPath("/work/sub")
    assert len(node.run.derived) == 4
    assert node.made_here == [("temp_clone", "t"), ("scratch", "s")]
    assert node.unmade_here == [("temp_clone", "t"), ("scratch", "s")]
    # Each is held by the run, under the one it came of, until it is destroyed.
    assert [(one.chain, one.parent) for one in node.run.held] == [
        (one.chain, "repo=local/work") for one in (sub, tree, copy, scratch)
    ]
    assert [one.made for one in node.run.held] == [
        None,
        None,
        (id(view.spi), "temp_clone", "t"),
        (id(view.spi), "scratch", "s"),
    ]
    assert node.run.forgot == [
        (view.spi, "temp_clone", "t"),
        (view.spi, "scratch", "s"),
    ]


async def test_what_a_call_made_is_removed_when_it_is_released() -> None:
    driver = FakeEnvDriver()
    await driver.derive_temp_clone("t", holder="me")
    await driver.derive_scratch("s")

    run = Run()
    await Made(driver, "temp_clone", "t", cast("Any", run)).release()
    await Made(driver, "scratch", "s").release()

    assert (driver.clones, driver.scratches) == ([], [])
    assert run.forgot == [(driver, "temp_clone", "t")]


# ---------------------------------------------------------------------------------- agents


def _agent(
    capabilities: frozenset[type] = frozenset(),
    permission: Permission | None = None,
    skills: tuple[str, ...] = (),
) -> tuple[AgentView, FakeAgentDriver, Any]:
    driver = FakeAgentDriver(model="opus", effort="high", provider="work")
    node = _node()
    grant = Grant.of(capabilities, permission or Permission(), skills)
    return AgentView(driver, grant, node, "coder"), driver, node


def test_an_agent_view_says_what_its_driver_is() -> None:
    view, driver, _ = _agent()

    assert (view.harness, view.model, view.effort, view.provider, view.role) == (
        HarnessKind.CLAUDE,
        "opus",
        "high",
        "work",
        "coder",
    )
    assert view.driver is driver
    assert repr(view) == "<agent coder: claude/opus:high>"


def test_derive_narrows_and_never_widens() -> None:
    view, _, _ = _agent(
        frozenset({SteeringAgentMixin}),
        Permission(),
        ("a", "b"),
    )
    reading = Permission(preset="read-only")

    narrowed = view.derive(permission=reading, skills=("a",))
    same = view.derive()

    assert narrowed.grant.permission == reading
    assert narrowed.grant.skills == ("a",)
    assert narrowed.grant.capabilities == view.grant.capabilities
    assert same.grant is view.grant
    with pytest.raises(CapabilityNotGranted, match="wider"):
        narrowed.derive(permission=Permission())
    with pytest.raises(CapabilityNotGranted, match="b is not among"):
        narrowed.derive(skills=("b",))
    with pytest.raises(TypeError, match="not a Permission"):
        view.derive(permission="all")  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    "hang",
    ["on_permission_request", "on_subagent_start", "on_subagent_stop", "on_ask_user"],
)
def test_a_hook_only_some_harnesses_reach_needs_its_mixin(hang: str) -> None:
    view, _, _ = _agent()

    async def hook(params: Any) -> Any:
        return None

    with pytest.raises(CapabilityNotGranted, match="hook needs"):
        getattr(view, hang)(hook)


async def test_fork_needs_a_fork_mixin_on_the_role() -> None:
    view, _, _ = _agent()
    session = await view.spawn()

    with pytest.raises(CapabilityNotGranted, match="fork needs"):
        await view.fork(session)


async def test_a_session_is_opened_by_its_first_turn_and_owned_by_its_agent() -> None:
    view, _, node = _agent(frozenset({SteeringAgentMixin, ForkInPlaceAgentMixin}))
    other, _, _ = _agent(frozenset({ForkInPlaceAgentMixin}))

    session = await view.spawn()

    assert type(session) is SessionView
    assert (session.id, session.usage, session.agent) == (None, Usage(), view)
    assert node.checks == 1
    assert repr(session) == "<session of coder>"
    with pytest.raises(SessionError, match="no turn is in flight"):
        await view.steer("x", session=session)
    with pytest.raises(SessionError, match="taken no turn"):
        await view.fork(session)
    with pytest.raises(SessionError, match="not one of this agent's"):
        await other.fork(session)
    with pytest.raises(CapabilityNotGranted, match="steer needs"):
        await other.steer("x", session=session)


# --------------------------------------------------------------------- an agent in a run


class Plain(AgentCollection):
    coder: Agent


class Goals(AgentCollection):
    coder: ClaudeCodeAgent


class Model(AgentCollection):
    model: LiteLLMAgent


class Repo(EnvCollection):
    repo: Env


class NoEnvs(EnvCollection):
    pass


class Prompt(FlowParams):
    prompt: str = "hi"


class Fix(pydantic.BaseModel):
    done: bool = False


@flow(agents=Plain, envs=NoEnvs, params=Prompt)
async def plain(
    task: str, *, agents: HandsOn, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> str:
    coder = agents["coder"]
    return await coder.run(params.prompt, session=await coder.spawn())


@flow(agents=Goals, envs=Repo, params=Prompt)
async def goals(
    task: str, *, agents: Goals, envs: Repo, params: Prompt, ctx: FlowContext
) -> list[Any]:
    coder = agents["coder"]
    session = await coder.spawn()
    said: list[Any] = [await coder.run("/goal ship", session=session, env=envs["repo"])]
    said.append(await coder.run("ok", session=session, output_schema=Fix))
    fork = await coder.fork(session)
    said.append(await coder.run("branch", session=fork))
    said.append(
        cast("SessionView", session).id is not None
        and cast("SessionView", fork).id != cast("SessionView", session).id
    )
    return said


@flow(agents=Model, envs=Repo, params=Prompt)
async def model_in_env(
    task: str, *, agents: Model, envs: Repo, params: Prompt, ctx: FlowContext
) -> str:
    model = agents["model"]
    return await model.run("x", session=await model.spawn(), env=envs["repo"])


@pytest.mark.parametrize("prompt", ["/goal ship", "/loop again", "  /goal x"])
async def test_a_harness_command_needs_its_mixin_on_the_role(prompt: str) -> None:
    with pytest.raises(CapabilityNotGranted, match="needs"):
        await run_fake(plain, params={"prompt": prompt})


@pytest.mark.parametrize("prompt", ["/goals", "/help", "plain"])
async def test_what_only_looks_like_a_command_goes_as_it_is(prompt: str) -> None:
    assert (
        await run_fake(plain, agents={"coder": "fine"}, params={"prompt": prompt})
        == "fine"
    )


async def test_a_role_granted_what_it_declared_runs_forks_and_answers_its_schema() -> (
    None
):
    coder = FakeAgentDriver(reply=["shipped", {"done": True}, "branched"])

    said = await run_fake(goals, agents={"coder": coder})

    assert said == ["shipped", Fix(done=True), "branched", True]
    assert coder.prompts == ["/goal ship", "ok", "/goal ship", "ok", "branch"]
    first = coder.sessions[0].placements[0]
    assert (first.workdir, first.env) == (PurePosixPath("/repo"), "repo")
    assert coder.sessions[0].placement.workdir == PurePosixPath("/here"), (
        "the run's own"
    )


READING = Permission(preset="read-only", network=False)


@flow(agents=Plain, envs=NoEnvs, params=Prompt)
async def shared(
    task: str, *, agents: Plain, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> None:
    coder = agents["coder"]
    looker = coder.derive(permission=READING)
    narrow = await looker.spawn()
    await coder.run("x", session=narrow, effort="high")
    await looker.run("y", session=narrow)
    wide = await coder.spawn()
    await looker.run("z", session=wide, effort="low")


async def test_a_session_runs_under_the_agent_it_was_spawned_by_whichever_runs_it() -> (
    None
):
    coder = FakeAgentDriver()

    await run_fake(shared, agents={"coder": coder})

    assert [[r.effort for r in s.requests] for s in coder.sessions] == [
        ["high", None],
        ["low"],
    ]

    assert [session.permission for session in coder.sessions] == [
        READING,
        Permission(),
    ]


async def test_a_model_called_directly_works_in_no_environment() -> None:
    with pytest.raises(UnsupportedOperation, match="litellm"):
        await run_fake(model_in_env)


class Brancher(Agent, ForkInPlaceAgentMixin): ...


class InPlace(AgentCollection):
    coder: Brancher


class Mover(Agent, ForkAgentMixin): ...


class Moving(AgentCollection):
    coder: Mover


@flow(agents=InPlace, envs=Repo, params=Prompt)
async def branch_elsewhere(
    task: str, *, agents: InPlace, envs: Repo, params: Prompt, ctx: FlowContext
) -> str:
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run("x", session=session, env=envs["repo"])
    fork = await coder.fork(session)
    return await coder.run("y", session=fork)


@flow(agents=InPlace, envs=Repo, params=Prompt)
async def move_in_place(
    task: str, *, agents: InPlace, envs: Repo, params: Prompt, ctx: FlowContext
) -> str:
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run("x", session=session, env=envs["repo"])
    return await coder.run("y", session=session)


@flow(agents=Moving, envs=Repo, params=Prompt)
async def move_anywhere(
    task: str, *, agents: Moving, envs: Repo, params: Prompt, ctx: FlowContext
) -> str:
    coder = agents["coder"]
    session = await coder.spawn()
    await coder.run("x", session=session, env=envs["repo"])
    fork = await coder.fork(session)
    await coder.run("y", session=fork)
    return await coder.run("z", session=session)


@pytest.mark.parametrize("carried", [branch_elsewhere, move_in_place])
async def test_carrying_a_session_into_another_workdir_needs_fork_agent_mixin(
    carried: Any,
) -> None:
    with pytest.raises(CapabilityNotGranted, match="ForkAgentMixin"):
        await run_fake(carried, agents={"coder": FakeAgentDriver()})


async def test_a_role_granted_fork_agent_mixin_carries_a_session_anywhere() -> None:
    assert await run_fake(move_anywhere, agents={"coder": "ok"}) == "ok"


class Hooked(AgentCollection):
    coder: ClaudeCodeAgent


@flow(agents=Hooked, envs=NoEnvs, params=Prompt)
async def hooked(
    task: str, *, agents: Hooked, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> list[str]:
    coder = agents["coder"]
    heard: list[str] = []

    def hearing(kind: HookKind) -> Any:
        async def hook(params: Any) -> Any:
            heard.append(kind)
            return default_result(kind)

        return hook

    hangs: dict[HookKind, Any] = {
        HookKind.SESSION_START: coder.on_session_start,
        HookKind.USER_PROMPT_SUBMIT: coder.on_user_prompt_submit,
        HookKind.STOP: coder.on_stop,
        HookKind.SESSION_END: coder.on_session_end,
        HookKind.PERMISSION_REQUEST: coder.on_permission_request,
    }
    for kind, hang in hangs.items():
        hang(hearing(kind))
    session = await coder.spawn()
    await coder.run("one", session=session)
    for hang in hangs.values():
        hang(None)
    await coder.run("two", session=session)
    return heard


async def test_a_hook_is_heard_while_it_is_hung_and_not_once_taken_down() -> None:
    assert await run_fake(hooked) == [
        HookKind.SESSION_START,
        HookKind.USER_PROMPT_SUBMIT,
        HookKind.STOP,
    ]


class Gated(AgentCollection):
    coder: ClaudeCodeAgent


class Heard(AgentCollection):
    coder: Agent


async def _refusing(params: Any) -> PreToolUseHookResult:
    return PreToolUseHookResult(block=True, reason="no")


async def _reaching(prompt: str, *, session: Any, **_: Any) -> str:
    return str(await session.tool("rm"))


@flow(agents=Gated, envs=NoEnvs, params=Prompt)
async def gated(
    task: str, *, agents: Gated, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> str:
    coder = agents["coder"]
    coder.on_pre_tool_use(_refusing)
    return await coder.run("x", session=await coder.spawn())


@flow(agents=Heard, envs=NoEnvs, params=Prompt)
async def heard_only(
    task: str, *, agents: Heard, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> str:
    coder = agents["coder"]
    coder.on_pre_tool_use(_refusing)
    return await coder.run("x", session=await coder.spawn())


async def test_a_pre_tool_use_hook_refuses_a_tool_where_the_harness_gates() -> None:
    assert await run_fake(
        gated, agents={"coder": FakeAgentDriver(reply=_reaching)}
    ) == ("False")
    # A plain role on a gating harness is refused all the same; on another, only heard.
    assert await run_fake(
        heard_only, agents={"coder": FakeAgentDriver(reply=_reaching)}
    ) == ("False")
    assert await run_fake(
        heard_only,
        agents={"coder": FakeAgentDriver(HarnessKind.CODEX, reply=_reaching)},
    ) == ("True")


class Note(pydantic.BaseModel):
    text: str


#: What the tools of `scribed` were called with, and as which flow call.
NOTED: list[tuple[str, object]] = []


async def remember(note: Note) -> str:
    NOTED.append((note.text, CALLING.get()))
    return f"noted {note.text}"


def counted() -> dict[str, int]:
    return {"notes": len(NOTED)}


def broken() -> None:
    raise ValueError("no ink")


class Scribe(Agent):
    tools = (
        ReflectiveTool("remember", "Writes a note down.", remember, Note),
        ReflectiveTool("count", "Says how many notes there are.", counted),
        ReflectiveTool("broken", "Fails.", broken),
    )


class Scribes(AgentCollection):
    scribe: Scribe


@flow(agents=Scribes, envs=NoEnvs, params=Prompt)
async def scribed(
    task: str, *, agents: Scribes, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> tuple[str, object]:
    scribe = agents["scribe"].derive(permission=Permission())
    return await scribe.run(task, session=await scribe.spawn()), ctx


async def test_a_sessions_tools_run_as_its_flow_and_answer_the_agent() -> None:
    async def reply(prompt: str, *, session: Any, **_: Any) -> str:
        with pytest.raises(SessionError, match="no tool called 'gone'"):
            await session.use("gone")
        return " | ".join(
            [
                await session.use("remember", {"text": prompt}),
                await session.use("count"),
                await session.use("broken"),
                await session.use("remember", {}),
            ]
        )

    NOTED.clear()
    coder = FakeAgentDriver(reply=reply)

    said, ctx = await run_fake(scribed, "hi", agents={"scribe": coder})

    assert said.startswith('noted hi | {"notes": 1} | ValueError: no ink | Valid')
    assert [("hi", ctx)] == NOTED
    with pytest.raises(SessionError, match="is closed"):
        await coder.sessions[0].use("count")


@flow(agents=Scribes, envs=NoEnvs, params=Prompt)
async def fully(
    task: str, *, agents: Scribes, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> str:
    scribe = agents["scribe"]
    return await scribe.run(task, session=await scribe.spawn())


@flow(agents=Goals, envs=NoEnvs, params=Prompt)
async def handing(
    task: str, *, agents: Goals, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> str:
    await fully(task, agents={"scribe": agents["coder"]}, envs={}, params=params)
    return await fully(task, agents={"scribe": agents["coder"]}, envs={}, params=params)


async def test_a_flow_handed_an_agent_offers_its_own_roles_tools_every_call() -> None:
    async def reply(prompt: str, *, session: Any, **_: Any) -> str:
        return await session.use("broken")

    coder = FakeAgentDriver(reply=reply)

    assert await run_fake(handing, agents={"coder": coder}) == "ValueError: no ink"


class Wide(Agent):
    _permission = Permission(preset="danger-full-access")


class Wides(AgentCollection):
    coder: Wide


@flow(agents=Wides, envs=NoEnvs, params=Prompt)
async def widely(
    task: str, *, agents: Wides, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> str:
    return await fully(task, agents={"scribe": agents["coder"]}, envs={}, params=params)


async def test_a_flow_called_runs_under_its_roles_permission_not_the_callers() -> None:
    coder = FakeAgentDriver()

    await run_fake(widely, agents={"coder": coder})

    assert [session.permission for session in coder.sessions] == [Permission()]


class Ticket(pydantic.BaseModel):
    title: str = pydantic.Field(description="What the ticket says.")


#: What the command lines of `triaged` filed, and as which flow call.
TICKETS: list[tuple[str, object]] = []


async def file(ticket: Ticket) -> str:
    TICKETS.append((ticket.title, CALLING.get()))
    return f"filed {ticket.title}"


class Triager(Agent):
    tools = (
        ReflectiveTool(
            "tix",
            "Files tickets.",
            mode="cli",
            commands=(ReflectiveCommand("file", "Files one.", file, Ticket),),
        ),
        ReflectiveTool("file-one", "Files one ticket.", file, Ticket, mode="cli"),
    )


class Triagers(AgentCollection):
    triager: Triager


@flow(agents=Triagers, envs=NoEnvs, params=Prompt)
async def triaged(
    task: str, *, agents: Triagers, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> tuple[str, object]:
    triager = agents["triager"]
    return await triager.run(task, session=await triager.spawn()), ctx


async def test_a_sessions_command_lines_run_as_its_flow_and_answer_as_programs() -> (
    None
):
    ran: list[tuple[int, str, str]] = []

    async def reply(prompt: str, *, session: Any, **_: Any) -> str:
        ran.append(await session.run_cli(["tix", "--help"]))
        ran.append(await session.run_cli(["tix", "file", "--title", prompt]))
        ran.append(await session.run_cli(["tix", "file"]))
        ran.append(await session.run_cli(["file-one", "--title", "alone"]))
        with pytest.raises(SessionError, match="no command line called 'nope'"):
            await session.run_cli(["nope"])
        return "ok"

    TICKETS.clear()
    coder = FakeAgentDriver(reply=reply)

    said, ctx = await run_fake(triaged, "hi", agents={"triager": coder})

    helped, filed, refused, alone = ran
    assert said == "ok"
    assert helped[0] == 0
    assert "Files one." in helped[1]
    assert filed == (0, "filed hi\n", "")
    assert refused[0] == 2
    assert "--title" in refused[2]
    assert alone == (0, "filed alone\n", "")
    assert [("hi", ctx), ("alone", ctx)] == TICKETS


class HandsOn(AgentCollection):
    coder: Agent


@flow(agents=HandsOn, envs=NoEnvs, params=Prompt)
async def handing_on(
    task: str, *, agents: HandsOn, envs: NoEnvs, params: Prompt, ctx: FlowContext
) -> tuple[str, object]:
    return await triaged(
        task, agents={"triager": agents["coder"]}, envs={}, params=params
    )


async def test_a_model_called_directly_runs_no_command_lines() -> None:
    model = FakeAgentDriver(HarnessKind.LITELLM)

    with pytest.raises(CapabilityMissing, match="no shell"):
        await run_fake(triaged, agents={"triager": model})
    with pytest.raises(UnsupportedOperation, match="no shell"):
        await run_fake(handing_on, agents={"coder": model})


# ----------------------------------------------------------------------------- outworlders


class Away(pydantic.BaseModel):
    note: str = "none"


class Required(pydantic.BaseModel):
    note: str


async def test_the_runs_outworlder_answers_as_the_role_it_was_filled_for() -> None:
    person = FakeOutworlder(["yes", {"note": "n"}])
    view = OutworlderView(
        Source(person, made=False, node=None), None, "reviewer", "lead"
    )

    session = await view.spawn()

    assert (view.role, view.harness, view.model, view.away) == (
        "reviewer",
        HarnessKind.ACP,
        "",
        False,
    )
    assert (session.id, session.usage) == (None, Usage())
    assert await view.run("ok?", session=session) == "yes"
    assert await view.run("why?", session=session, output_schema=Away) == Away(note="n")
    assert view.derive() is view
    assert view.derive(permission=Permission(preset="read-only")) is view
    with pytest.raises(CapabilityNotGranted, match="wider"):
        view.derive(permission=Permission(granular=(allow("~"),)))
    with pytest.raises(TypeError, match="not a Permission"):
        view.derive(permission="all")  # pyright: ignore[reportArgumentType]
    with pytest.raises(CapabilityNotGranted, match="no skills"):
        view.derive(skills=("x",))
    assert not hasattr(view, "fork")
    with pytest.raises(CapabilityNotGranted, match=r"Outworlder\.new"):
        view.on_outworlder_run(None)


async def test_an_away_outworlder_answers_for_itself() -> None:
    view = OutworlderView(
        Source(FakeOutworlder(away=True), made=False, node=None), None, "r"
    )
    nobody = OutworlderView(Source(None, made=False, node=None), None, "r")
    session = await view.spawn()

    assert view.away
    assert nobody.away
    assert await view.run("x", session=session) == ""
    assert await view.run("x", session=session, output_schema=Away) == Away()
    with pytest.raises(OutworlderAway):
        await view.run("x", session=session, output_schema=Required)


async def test_a_session_of_another_outworlder_is_refused() -> None:
    one = OutworlderView(Source(FakeOutworlder(), made=False, node=None), None, "a")
    other = OutworlderView(Source(FakeOutworlder(), made=False, node=None), None, "b")

    with pytest.raises(SessionError, match="not one of this outworlder's"):
        await one.run("x", session=await other.spawn())


async def test_an_outworlder_a_flow_made_is_answered_by_its_hook() -> None:
    made = OutworlderView.new()
    session = await made.spawn()

    assert made.away
    assert await made.run("x", session=session) == ""

    async def answer(params: Any) -> OutworlderRunHookResult:
        return OutworlderRunHookResult(output=f"re: {params.prompt}")

    made.on_outworlder_run(answer)

    assert not made.away
    assert await made.run("x", session=session) == "re: x"
    with pytest.raises(OutputSchemaError):
        await made.run("x", session=session, output_schema=Required)


@dataclass(frozen=True)
class Markdown:
    """A context block, as :mod:`hmz.flows` writes one."""

    text: str

    def as_json(self) -> dict[str, Any]:
        return {"kind": "markdown", "text": self.text}


@dataclass(frozen=True)
class Look:
    """A face, as :mod:`hmz.flows` writes one."""

    html: str
    title: str = ""

    @property
    def hash(self) -> str:
        return f"#{self.html}"


async def test_an_outworlder_is_asked_the_whole_schema_with_its_context() -> None:
    person = FakeOutworlder({"note": "n"})
    view = OutworlderView(Source(person, made=False, node=None), None, "r", "lead")
    face = Look("<p>")

    first = await view.spawn(face)
    second = await view.spawn()
    said = await view.run(
        "why?",
        session=first,
        output_schema=Away,
        context=[Markdown("the diff"), {"kind": "json", "value": 1}],
    )
    await view.run("and?", session=second)

    assert said == Away(note="n")
    assert person.faces == [face]
    one, two = person.asks
    assert (one.prompt, one.schema, one.model) == (
        "why?",
        Away.model_json_schema(),
        Away,
    )
    assert one.context == (
        {"kind": "markdown", "text": "the diff"},
        {"kind": "json", "value": 1},
    )
    assert (one.face, one.session, one.errors) == ("#<p>", "lead/1", ())
    assert (two.schema, two.model, two.context, two.face, two.session) == (
        None,
        None,
        (),
        "",
        "lead/2",
    )


async def test_what_is_not_a_block_or_a_face_is_refused() -> None:
    view = OutworlderView(Source(FakeOutworlder(), made=False, node=None), None, "r")
    session = await view.spawn()

    with pytest.raises(TypeError, match="not a context block"):
        await view.run("x", session=session, context=[42])
    with pytest.raises(TypeError, match="is text"):
        await view.show("hello", session=session)
    with pytest.raises(TypeError, match="not a Face"):
        await view.spawn("<p>")


async def test_a_context_past_its_limit_is_refused_whoever_is_there() -> None:
    big = [Markdown("x" * (16 << 20))]
    there = OutworlderView(
        Source(FakeOutworlder("yes"), made=False, node=None), None, "r"
    )
    away = OutworlderView(
        Source(FakeOutworlder(away=True), made=False, node=None), None, "r"
    )
    nobody = OutworlderView(Source(None, made=False, node=None), None, "r")
    made = OutworlderView.new()
    hooked = OutworlderView.new()

    async def answer(params: Any) -> OutworlderRunHookResult:
        del params
        return OutworlderRunHookResult(output="yes")

    hooked.on_outworlder_run(answer)

    for view in (there, away, nobody, made, hooked):
        session = await view.spawn()
        with pytest.raises(ValueError, match="past 16 MiB"):
            await view.run("x", session=session, context=big)
        with pytest.raises(ValueError, match="past 16 MiB"):
            await view.show(big, session=session)


async def test_an_outworlder_is_shown_context_only_where_somebody_looks() -> None:
    person = FakeOutworlder()
    view = OutworlderView(Source(person, made=False, node=None), None, "r", "lead")
    session = await view.spawn()
    other = await OutworlderView(
        Source(FakeOutworlder(), made=False, node=None), None, "r"
    ).spawn()

    await view.show([Markdown("50%")], session=session)
    await view.show([], session=session)
    person.away = True
    await view.show([Markdown("gone")], session=session)

    assert person.shown == [("lead/1", ({"kind": "markdown", "text": "50%"},))]
    with pytest.raises(SessionError, match="not one of this outworlder's"):
        await view.show([Markdown("x")], session=other)
    made = OutworlderView.new()
    await made.show([Markdown("nobody")], session=await made.spawn())


async def test_a_hook_answering_an_outworlder_is_told_its_context_and_face() -> None:
    made = OutworlderView.new()
    face = Look("<form>")
    session = await made.spawn(face)
    told: list[Any] = []

    async def answer(params: Any) -> OutworlderRunHookResult:
        told.append(params)
        return OutworlderRunHookResult(output={"note": "seen"})  # pyright: ignore[reportArgumentType]

    made.on_outworlder_run(answer)
    blocks = [Markdown("the diff")]

    said = await made.run("x", session=session, output_schema=Away, context=blocks)

    assert said == Away(note="seen")
    (params,) = told
    assert params.output_schema is Away
    # Told as the flow wrote them, where the params have room for them.
    assert getattr(params, "context", tuple(blocks)) == tuple(blocks)
    assert getattr(params, "face", face) is face


def test_no_flow_call_is_running_outside_one() -> None:
    assert CALLING.get() is None


# ------------------------------------------------------------------------------ helpers


@pytest.mark.parametrize(
    ("args", "limits"),
    [
        (
            (float("inf"), float("inf"), float("inf")),
            Limits(None, None, None),
        ),
        ((1.5, 10.0, 99.0), Limits(1.5, 10, 99.0)),
        ((-1.0, -3.0, 5.0), Limits(0.0, 0, 5.0)),
    ],
    ids=["unlimited", "limits", "overspent"],
)
def test_a_turn_is_told_its_limits_with_infinity_as_none(
    args: tuple[float, float, float], limits: Limits
) -> None:
    graces = dict.fromkeys(
        ("cost_graceful", "output_tokens_graceful", "deadline_graceful"), True
    )
    assert limits_of(*args, **graces) == limits
    told = limits_of(*args, **graces | {"cost_graceful": False})
    assert (
        told.cost_graceful,
        told.output_tokens_graceful,
        told.deadline_graceful,
    ) == (
        False,
        True,
        True,
    )


# ------------------------------------------------------------------ where a harness runs


@dataclass(frozen=True)
class Anchor:
    target: str


@dataclass(frozen=True)
class Anchored:
    """Stands in for coganchor's anchored machine settings: what reaches a machine."""

    anchor: Anchor


class Remote(FakeEnvDriver):
    """A fake environment on a machine of its own, reached through an anchor at `target`."""

    def __init__(self, target: str, workdir: str = "/box") -> None:
        super().__init__(workdir=workdir, driver=EnvDriverKind.DOCKER, provider="d")
        self.target = target

    def placement(self) -> Placement:
        machine: Any = Anchored(Anchor(self.target))
        return Placement(self.driver, self.provider, self.workdir, machine)


def _on(driver: FakeEnvDriver) -> EnvView:
    return EnvView(driver, Grant.of(ENV_CAPABILITIES), _node(), "box", "box=fake")


def test_a_machine_is_equal_to_another_exactly_when_they_are_one_machine() -> None:
    here, there = _env()[0].machine, _on(FakeEnvDriver(workdir="/else")).machine
    one = _on(Remote("docker://a")).machine
    same = _on(Remote("docker://a", workdir="/box/sub")).machine
    other = _on(Remote("docker://b")).machine

    assert type(here) is MachineView
    assert here == there
    assert hash(here) == hash(there)
    assert one == same
    assert hash(one) == hash(same)
    assert one != other
    assert one != here
    assert here != "here"
    assert len({here, there, one, same, other}) == 3
    assert (repr(here), repr(one)) == ("<machine here>", "<machine docker://a>")
    machine: Machine = one
    assert machine == same


class Boxes(EnvCollection):
    repo: Env
    box: Env


class Forking(AgentCollection):
    coder: Mover


class Case(FlowParams):
    case: str = ""


@flow(agents=Forking, envs=Boxes, params=Case)
async def harnessed(
    task: str, *, agents: Forking, envs: Boxes, params: Case, ctx: FlowContext
) -> None:
    coder = agents["coder"]
    session = await coder.spawn()
    repo, box = envs["repo"], envs["box"]
    match params.case:
        case "auto":
            await coder.run("x", session=session, env=repo)
        case "native":
            await coder.run("x", session=session, env=box, harness_env=box)
        case "here":
            await coder.run("x", session=session, env=box, harness_env=repo)
        case "there":
            await coder.run("x", session=session, env=repo, harness_env=box)
        case "kept":
            await coder.run("x", session=session, env=box, harness_env=repo)
            await coder.run("y", session=session, env=box, harness_env=repo)
            await coder.run("z", session=session, env=box)
        case "switched":
            await coder.run("x", session=session, env=box, harness_env=box)
            await coder.run("y", session=session, env=box, harness_env=repo)
        case "forked":
            await coder.run("x", session=session, env=box, harness_env=box)
            fork = await coder.fork(session)
            await coder.run("y", session=fork, env=box, harness_env=repo)
        case "foreign":
            await coder.run("x", session=session, harness_env=cast("Any", "box"))
        case "machine":
            await coder.run("x", session=session, harness_env=cast("Any", box.machine))
        case _:
            pass


async def _placements(case: str) -> list[Placement]:
    coder = FakeAgentDriver()
    box = Remote("docker://a")
    await run_fake(
        harnessed,
        agents={"coder": coder},
        envs={"repo": FakeEnvDriver(workdir="/repo"), "box": box},
        params={"case": case},
    )
    return [placement for session in coder.sessions for placement in session.placements]


@pytest.mark.parametrize(
    ("case", "harness"),
    [
        ("auto", Harnessing()),
        (
            "native",
            Harnessing(
                "env",
                Placement(
                    EnvDriverKind.DOCKER,
                    "d",
                    PurePosixPath("/box"),
                    cast("Any", Anchored(Anchor("docker://a"))),
                ),
            ),
        ),
        (
            "here",
            Harnessing(
                "env",
                Placement(EnvDriverKind.LOCAL, "", PurePosixPath("/repo")),
            ),
        ),
        (
            "there",
            Harnessing(
                "env",
                Placement(
                    EnvDriverKind.DOCKER,
                    "d",
                    PurePosixPath("/box"),
                    cast("Any", Anchored(Anchor("docker://a"))),
                ),
            ),
        ),
    ],
)
async def test_a_turn_carries_where_the_flow_asks_its_harness_to_run(
    case: str, harness: Harnessing
) -> None:
    (placement,) = await _placements(case)

    assert placement.harness == harness


async def test_later_turns_asking_where_the_first_did_or_nothing_go_on() -> None:
    placements = await _placements("kept")

    # The second turn asks where the first did, which is no move at all.
    assert [placement.harness.kind for placement in placements] == ["env", "auto"]


@pytest.mark.parametrize(
    ("case", "match"),
    [
        ("switched", "settled by its first turn"),
        ("forked", "settled by its first turn"),
    ],
)
async def test_a_harness_where_the_turn_cannot_have_it_is_refused(
    case: str, match: str
) -> None:
    with pytest.raises(UnsupportedOperation, match=match):
        await _placements(case)


@pytest.mark.parametrize("case", ["foreign", "machine"])
async def test_a_harness_env_no_run_handed_out_is_a_type_error(case: str) -> None:
    with pytest.raises(TypeError, match="not an environment"):
        await _placements(case)


@flow(agents=Model, envs=Repo, params=Prompt)
async def model_harnessed(
    task: str, *, agents: Model, envs: Repo, params: Prompt, ctx: FlowContext
) -> str:
    model = agents["model"]
    return await model.run(
        "x", session=await model.spawn(), harness_env=envs["repo"]
    )


async def test_a_model_called_directly_runs_no_harness_anywhere() -> None:
    with pytest.raises(UnsupportedOperation, match="harness_env=None"):
        await run_fake(model_harnessed)


async def test_whoever_is_outside_the_run_runs_no_harness_anywhere() -> None:
    view = OutworlderView(Source(FakeOutworlder(), made=False, node=None), None, "r")
    session = await view.spawn()

    with pytest.raises(UnsupportedOperation, match="no harness"):
        await view.run("x", session=session, harness_env=_env()[0])


# ------------------------------------------------------------------- strict cost caps


@dataclass
class Strict:
    """A run held to strict cost caps, as far as a turn under one of its limits reads it."""

    lock: threading.Lock
    capped: dict[int, object]
    strict: Strictness = Strictness.EXACT

    def uncountable(self, said: str) -> CostUnknown:
        return CostUnknown(said)


@dataclass
class Counted:
    """A flow call, as far as a turn under it is held to its limits."""

    run: Strict
    own: Budget | None
    counting: Counting
    parent: Counted | None = None


@pytest.mark.parametrize(
    ("strict", "counting", "fired"),
    [
        (Strictness.EXACT, Counting.UNKNOWN, True),
        (Strictness.EXACT, Counting.ACCOUNTED, True),
        (Strictness.ACCOUNTED, Counting.UNKNOWN, True),
        (Strictness.ACCOUNTED, Counting.ACCOUNTED, False),
    ],
)
def test_a_turn_under_a_limit_that_counts_no_more_is_held_back_before_it_is_sent(
    strict: Strictness, counting: Counting, fired: bool
) -> None:
    # What another turn spent under the epic's cost landed after this turn was checked: a
    # limit counts no more what its strictness does not take.
    run = Strict(threading.Lock(), {}, strict)
    epic = Counted(run, Budget(cost=1), counting)
    handle = object()
    held = Uncounted(
        cast("Any", Counted(run, None, counting, epic)),
        cast("Any", handle),
        None,
        "worker",
    )

    assert held.fired is fired
    if not fired:
        assert run.capped == {id(handle): held}
        held.check()
        return
    assert run.capped == {}
    with pytest.raises(CostUnknown, match="worker: stopped"):
        held.check()
