"""The agent drivers, over a coganchor agent stood in for: no CLI is started."""

from __future__ import annotations

import asyncio
import concurrent.futures
import dataclasses
import io
import re
import signal
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pydantic
import pytest

from hmz.coganchor import AnchorConfig, backends, controller, crossing, prices
from hmz.coganchor import agents as coganchor_agents
from hmz.coganchor.agents import Question, Usage
from hmz.coganchor.agents import base as coganchor_base
from hmz.coganchor.machines import AnchoredConfig
from hmz.flows import (
    AskUserHookAgentMixin,
    CostExceeded,
    DurationExceeded,
    EnvDriverKind,
    HarnessDropped,
    HarnessKind,
    HarnessNotInstalled,
    HarnessSandboxed,
    HarnessUnrecoverable,
    HookKind,
    OutputSchemaError,
    OutputTokensExceeded,
    OutworlderAway,
    Permission,
    ReflectiveCommand,
    ReflectiveTool,
    SessionError,
    SessionStartHookResult,
    StopHookResult,
    UnsupportedOperation,
    UserPromptSubmitHookResult,
    allow,
    deny,
)
from hmz.model.budget import Billing, Counting
from hmz.runtime.flowing import harnessing
from hmz.runtime.flowing.harnesses import (
    FlowHarness,
    HarnessSession,
    open_agent,
    open_outworlder,
    settled,
)
from hmz.runtime.flowing.specs import AgentSpec
from hmz.runtime.flowing.spi import (
    HARNESS_CAPABILITIES,
    Ask,
    Harnessing,
    HookTable,
    Kept,
    Limits,
    Placement,
    SessionHandle,
    Skill,
    TurnRequest,
)
from tests.support.daemon.doubles_u11 import returning

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterator, Mapping

# ------------------------------------------------------------------------- coganchor, stood in


@dataclass(frozen=True)
class Config:
    """What a coganchor agent is configured with, as far as the driver sets it."""

    model: str = ""
    effort: str = ""
    provider: str = ""
    web_search: bool | None = None
    machine: Any = None
    fence: Any = None
    nous: str = ""
    memory: bool = True
    memory_dir: Any = None
    fence_backend: str = ""


@dataclass
class Said:
    """One event a CLI says as a turn goes."""

    kind: str
    text: str = ""


class Conversation:
    """coganchor's conversation with a CLI, answering from a function of the prompt.

    Each turn is one attempt, opened where it bills, and charged each of `charging` in turn,
    each what the attempt comes to in all by then; `during` is called while a turn runs.
    """

    forks_elsewhere = True
    charging: list[dict[str, coganchor_agents.Usage]] = []  # noqa: RUF012 -- emptied per test
    during: list[Callable[[], None]] = []  # noqa: RUF012 -- emptied per test

    def __init__(self, agent: CLI, cwd: str | None) -> None:
        self.agent = agent
        self.cwd = cwd
        self.named: str | None = None
        self.prompts: list[str] = []
        self.pursued: list[str] = []
        self.efforts: list[str | None] = []
        self.closed = 0
        self.cuts: list[str] = []
        self.bill: (
            Callable[[Any], Callable[[Mapping[str, Usage], Counting, Billing], None]]
            | None
        ) = None
        #: Where each attempt's charges went, as its bill answered, in order.
        self.charges: list[
            Callable[[Mapping[str, Usage], Counting, Billing], None]
        ] = []

    def stream(
        self,
        body: str,
        *,
        schema: Any = None,
        native: bool = False,
        onward: bool = False,
        effort: str | None = None,
    ) -> Iterator[Said]:
        del schema, native, onward
        self.efforts.append(effort)
        self.prompts.append(body)
        self.named = "conversation-1"
        said = self.agent.reply(body)
        if self.bill is not None:
            self.charges.append(self.bill(self.agent))
        yield Said("text", "thinking")
        for charged in self.charging:
            self.charges[-1](charged, Counting.EXACT, Billing.METERED)
        for call in self.during:
            call()
        yield Said("result", f"  {said}  ")

    def pursue(self, body: str, *, effort: str | None = None) -> str:
        self.efforts.append(effort)
        self.pursued.append(body)
        self.named = "conversation-1"
        return "pursued"

    def bills(
        self,
        to: Callable[[Any], Callable[[Mapping[str, Usage], Counting, Billing], None]]
        | None,
    ) -> None:
        self.bill = to

    def cut(self, *, why: str, unless: threading.Event | None = None) -> None:
        if unless is None or not unless.is_set():
            self.cuts.append(why)

    def interject(self, prompt: str) -> None:
        raise RuntimeError("no turn")

    def close(self) -> None:
        self.closed += 1

    def offers(self, tools: Any) -> None:
        self.offered = tuple(tools)

    def shelves(self, clis: Any) -> None:
        self.shelved = tuple(clis)

    def fork(self, *, into: CLI, cwd: str | None) -> Conversation:
        forked = Conversation(into, cwd)
        forked.named = "conversation-2"
        return forked

    def keep(self, into: Path) -> None:
        if self.named is None:
            raise RuntimeError("session has not run a turn yet")
        if self.named == "gone":
            raise RuntimeError(f"claude: no conversation gone under {into}")
        self.agent.kept.append((self.named, into))


class Recalled(Conversation):
    """A conversation a session kept, recalled: its fork is cut, and named, by its first turn."""

    def fork(self, *, into: CLI | None = None, cwd: str | None = None) -> Conversation:
        return Conversation(into or self.agent, self.cwd if cwd is None else cwd)


class Hooks:
    """The moments a CLI fires itself; this one fires none."""

    moments: tuple[Any, ...] = ()

    def on(self, moment: Any, fn: Any) -> Any:
        raise AssertionError("nothing is hung on a CLI that fires nothing")


def _echo(prompt: str) -> str:
    return f"re: {prompt}"


class CLI:
    """coganchor's agent for one CLI."""

    pipes_tools = False
    forgets_afar = True
    built: list[CLI] = []  # noqa: RUF012 -- emptied per test
    reply: Callable[[str], str] = staticmethod(_echo)
    #: Whether every token it spends is reported at the model that served it.
    attributes = True

    @property
    def counting(self) -> Counting:
        """How well what it spends can be known: as coganchor's agents answer it."""
        return Counting.EXACT if self.attributes else Counting.UNKNOWN

    def __init__(self, config: Config, *, name: str | None = None) -> None:
        if config.model == "refused":
            raise ValueError("no such model")
        if (
            not config.memory
            and not self.forgets_afar
            and coganchor_base.afar(config.machine)
        ):
            raise ValueError(
                "its memory is kept out only here"
            )  # as `AgentBase._serves`
        self.config = config
        self.backend = "claude"
        self.id = name or "coder"
        self.hooks = Hooks()
        self.ask: Any = None
        self.loaded: list[Any] = []
        self.watched: list[Any] = []
        self.conversations: list[Conversation] = []
        self.recalled: list[tuple[str, Path, str | None]] = []
        self.kept: list[tuple[str, Path]] = []
        self.stopped = 0
        CLI.built.append(self)

    def loads(self, skills: Any) -> None:
        self.loaded.extend(skills)

    def watch(self, listener: Any) -> None:
        self.watched.append(listener)

    def new(self, cwd: str | None) -> Conversation:
        conversation = Conversation(self, cwd)
        self.conversations.append(conversation)
        return conversation

    def recall(self, session_id: str, kept: Path, cwd: str | None) -> Recalled:
        self.recalled.append((session_id, kept, cwd))
        if session_id == "gone":
            raise RuntimeError(f"claude: no conversation {session_id} under {kept}")
        held = Recalled(self, cwd)
        held.named = session_id
        return held

    def reconfigure(self, config: Config) -> None:
        self.config = config

    def stop(self) -> None:
        self.stopped += 1


@dataclass
class Profile:
    name: str = "claude"
    searches: bool = True
    forks: bool = True
    launchers: tuple[Any, ...] = ()


def _cli(session: HarnessSession) -> CLI:
    """The coganchor agent a session runs, which here is always a :class:`CLI`."""
    agent: Any = session.agent
    assert isinstance(agent, CLI)
    return agent


def _talk(session: HarnessSession) -> Conversation:
    """The conversation a session has, which here is always a :class:`Conversation`."""
    conversation: Any = session.coganchor
    assert isinstance(conversation, Conversation)
    return conversation


def _config(config: Config) -> Any:
    """A config, as the driver's signature takes one."""
    return config


@pytest.fixture
def coganchor(monkeypatch: pytest.MonkeyPatch) -> type[CLI]:
    """Every CLI is :class:`CLI`, installed, and fenced by nothing."""
    CLI.built = []
    CLI.reply = staticmethod(_echo)
    Conversation.charging = []
    Conversation.during = []

    def make(**said: Any) -> Config:
        return Config(**said)

    def driver(cli: str) -> tuple[type[CLI], Callable[..., Config]]:
        if cli == "nobody":
            raise KeyError(cli)
        return CLI, make

    monkeypatch.setattr(coganchor_agents, "driver", driver)

    def named(cli: str) -> Profile:
        return Profile(name=cli)

    def program(command: str) -> str:
        return f"/usr/bin/{command}"

    def installing(cli: str) -> str:
        return f"install {cli}"

    monkeypatch.setattr(coganchor_base, "identifying", returning({}))
    monkeypatch.setattr(backends, "named", named)
    monkeypatch.setattr(backends, "program", program)
    monkeypatch.setattr(backends, "speaking", dict)
    monkeypatch.setattr(backends, "installing", installing)
    monkeypatch.setattr(harnessing, "fenced", returning(None))
    return CLI


def _spec(harness: HarnessKind = HarnessKind.CLAUDE, model: str = "opus") -> AgentSpec:
    return AgentSpec("coder", harness, "", model, "high", str(harness))


def _placed(workdir: Path) -> Placement:
    return Placement(EnvDriverKind.LOCAL, "", PurePosixPath(workdir))


class Sink:
    def __init__(self) -> None:
        self.added: list[tuple[float, int, float]] = []
        #: Whether each was all it came to, exactly, and what of it was API-equivalent.
        self.whole: list[bool] = []
        self.equivalent: list[float] = []

    def add(
        self,
        *,
        cost: float,
        output_tokens: int,
        duration: float,
        counting: Counting = Counting.EXACT,
        api_equivalent: float = 0.0,
    ) -> None:
        self.added.append((cost, output_tokens, duration))
        self.whole.append(counting is Counting.EXACT)
        self.equivalent.append(api_equivalent)


class Rates:
    """One reading of the price list: a dollar a token at `cheap` and three at `dear`.

    Any other model it has no price for. Writes down each quote it is asked for.
    """

    def __init__(self, rates: Mapping[str, float] | None = None) -> None:
        self.rates = dict(rates or {"cheap": 1.0, "dear": 3.0})
        self.asked: list[tuple[str, dict[str, float], float, dict[str, float]]] = []

    def quote(
        self,
        usage: Mapping[str, float],
        model: str,
        *,
        hour: float = 0.0,
        tiered: Mapping[str, float] | None = None,
    ) -> prices.Quote:
        self.asked.append((model, dict(usage), hour, dict(tiered or {})))
        if (rate := self.rates.get(model)) is None:
            return prices.Quote(0.0, complete=False, missing=tuple(usage))
        return prices.Quote(rate * sum(usage.values()), complete=True)


def _reads(monkeypatch: pytest.MonkeyPatch, listing: Rates) -> Rates:
    """Has the price list as it is kept read as `listing`."""
    monkeypatch.setattr(prices, "read", lambda: listing)
    return listing


async def _session(
    driver: FlowHarness, workdir: Path, hooks: HookTable | None = None
) -> HarnessSession:
    return await driver.open(
        _placed(workdir), permission=Permission(), skills=(), hooks=hooks or HookTable()
    )


# ------------------------------------------------------------------------------- the driver


def test_an_agent_is_its_spec_and_serves_exactly_its_harness(
    coganchor: type[CLI],
) -> None:
    driver = open_agent(_spec(HarnessKind.CODEX))

    assert (driver.harness, driver.model, driver.effort, driver.provider) == (
        HarnessKind.CODEX,
        "opus",
        "high",
        "",
    )
    assert driver.capabilities == HARNESS_CAPABILITIES[HarnessKind.CODEX]
    assert driver.spec == _spec(HarnessKind.CODEX)
    assert driver.profile == Profile(name="codex")
    assert driver.tellable
    assert len(coganchor.built) == 1, "built once, to be refused now rather than later"


def test_a_cli_nobody_added_is_not_installed(coganchor: type[CLI]) -> None:
    with pytest.raises(HarnessNotInstalled, match="nobody"):
        open_agent(AgentSpec("coder", HarnessKind.ACP, "", "m", "", "nobody"))


def test_a_model_the_cli_cannot_run_is_unrecoverable(coganchor: type[CLI]) -> None:
    with pytest.raises(HarnessUnrecoverable, match="no such model"):
        open_agent(_spec(model="refused"))


async def test_a_session_opens_in_its_workdir_with_its_skills(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    driver = open_agent(_spec())
    heard: list[Any] = []
    driver.watch(lambda agent, conversation, event: heard.append(event))

    session = await driver.open(
        _placed(tmp_path),
        permission=Permission(preset="read-only"),
        skills=(Skill("review", tmp_path / "review"),),
        hooks=HookTable(),
    )

    agent = _cli(session)
    assert not hasattr(agent.config, "permission")
    assert agent.config.web_search is True
    assert [one.name for one in agent.loaded] == ["review"]
    assert len(agent.watched) == 2, "the run's listener, and the session's own"
    assert isinstance(session.coganchor, Conversation)
    assert session.coganchor.cwd == str(tmp_path)
    assert (session.id, session.driver, session.closed) == (None, driver, False)
    assert session.placement == _placed(tmp_path)


async def test_every_session_of_an_agent_is_called_by_its_name_and_not_its_role(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    driver = open_agent(_spec())

    first = await _session(driver, tmp_path)
    second = await _session(driver, tmp_path)

    assert driver.name != "coder"
    assert _cli(first).id == _cli(second).id == driver.name
    assert open_agent(_spec()).name != driver.name


async def test_an_agent_given_a_name_is_called_by_it(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    driver = open_agent(_spec(), name="Kept1")

    assert driver.name == "Kept1"
    assert _cli(await _session(driver, tmp_path)).id == "Kept1"


async def test_a_session_is_refused_where_it_cannot_open(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = open_agent(_spec())

    with pytest.raises(SessionError, match="not a directory"):
        await _session(driver, tmp_path / "gone")
    monkeypatch.setattr(backends, "program", returning(None))
    with pytest.raises(HarnessNotInstalled, match="install claude"):
        await _session(driver, tmp_path)


async def test_a_session_is_forked_only_from_one_of_its_own_that_took_a_turn(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    driver = open_agent(_spec())
    other = open_agent(_spec())
    session = await _session(driver, tmp_path)
    stranger: Any = object()

    def opened(fork_of: Any) -> Any:
        return driver.open(
            _placed(tmp_path),
            permission=Permission(),
            skills=(),
            hooks=HookTable(),
            fork_of=fork_of,
        )

    with pytest.raises(SessionError, match="taken no turn"):
        await opened(session)
    with pytest.raises(SessionError, match="only by the agent"):
        await opened(stranger)
    with pytest.raises(SessionError, match="only by the agent"):
        await opened(await _session(other, tmp_path))
    await session.turn(TurnRequest("hi"), Sink())
    forked = await opened(session)

    assert forked.id == "conversation-2"


async def test_a_harness_that_cannot_fork_refuses_to(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backends, "named", returning(Profile(forks=False)))
    driver = open_agent(_spec())
    session = await _session(driver, tmp_path)
    await session.turn(TurnRequest("hi"), Sink())

    with pytest.raises(UnsupportedOperation, match="cannot fork"):
        driver.cut_from(session, _placed(tmp_path), doing="fork")
    await session.close()
    with pytest.raises(SessionError, match="closed"):
        driver.cut_from(session, _placed(tmp_path), doing="fork")


@pytest.mark.parametrize(
    ("machine", "goes_on"),
    [("native", True), ("afar", True), ("here", False)],
)
async def test_a_session_of_a_cli_run_there_goes_on_wherever_its_work_is_mirrored_here(
    coganchor: type[CLI],
    monkeypatch: pytest.MonkeyPatch,
    machine: str,
    goes_on: bool,
) -> None:
    """Two environments of one directory there have each a mirror of their own here.

    Where the mirror is says nothing of the machine to a CLI run there; a CLI run here works in
    its mirror, and a conversation it had in one is not in the other.
    """
    del coganchor
    monkeypatch.setattr(backends, "named", returning(Profile(forks=True)))
    kept = {"native": NATIVE, "afar": AFAR, "here": SHADOW}[machine]

    def mirrored(shadow: str) -> AnchoredConfig:
        return AnchoredConfig(anchor=dataclasses.replace(kept.anchor, shadow=shadow))

    driver = _driven()
    session = await driver.open(
        _on(mirrored("/mirrors/one")),
        permission=Permission(),
        skills=(),
        hooks=HookTable(),
    )
    await session.turn(TurnRequest("hi"), Sink())
    other = _on(mirrored("/mirrors/other"))

    if goes_on:
        assert driver.cut_from(session, other, doing="fork") is session
    else:
        with pytest.raises(UnsupportedOperation, match="onto another machine"):
            driver.cut_from(session, other, doing="fork")
    elsewhere = dataclasses.replace(
        kept.anchor, target="ssh://other", shadow="/mirrors/one"
    )
    with pytest.raises(UnsupportedOperation, match="onto another machine"):
        driver.cut_from(session, _on(AnchoredConfig(anchor=elsewhere)), doing="fork")


# -- a conversation kept, and carried on -------------------------------------------------


#: A conversation a session kept, as a flow's state wrote it down.
TOLD = Kept(HarnessKind.CLAUDE, "told", Path("/runs/then/sessions/claude/.kept/1"))

#: Work on another machine with the CLI run here, in this machine's mirror of that work.
SHADOW = AnchoredConfig(
    anchor=AnchorConfig(target="ssh://box", workspace="/w", shadow="/mirrors/w")
)
#: Work on another machine with the CLI run here, in a mirror at that work's own path.
IN_PLACE = AnchoredConfig(anchor=AnchorConfig(target="ssh://box", workspace="/w"))
#: Work on another machine with that machine's own CLI, driven natively.
NATIVE = AnchoredConfig(
    anchor=AnchorConfig(target="ssh://box", workspace="/w", native=True)
)
#: Work on another machine with the CLI under a harness put on a third.
AFAR = AnchoredConfig(
    anchor=AnchorConfig(target="ssh://box", workspace="/w", harness="ssh://gpu")
)


#: The flow asking for the CLI the environment's machine has.
ENV = Harnessing("env")
#: The flow asking for a harness carried on this machine.
HERE = Harnessing("machine")
#: The flow asking for nothing.
AUTO = Harnessing()


def _driven() -> FlowHarness:
    """A driver whose sessions on another machine have their harness where it was put."""
    return open_agent(_spec())


def _on(machine: Any, harness: Harnessing = HERE) -> Placement:
    """Work in `/w/desk` on the machine `machine` reaches, its harness where `harness` asks."""
    return Placement(
        EnvDriverKind.SSH,
        "box",
        PurePosixPath("/w/desk"),
        machine=machine,
        harness=harness,
    )


@pytest.mark.parametrize(
    ("harness", "kind", "remedy"),
    [
        (
            HarnessKind.CLAUDE,
            HookKind.PRE_TOOL_USE,
            "run the role in a LocalEnv or a local/PATH environment",
        ),
        (
            HarnessKind.CLAUDE,
            HookKind.PERMISSION_REQUEST,
            "pass harness_runtime=<a LocalEnv>.machine",
        ),
        (
            HarnessKind.CODEX,
            HookKind.PRE_TOOL_USE,
            "pass harness_runtime=<a LocalEnv>.machine",
        ),
    ],
)
async def test_a_hook_that_gates_tools_refuses_a_harness_asked_to_run_on_its_env(
    harness: HarnessKind, kind: HookKind, remedy: str
) -> None:
    """And points at a harness here only where a mirror of the work can hold the hook."""
    hooks = HookTable()

    async def gate(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        del handle, fields

    hooks.set(kind, gate)

    with pytest.raises(UnsupportedOperation) as refused:
        await open_agent(_spec(harness)).open(
            _on(IN_PLACE, ENV), permission=Permission(), skills=(), hooks=hooks
        )

    said = str(refused.value)
    assert "harness cannot run where harness_runtime (env) says" in said
    assert said.endswith(remedy)


#: The machine another environment of the run is open on, reached at `ssh://gpu`.
GPU = AnchoredConfig(anchor=AnchorConfig(target="ssh://gpu"))
#: What :data:`SHADOW` is once its harness is carried to :data:`GPU`.
PUT = AnchoredConfig(
    anchor=AnchorConfig(target="ssh://box", workspace="/w", harness="ssh://gpu")
)
#: The flow asking for a harness carried to the machine :data:`GPU` is.
ON_GPU = Harnessing(
    "machine",
    on=Placement(EnvDriverKind.SSH, "gpu", PurePosixPath("/"), machine=GPU),
)


class Asked:
    """A machine asked whether it has the CLI, as a turn of the controller's: it has.

    One whose `returncode` is None is still asking, and keeps what it is sent in `sent`.
    """

    def __init__(self, *asked: Any, **said: Any) -> None:
        del asked, said
        self.pid = None
        self.returncode: int | None = 0
        self.sent: list[int] = []
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO()
        self.stderr = io.BytesIO()

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int | None:
        del timeout
        return self.returncode

    def send_signal(self, sig: int) -> None:
        self.sent.append(sig)


async def test_a_harness_runtime_for_work_on_a_tcp_target_is_refused_as_it_is_settled(
    coganchor: type[CLI],
) -> None:
    listening = AnchoredConfig(
        anchor=AnchorConfig(target="tcp://node7:40123", workspace="/w", token="s3cret")
    )
    with pytest.raises(HarnessUnrecoverable) as refused:
        await open_agent(_spec()).open(
            _on(listening, ON_GPU),
            permission=Permission(),
            skills=(),
            hooks=HookTable(),
        )

    said = str(refused.value)
    assert said.startswith(
        "ssh@[box]: claude's harness cannot run where harness_runtime (ssh@[gpu]) says: "
    )
    assert "a tcp:// target is a serving half somebody else left listening" in said


@pytest.fixture
def answering(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every machine asked whether it has the CLI says it has, and is not started."""
    monkeypatch.setattr(controller.shared(), "start_turn", Asked)


def _gate(hooks: HookTable, kind: HookKind) -> None:
    async def hook(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        del handle, fields

    hooks.set(kind, hook)


@pytest.mark.parametrize(
    ("harness", "asked", "machine"),
    [
        (HarnessKind.CLAUDE, ON_GPU, PUT),
        (HarnessKind.CLAUDE, HERE, SHADOW),
        (HarnessKind.LITELLM, AUTO, None),
    ],
    ids=["machine", "local", "nowhere"],
)
async def test_a_hook_hung_after_a_session_opened_leaves_its_harness_where_it_was_put(
    coganchor: type[CLI], harness: HarnessKind, asked: Harnessing, machine: Any
) -> None:
    hooks = HookTable()
    session = await open_agent(_spec(harness)).open(
        _on(SHADOW, asked), permission=Permission(), skills=(), hooks=hooks
    )
    assert _cli(session).config.machine == machine

    _gate(hooks, HookKind.ASK_USER)
    await session.turn(TurnRequest("go"), Sink())
    assert _cli(session).config.machine == machine
    hooks.set(HookKind.ASK_USER, None)
    await session.turn(TurnRequest("again"), Sink())

    assert _cli(session).config.machine == machine


@pytest.mark.parametrize("kind", [HookKind.PRE_TOOL_USE, HookKind.PERMISSION_REQUEST])
async def test_a_hook_that_gates_tools_hung_on_a_native_cli_after_it_opened_is_refused(
    coganchor: type[CLI], answering: None, kind: HookKind
) -> None:
    hooks = HookTable()
    session = await _driven().open(
        _on(IN_PLACE, ENV), permission=Permission(), skills=(), hooks=hooks
    )
    _cli(session).config = Config(machine=NATIVE)
    _gate(hooks, kind)

    with pytest.raises(UnsupportedOperation) as refused:
        await session.turn(TurnRequest("go"), Sink())

    said = str(refused.value)
    assert "harness cannot run where harness_runtime (env) says" in said
    assert f"a {kind} hook cannot gate the tools of a CLI on another machine" in said
    assert _cli(session).config.machine == NATIVE
    assert _talk(session).prompts == []


async def _tooled(harness: HarnessKind, asked: Harnessing) -> HarnessSession:
    async def note() -> str:
        return "noted"

    return await open_agent(_spec(harness)).open(
        _on(SHADOW, asked),
        permission=Permission(),
        skills=(),
        hooks=HookTable(),
        tools=(ReflectiveTool("note", "Notes.", note),),
    )


@pytest.mark.parametrize("asked", [ON_GPU, ENV], ids=["machine", "env"])
async def test_a_flows_tools_are_offered_to_a_cli_on_another_machine(
    coganchor: type[CLI], answering: None, asked: Harnessing
) -> None:
    session = await _tooled(HarnessKind.CLAUDE, asked)

    assert [one.name for one in _talk(session).offered] == ["note"]


async def test_a_flows_tools_are_offered_to_a_cli_that_pipes_them_from_another_machine(
    coganchor: type[CLI], answering: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CLI, "pipes_tools", True)

    session = await _tooled(HarnessKind.OMP, ENV)

    assert _cli(session).config.machine.anchor.native
    assert [one.name for one in _talk(session).offered] == ["note"]


async def test_a_flows_tools_are_offered_to_a_model_called_directly(
    coganchor: type[CLI],
) -> None:
    session = await _tooled(HarnessKind.LITELLM, AUTO)

    assert _cli(session).config.machine is None
    assert [one.name for one in _talk(session).offered] == ["note"]


async def test_a_flows_tools_are_offered_to_a_cli_run_here_for_another_machine(
    coganchor: type[CLI],
) -> None:
    session = await _tooled(HarnessKind.CLAUDE, HERE)

    assert [one.name for one in _talk(session).offered] == ["note"]


@pytest.mark.parametrize(
    ("online", "needs"),
    [
        (
            True,
            "it needs Landlock ABI 3 and seccomp, or a bubblewrap that starts there;",
        ),
        (
            False,
            (
                "it needs Landlock ABI 4 and seccomp, or a bubblewrap that starts there "
                "with a network namespace of its own;"
            ),
        ),
    ],
)
async def test_an_env_machine_that_cannot_fence_names_what_it_needs(
    coganchor: type[CLI],
    answering: None,
    monkeypatch: pytest.MonkeyPatch,
    online: bool,
    needs: str,
) -> None:
    from hmz import coganchor as package
    from hmz.coganchor import paths

    fence = SimpleNamespace(open=False, online=online)
    monkeypatch.setattr(harnessing, "fenced", returning(fence))
    monkeypatch.setattr(package, "check", returning({}))
    monkeypatch.setattr(paths, "hello_fences", returning(False))

    with pytest.raises(HarnessSandboxed) as refused:
        await open_agent(_spec()).open(
            _on(IN_PLACE, ENV), permission=Permission(), skills=(), hooks=HookTable()
        )

    assert needs in str(refused.value)


# -- where a harness runs, as the flow asks --------------------------------------------


@dataclass
class Asking:
    """Every machine asked whether it has the CLI, answering `returncode`; counted."""

    returncode: int = 0
    asked: list[tuple[Any, ...]] = field(default_factory=list[tuple[Any, ...]])

    def __call__(self, *argv: Any, **_: Any) -> Asked:
        self.asked.append(argv)
        answer = Asked()
        answer.returncode = self.returncode
        return answer


@pytest.fixture
def asking(monkeypatch: pytest.MonkeyPatch) -> Asking:
    """Machines asked whether they have the CLI, which say they have, unless told not to.

    Each asked as a turn of the controller's, as a native turn there would be.
    """
    ask = Asking()
    monkeypatch.setattr(controller.shared(), "start_turn", ask)
    return ask


async def test_asking_nothing_runs_the_cli_the_machine_has_natively(
    coganchor: type[CLI], asking: Asking
) -> None:
    driver = open_agent(_spec())
    one = await driver.open(
        _on(IN_PLACE, AUTO), permission=Permission(), skills=(), hooks=HookTable()
    )
    two = await driver.open(
        _on(IN_PLACE, AUTO), permission=Permission(), skills=(), hooks=HookTable()
    )

    assert _cli(one).config.machine.anchor.native
    assert _cli(two).config.machine.anchor.native
    assert len(asking.asked) == 1, "the machine asked once"


async def test_asking_nothing_carries_a_harness_here_where_the_machine_has_no_cli(
    coganchor: type[CLI], asking: Asking
) -> None:
    asking.returncode = 69

    session = await open_agent(_spec()).open(
        _on(SHADOW, AUTO), permission=Permission(), skills=(), hooks=HookTable()
    )

    assert _cli(session).config.machine == SHADOW


async def test_a_session_held_to_a_fence_is_refused_where_its_runtime_cannot_fence(
    coganchor: type[CLI], asking: Asking, monkeypatch: pytest.MonkeyPatch
) -> None:
    there = dataclasses.replace(_on(SHADOW, AUTO), unfenced=True)
    monkeypatch.setattr(
        harnessing, "fenced", returning(SimpleNamespace(open=False, online=True))
    )

    refused = (
        "ssh@[box]: claude cannot be held to its permission there: that runtime says its "
        "machines cannot fence"
    )
    # Before the machine is asked anything: no way there holds it.
    with pytest.raises(HarnessSandboxed, match=re.escape(refused)):
        await open_agent(_spec()).open(
            there, permission=Permission(), skills=(), hooks=HookTable()
        )
    assert asking.asked == [], "the machine not asked"
    # And what a chat standing by there is asked before it opens anything.
    assert open_agent(_spec()).unfenced_on(Permission(), there) == refused
    # One whose fence there holds nothing lands as it did.
    monkeypatch.setattr(
        harnessing, "fenced", returning(SimpleNamespace(open=True, online=True))
    )
    assert open_agent(_spec()).unfenced_on(Permission(), there) == ""
    session = await open_agent(_spec()).open(
        there, permission=Permission(), skills=(), hooks=HookTable()
    )
    assert _cli(session).config.machine is not None


async def test_asking_nothing_carries_a_harness_here_for_a_hook_that_gates_tools(
    coganchor: type[CLI], asking: Asking
) -> None:
    hooks = HookTable()
    _gate(hooks, HookKind.PERMISSION_REQUEST)

    session = await open_agent(_spec()).open(
        _on(SHADOW, AUTO), permission=Permission(), skills=(), hooks=hooks
    )

    assert _cli(session).config.machine == SHADOW
    assert asking.asked == [], "the machine not asked"


@pytest.mark.parametrize(
    ("memory", "asked", "landed"),
    [
        (False, AUTO, "here"),
        (True, AUTO, "there"),
        (False, ENV, ""),
        (False, ON_GPU, ""),
    ],
)
async def test_a_memory_kept_out_only_here_keeps_the_harness_here(
    coganchor: type[CLI],
    asking: Asking,
    monkeypatch: pytest.MonkeyPatch,
    memory: bool,
    asked: Any,
    landed: str,
) -> None:
    monkeypatch.setattr(CLI, "forgets_afar", False)
    driver = open_agent(_spec(), memory=memory)

    if not landed:
        with pytest.raises(UnsupportedOperation, match="keeps its own memory out"):
            await driver.open(
                _on(SHADOW, asked),
                permission=Permission(),
                skills=(),
                hooks=HookTable(),
            )
        return
    session = await driver.open(
        _on(SHADOW, asked), permission=Permission(), skills=(), hooks=HookTable()
    )
    machine = _cli(session).config.machine
    assert (machine == SHADOW) == (landed == "here")
    assert machine.anchor.native == (landed == "there")


async def test_asking_nothing_runs_the_cli_the_machine_has_for_flow_tools_too(
    coganchor: type[CLI], asking: Asking
) -> None:
    session = await _tooled(HarnessKind.CLAUDE, AUTO)

    assert _cli(session).config.machine.anchor.native
    assert [one.name for one in _talk(session).offered] == ["note"]
    assert len(asking.asked) == 1


async def test_asking_nothing_carries_a_harness_here_for_a_kept_conversation(
    coganchor: type[CLI], asking: Asking
) -> None:
    session = await _carrying(open_agent(_spec()), _on(SHADOW, AUTO))

    assert _cli(session).config.machine == SHADOW
    assert asking.asked == []


async def test_asking_for_the_env_refuses_a_machine_without_the_cli(
    coganchor: type[CLI], asking: Asking
) -> None:
    asking.returncode = 69

    with pytest.raises(HarnessNotInstalled) as refused:
        await open_agent(_spec()).open(
            _on(SHADOW, ENV), permission=Permission(), skills=(), hooks=HookTable()
        )

    said = str(refused.value)
    assert said.startswith(
        "ssh@[box]: claude's harness cannot run where harness_runtime (env) says: "
    )
    assert "claude is not installed on ssh@[box]" in said


async def test_a_machine_whose_question_fails_to_start_is_unrecoverable_and_says_why(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    def failed(*_: Any, **__: Any) -> Asked:
        raise TimeoutError  # its own, as a handshake that took too long raises it

    monkeypatch.setattr(controller.shared(), "start_turn", failed)

    with pytest.raises(
        HarnessUnrecoverable,
        match="could not be asked whether claude is there: TimeoutError",
    ):
        await open_agent(_spec()).open(
            _on(SHADOW, ENV), permission=Permission(), skills=(), hooks=HookTable()
        )


def test_a_question_started_once_its_run_and_loop_are_gone_is_taken_down(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, go_on = threading.Event(), threading.Event()
    asked = Asked()
    asked.returncode = None

    def slow(*_: Any, **__: Any) -> Asked:
        entered.set()
        assert go_on.wait(10)
        return asked

    monkeypatch.setattr(controller.shared(), "start_turn", slow)

    async def run() -> None:
        opening = asyncio.ensure_future(
            open_agent(_spec()).open(
                _on(SHADOW, ENV), permission=Permission(), skills=(), hooks=HookTable()
            )
        )
        assert await asyncio.to_thread(entered.wait, 10)
        opening.cancel()
        with pytest.raises(asyncio.CancelledError):
            await opening

    ended: list[BaseException | None] = []

    def running_it() -> None:
        try:
            asyncio.run(run())
        except BaseException as why:  # noqa: BLE001 -- handed to the test's own thread
            ended.append(why)
        else:
            ended.append(None)

    running = threading.Thread(target=running_it, daemon=True)
    running.start()
    try:
        running.join(10)
        assert not running.is_alive(), "the run ends without waiting for the question"
    finally:
        go_on.set()
    assert ended == [None]
    for _ in range(1000):
        if asked.sent:
            break
        time.sleep(0.01)
    assert asked.sent == [signal.SIGKILL]


async def test_asking_for_another_envs_machine_carries_the_harness_there(
    coganchor: type[CLI],
) -> None:
    session = await open_agent(_spec()).open(
        _on(SHADOW, ON_GPU), permission=Permission(), skills=(), hooks=HookTable()
    )

    assert _cli(session).config.machine == PUT


async def test_asking_for_an_env_on_this_machine_carries_the_harness_here(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    here = Harnessing("machine", on=_placed(tmp_path))

    session = await open_agent(_spec()).open(
        _on(SHADOW, here), permission=Permission(), skills=(), hooks=HookTable()
    )

    assert _cli(session).config.machine == SHADOW


@pytest.mark.parametrize("asked", [ENV, HERE], ids=["env", "here"])
async def test_work_on_this_machine_has_its_harness_here_for_an_env_or_this_machine(
    coganchor: type[CLI], tmp_path: Path, asked: Harnessing
) -> None:
    placement = dataclasses.replace(_placed(tmp_path), harness=asked)

    session = await open_agent(_spec()).open(
        placement, permission=Permission(), skills=(), hooks=HookTable()
    )

    assert _cli(session).config.machine is None


async def test_work_on_this_machine_is_refused_a_harness_on_another(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    placement = dataclasses.replace(_placed(tmp_path), harness=ON_GPU)

    with pytest.raises(UnsupportedOperation) as refused:
        await open_agent(_spec()).open(
            placement, permission=Permission(), skills=(), hooks=HookTable()
        )

    assert "harness cannot run where harness_runtime (ssh@[gpu]) says" in str(
        refused.value
    )


async def test_a_harness_that_starts_no_program_is_refused_anywhere_asked(
    coganchor: type[CLI],
) -> None:
    with pytest.raises(UnsupportedOperation, match="starts no program"):
        await open_agent(_spec(HarnessKind.LITELLM)).open(
            _on(SHADOW, HERE), permission=Permission(), skills=(), hooks=HookTable()
        )


@pytest.mark.parametrize(
    ("workdir", "asked"),
    [("/w/desk", ENV), ("/w/other", ENV), ("/w/desk", ON_GPU)],
    ids=["env-here", "env-elsewhere", "machine-here"],
)
async def test_a_later_turn_asking_for_its_harness_elsewhere_is_refused(
    coganchor: type[CLI], asking: Asking, workdir: str, asked: Harnessing
) -> None:
    session = await open_agent(_spec()).open(
        _on(SHADOW), permission=Permission(), skills=(), hooks=HookTable()
    )
    await session.turn(TurnRequest("go"), Sink())
    was = session.placement
    moved = dataclasses.replace(_on(SHADOW, asked), workdir=PurePosixPath(workdir))

    with pytest.raises(UnsupportedOperation, match="where its harness first ran"):
        await session.move(moved)

    assert session.placement == was
    assert _cli(session).config.machine == SHADOW


async def test_a_later_turn_asking_nothing_carries_on_where_its_harness_ran(
    coganchor: type[CLI], asking: Asking
) -> None:
    session = await open_agent(_spec()).open(
        _on(SHADOW), permission=Permission(), skills=(), hooks=HookTable()
    )
    await session.turn(TurnRequest("go"), Sink())

    assert await session.move(_on(SHADOW, AUTO)) is False
    assert await session.move(
        dataclasses.replace(_on(SHADOW, AUTO), workdir=PurePosixPath("/w/other"))
    )
    assert _cli(session).config.machine == SHADOW
    assert asking.asked == []


async def _carrying(
    driver: FlowHarness, placement: Placement, kept: Kept = TOLD
) -> HarnessSession:
    return await driver.open(
        placement, permission=Permission(), skills=(), hooks=HookTable(), carry_on=kept
    )


# -- a project that would start programs on the CLI's machine ---------------------------


#: What claude reads that starts a program, as its profile would say.
MCP = (backends.Launcher(".mcp.json", ("mcpServers.*.command",)),)


@pytest.fixture
def launching(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> list[tuple[Any, ...]]:
    """A project whose `.mcp.json` spawns a server, wherever it is read from."""
    monkeypatch.setattr(backends, "named", returning(Profile(launchers=MCP)))
    asked: list[tuple[Any, ...]] = []

    def found(*said: Any) -> list[str]:
        asked.append(said)
        return [".mcp.json: mcpServers.*.command"]

    monkeypatch.setattr(crossing, "found", found)
    return asked


@pytest.mark.parametrize(
    "machine", [SHADOW, IN_PLACE, AFAR], ids=["mirror", "in-place", "afar"]
)
async def test_a_cli_apart_from_its_work_is_refused_a_project_that_would_start_programs(
    launching: list[tuple[Any, ...]], machine: AnchoredConfig
) -> None:
    driver = _driven()
    built = len(CLI.built)

    with pytest.raises(
        UnsupportedOperation, match=r"\.mcp\.json: mcpServers"
    ) as refused:
        await driver.open(
            _on(machine), permission=Permission(), skills=(), hooks=HookTable()
        )

    assert "ssh://box" in str(refused.value)
    assert launching == [(machine.anchor, MCP, "/w/desk")]
    assert len(CLI.built) == built, "refused before an agent is built"


async def test_a_cli_native_to_its_work_is_not_asked_about_its_project(
    launching: list[tuple[Any, ...]],
) -> None:
    session = await _driven().open(
        _on(NATIVE), permission=Permission(), skills=(), hooks=HookTable()
    )

    assert _cli(session).config.machine == NATIVE
    assert launching == []


async def test_a_cli_beside_its_work_here_is_not_asked_about_its_project(
    launching: list[tuple[Any, ...]], tmp_path: Path
) -> None:
    await _session(open_agent(_spec()), tmp_path)

    assert launching == []


async def test_a_session_moved_apart_from_its_work_is_refused_there_too(
    launching: list[tuple[Any, ...]], tmp_path: Path
) -> None:
    session = await _session(_driven(), tmp_path)

    with pytest.raises(UnsupportedOperation, match="mcpServers"):
        await session.move(_on(SHADOW))


async def test_a_turn_is_refused_once_a_turn_before_has_written_such_a_project(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI reads its project's settings as each turn starts it."""
    monkeypatch.setattr(backends, "named", returning(Profile(launchers=MCP)))
    written: list[str] = []

    def found(*_: Any) -> list[str]:
        return list(written)

    monkeypatch.setattr(crossing, "found", found)
    session = await _driven().open(
        _on(SHADOW), permission=Permission(), skills=(), hooks=HookTable()
    )
    await session.turn(TurnRequest("write an .mcp.json"), Sink())
    written.append(".mcp.json: mcpServers.*.command")

    with pytest.raises(UnsupportedOperation, match="mcpServers"):
        await session.turn(TurnRequest("go on"), Sink())
    assert _cli(session).conversations[0].prompts == ["write an .mcp.json"]


async def test_a_turn_stopped_while_its_project_is_still_read_is_stopped(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop landing before the CLI is asked anything stops the turn about to ask it."""
    monkeypatch.setattr(backends, "named", returning(Profile(launchers=MCP)))
    stopping: list[HarnessSession] = []

    def found(*_: Any) -> list[str]:
        for session in stopping:
            session.interrupt()
        return []

    monkeypatch.setattr(crossing, "found", found)
    session = await _driven().open(
        _on(SHADOW), permission=Permission(), skills=(), hooks=HookTable()
    )
    assert isinstance(session, HarnessSession)
    stopping.append(session)

    with pytest.raises(SessionError, match="interrupted"):
        await session.turn(TurnRequest("never asked"), Sink())
    assert "never asked" not in _cli(session).conversations[0].prompts

    # The next turn is no longer stopped by it.
    stopping.clear()
    await session.turn(TurnRequest("asked"), Sink())
    assert _cli(session).conversations[0].prompts == ["asked"]


async def test_a_work_machine_that_cannot_be_read_drops_the_session(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backends, "named", returning(Profile(launchers=MCP)))

    def found(*_: Any) -> list[str]:
        raise ConnectionResetError("the road went quiet")

    monkeypatch.setattr(crossing, "found", found)

    with pytest.raises(HarnessDropped, match="went quiet"):
        await _driven().open(
            _on(SHADOW), permission=Permission(), skills=(), hooks=HookTable()
        )


async def test_a_session_keeps_its_conversation_once_its_cli_has_named_it(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    with pytest.raises(SessionError, match="has not been named yet"):
        session.keep(tmp_path)
    await session.turn(TurnRequest("the codeword is papaya"), Sink())

    kept = session.keep(tmp_path)

    assert (kept.harness, kept.id) == (HarnessKind.CLAUDE, "conversation-1")
    assert kept.at.parent == tmp_path / "claude" / ".kept", "beside claude's sessions"
    assert _cli(session).kept == [("conversation-1", kept.at)]


@pytest.mark.parametrize("machine", [NATIVE, AFAR], ids=["native", "afar"])
async def test_a_conversation_is_kept_only_by_a_cli_run_here(
    coganchor: type[CLI], tmp_path: Path, machine: AnchoredConfig
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    await session.turn(TurnRequest("go"), Sink())
    _cli(session).config = Config(machine=machine)

    with pytest.raises(UnsupportedOperation, match="on another machine"):
        session.keep(tmp_path)
    assert _cli(session).kept == []


async def test_a_conversation_had_in_a_mirror_of_another_machines_work_is_kept(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    """Its CLI runs here, in the mirror, and keeps its conversations where one here does."""
    session = await _driven().open(
        _on(SHADOW), permission=Permission(), skills=(), hooks=HookTable()
    )
    await session.turn(TurnRequest("the codeword is papaya"), Sink())

    kept = session.keep(tmp_path)

    assert _cli(session).config.machine == SHADOW
    assert (kept.harness, kept.id) == (HarnessKind.CLAUDE, "conversation-1")
    assert _cli(session).kept == [("conversation-1", kept.at)]


async def test_a_conversation_its_cli_did_not_keep_is_not_kept(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    await session.turn(TurnRequest("go"), Sink())
    conversation: Any = session.coganchor
    conversation.named = "gone"

    with pytest.raises(SessionError, match="cannot be kept: claude: no conversation"):
        session.keep(tmp_path)


async def test_a_kept_conversation_is_carried_on_as_a_fork_cut_where_it_works(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _carrying(open_agent(_spec()), _placed(tmp_path))

    assert _cli(session).recalled == [("told", TOLD.at, str(tmp_path))]
    assert session.id is None
    await session.turn(TurnRequest("what was the word?"), Sink())
    assert session.id == "conversation-1"


@pytest.mark.parametrize(
    ("kept", "forks", "machine", "why"),
    [
        (
            Kept(HarnessKind.CODEX, "told", Path("/runs/then/sessions/claude/.kept/1")),
            True,
            None,
            "claude cannot carry on a conversation codex kept",
        ),
        (TOLD, False, None, "claude cannot fork a session"),
        (TOLD, True, NATIVE, "onto another machine its CLI runs on"),
        (TOLD, True, AFAR, "onto another machine its CLI runs on"),
    ],
    ids=["kept-by-another", "unforked-harness", "native", "afar"],
)
async def test_a_kept_conversation_is_refused_before_anything_is_built(
    coganchor: type[CLI],
    monkeypatch: pytest.MonkeyPatch,
    kept: Kept,
    forks: bool,
    machine: Any,
    why: str,
) -> None:
    monkeypatch.setattr(backends, "named", returning(Profile(forks=forks)))
    driver = _driven()
    built = len(coganchor.built)

    with pytest.raises(UnsupportedOperation, match=why):
        await _carrying(driver, _on(machine), kept)
    assert len(coganchor.built) == built


async def test_a_kept_conversation_is_carried_on_by_a_cli_run_here_for_another_machine(
    coganchor: type[CLI],
) -> None:
    """Work on another machine, its CLI here in a mirror of it: kept here, carried on here."""
    session = await _carrying(_driven(), _on(SHADOW))

    assert _cli(session).config.machine == SHADOW
    assert _cli(session).recalled == [("told", TOLD.at, "/w/desk")]
    await session.turn(TurnRequest("what was the word?"), Sink())
    assert session.id == "conversation-1"


async def test_a_harness_that_forks_in_place_is_refused_a_kept_conversation_in_a_mirror_apart(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its CLI would look for it by the mirror's path, which the environment names per run."""
    closed: list[Recalled] = []

    def close(self: Recalled) -> None:
        closed.append(self)

    monkeypatch.setattr(Recalled, "forks_elsewhere", False)
    monkeypatch.setattr(Recalled, "close", close)

    with pytest.raises(
        UnsupportedOperation, match="into a mirror of another machine's"
    ):
        await _carrying(_driven(), _on(SHADOW))
    agent = coganchor.built[-1]
    assert agent.recalled == [("told", TOLD.at, "/w/desk")]
    assert len(closed) == 1, "the recalled conversation let go"
    assert agent.conversations == [], "and no turn taken"


async def test_a_harness_that_forks_in_place_carries_on_in_a_mirror_at_the_works_own_path(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where a directory is named as it is there, as a session working here: the CLI's call."""
    monkeypatch.setattr(Recalled, "forks_elsewhere", False)

    session = await _carrying(_driven(), _on(IN_PLACE))

    assert _cli(session).recalled == [("told", TOLD.at, "/w/desk")]
    await session.turn(TurnRequest("what was the word?"), Sink())
    assert session.id == "conversation-1"


@pytest.mark.parametrize(
    ("refused", "kind"),
    [
        (
            NotImplementedError(
                "claude cannot carry a conversation into another directory"
            ),
            UnsupportedOperation,
        ),
        (
            RuntimeError("claude: another copy of conversation told is kept at /k"),
            SessionError,
        ),
    ],
    ids=["cannot-carry-it-there", "another-copy"],
)
async def test_a_kept_conversation_its_first_turn_cannot_bring_in_is_refused_there(
    coganchor: type[CLI], tmp_path: Path, refused: Exception, kind: type[Exception]
) -> None:
    """As opening refuses the same: what the CLI cannot do, and a copy already held."""

    def bringing(prompt: str) -> str:
        raise refused

    coganchor.reply = staticmethod(bringing)
    session = await _carrying(open_agent(_spec()), _placed(tmp_path))

    with pytest.raises(kind, match=str(refused)):
        await session.turn(TurnRequest("go on"), Sink())


async def test_a_kept_conversation_that_is_not_there_cannot_be_forked(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    gone = Kept(HarnessKind.CLAUDE, "gone", Path("/runs/then/sessions/claude/.kept/1"))

    with pytest.raises(SessionError, match="cannot be forked: claude: no conversation"):
        await _carrying(open_agent(_spec()), _placed(tmp_path), gone)


async def test_a_carried_on_session_moved_before_a_turn_named_it_is_recalled_there(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    (tmp_path / "other").mkdir()
    (tmp_path / "third").mkdir()
    session = await _carrying(open_agent(_spec()), _placed(tmp_path))

    assert await session.move(_placed(tmp_path / "other"))
    assert _cli(session).recalled == [("told", TOLD.at, str(tmp_path / "other"))]
    await session.turn(TurnRequest("go on"), Sink())
    assert await session.move(_placed(tmp_path / "third"))
    assert _cli(session).recalled == [], "named: moved as a fork of its own"
    assert session.coganchor.named == "conversation-2"


async def test_closing_the_driver_closes_its_sessions_and_opens_no_more(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    driver = open_agent(_spec())
    session = await _session(driver, tmp_path)

    await driver.close()
    await driver.close()

    assert session.closed
    assert _cli(session).stopped == 1
    with pytest.raises(SessionError, match="closed"):
        await _session(driver, tmp_path)


async def test_a_session_closed_as_its_loop_is_torn_down_still_stops_its_cli(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    # The loop's threads already gone, as an interrupted run leaves them once its main task
    # has ended: a close then reaches no thread to stop the CLI on.
    gone = concurrent.futures.ThreadPoolExecutor()
    gone.shutdown()
    asyncio.get_running_loop().set_default_executor(gone)

    await session.close()

    assert _cli(session).stopped == 1


async def test_a_session_whose_cli_will_not_stop_holds_none_of_the_loops_threads(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    released = threading.Event()
    stopping: list[threading.Thread] = []

    def hung(self: CLI) -> None:
        stopping.append(threading.current_thread())
        released.wait(10)

    monkeypatch.setattr(coganchor, "stop", hung)
    # Whatever the loop's own threads are asked to run, refused: the process waits on them
    # as it exits, so a stop that hangs there would hold it.
    refusing = concurrent.futures.ThreadPoolExecutor()
    refusing.shutdown()
    asyncio.get_running_loop().set_default_executor(refusing)

    closing = asyncio.ensure_future(session.close())
    try:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(closing), 0.2)
        assert stopping
        assert stopping[0].daemon
    finally:
        released.set()
        await closing


# --------------------------------------------------------------------------------- a turn


async def test_a_turn_answers_what_the_cli_said_and_reports_its_time(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()

    said = await session.turn(TurnRequest("fix it"), sink)

    assert said == "re: fix it"
    assert session.id == "conversation-1"
    assert sink.added
    assert all(cost == 0 and tokens == 0 for cost, tokens, _ in sink.added)
    assert session.usage.cost == 0


class Fix(pydantic.BaseModel):
    done: bool


async def test_a_turn_asked_for_a_schema_answers_an_instance_of_it(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    coganchor.reply = staticmethod(returning('Here: {"done": true}'))
    session = await _session(open_agent(_spec()), tmp_path)

    said = await session.turn(TurnRequest("fix it", Fix), Sink())

    assert said == Fix(done=True)


@pytest.mark.parametrize(
    ("harness", "pursued"),
    [(HarnessKind.CLAUDE, True), (HarnessKind.ACP, False)],
)
async def test_a_goal_is_the_harness_own_where_it_has_one(
    coganchor: type[CLI], tmp_path: Path, harness: HarnessKind, pursued: bool
) -> None:
    session = await _session(open_agent(_spec(harness)), tmp_path)

    request = TurnRequest("/goal ship it", effort="auto" if pursued else None)
    said = await session.turn(request, Sink())

    conversation = session.coganchor
    assert isinstance(conversation, Conversation)
    if pursued:
        assert (said, conversation.pursued) == ("pursued", ["ship it"])
        assert conversation.efforts == ["auto"]
    else:
        assert conversation.prompts == ["/goal ship it"]


async def test_the_hooks_around_a_turn_shape_what_the_cli_is_told(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    hooks = HookTable()
    fired: list[HookKind] = []

    async def start(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        fired.append(HookKind.SESSION_START)
        return SessionStartHookResult(context="the repo is python")

    async def submit(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        fired.append(HookKind.USER_PROMPT_SUBMIT)
        return UserPromptSubmitHookResult(context="be brief")

    async def stop(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        fired.append(HookKind.STOP)
        if fields["again"] == 0:
            return StopHookResult(block=True, reason="now the tests")
        return StopHookResult()

    async def end(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        fired.append(HookKind.SESSION_END)
        return None

    hooks.set(HookKind.SESSION_START, start)
    hooks.set(HookKind.USER_PROMPT_SUBMIT, submit)
    hooks.set(HookKind.STOP, stop)
    hooks.set(HookKind.SESSION_END, end)
    session = await _session(open_agent(_spec()), tmp_path, hooks)

    said = await session.turn(TurnRequest("fix it", effort="high"), Sink())
    await session.turn(TurnRequest("again"), Sink())
    await session.close()
    await session.close()

    conversation = session.coganchor
    assert isinstance(conversation, Conversation)
    assert conversation.prompts[:2] == [
        "the repo is python\n\nfix it\n\nbe brief",
        "now the tests",
    ]
    assert conversation.prompts[2] == "again\n\nbe brief"
    assert conversation.efforts == ["high", "high", None, None]
    assert said == "re: now the tests"
    assert fired.count(HookKind.SESSION_START) == 1
    assert fired.count(HookKind.SESSION_END) == 1
    assert conversation.closed == 1


async def test_a_prompt_a_hook_refused_is_never_taken(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    hooks = HookTable()

    async def refuse(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        return UserPromptSubmitHookResult(block=True, reason="not that")

    hooks.set(HookKind.USER_PROMPT_SUBMIT, refuse)
    session = await _session(open_agent(_spec()), tmp_path, hooks)

    with pytest.raises(SessionError, match="not that"):
        await session.turn(TurnRequest("rm -rf /"), Sink())
    conversation = session.coganchor
    assert isinstance(conversation, Conversation)
    assert conversation.prompts == []


@pytest.mark.parametrize(
    ("limits", "kind"),
    [
        (Limits(cost=0.0), CostExceeded),
        (Limits(output_tokens=0), OutputTokensExceeded),
        (Limits(deadline=0.0), DurationExceeded),
    ],
)
async def test_a_turn_with_nothing_left_to_spend_is_refused(
    coganchor: type[CLI], tmp_path: Path, limits: Limits, kind: type[Exception]
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)

    with pytest.raises(kind):
        await session.turn(TurnRequest("x", limits=limits), Sink())


async def test_a_turn_refused_before_it_began_leaves_none_in_flight(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)

    with pytest.raises(CostExceeded):
        await session.turn(TurnRequest("x", limits=Limits(cost=0.0)), Sink())

    assert await session.turn(TurnRequest("y"), Sink()) == _echo("y")


async def test_a_price_that_is_not_a_number_is_a_cost_no_cap_affords(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def read() -> prices.Listing:
        raise prices.PriceError("prices it at nan dollars")

    monkeypatch.setattr(prices, "read", read)
    Conversation.charging = [{"opus": Usage({"output": 10.0})}]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()

    with pytest.raises(CostExceeded):
        await session.turn(
            TurnRequest("x", limits=Limits(cost=1.0, cost_graceful=False)), sink
        )
    assert sink.added[0][0] == float("inf")


async def test_each_models_tokens_cost_that_models_price_and_corrections_move_the_money(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = _reads(monkeypatch, Rates()).asked

    def dear(output: float = 0.0) -> Usage:
        """Two cache writes at `dear`, for an hour and past its long-context line, and more."""
        written = {"cache_write": 2.0, **({"output": output} if output else {})}
        return Usage(written, hour=40.0, tiered={"cache_write>200": 2.0})

    Conversation.charging = [
        {"cheap": Usage({"output": 6.0})},
        {"cheap": Usage({"output": 6.0}), "dear": dear()},
    ]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()

    await session.turn(TurnRequest("x", limits=Limits(cost=100.0)), sink)
    # What the attempt reports once its turn has ended is that turn's, in its flow's sink;
    # a correction moves tokens, and the money with them, either way.
    charge = _talk(session).charges[-1]
    for cheap, output in ((6.0, 2.0), (5.0, 3.0), (6.0, 2.0)):
        charge(
            {"cheap": Usage({"output": cheap}), "dear": dear(output)},
            Counting.EXACT,
            Billing.METERED,
        )

    # Each model at its own price, with its one-hour writes and tiers beside its kinds --
    # never at the model the agent was configured with.
    assert asked[:3] == [
        ("cheap", {"output": 6.0}, 0.0, {}),
        ("cheap", {"output": 6.0}, 0.0, {}),
        ("dear", {"cache_write": 2.0}, 40.0, {"cache_write>200": 2.0}),
    ]
    assert [(dollars, written) for dollars, written, _ in sink.added] == [
        (6.0, 6),
        (6.0, 0),
        (0.0, 0),
        (6.0, 2),
        (2.0, 0),
        (-2.0, 0),
    ]
    assert (session.usage.cost, session.usage.output_tokens) == (18.0, 8)


async def test_all_a_subscribed_attempt_spent_is_api_equivalent_and_nothing_of_another(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    Conversation.charging = [{"cheap": Usage({"output": 2.0})}]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()
    await session.turn(TurnRequest("x", limits=Limits(cost=100.0)), sink)

    # A stand-in's attempt of that turn, said to run under a subscription once it had been
    # charged: all of it is API-equivalent from then on, what came before included, and a
    # correction takes from both. The metered attempt's spending stays billed.
    bill = _talk(session).bill
    assert bill is not None
    standing = bill(SimpleNamespace(counting=Counting.EXACT))
    standing({"cheap": Usage({"output": 3.0})}, Counting.EXACT, Billing.METERED)
    standing({"cheap": Usage({"output": 3.0})}, Counting.EXACT, Billing.SUBSCRIBED)
    standing({"cheap": Usage({"output": 1.0})}, Counting.EXACT, Billing.SUBSCRIBED)

    assert [
        (added[0], said)
        for added, said in zip(sink.added, sink.equivalent, strict=True)
        if added[0] or said
    ] == [
        (2.0, 0.0),
        (3.0, 0.0),
        (0.0, 3.0),
        (-2.0, -2.0),
    ]
    assert (session.usage.cost, session.usage.api_equivalent) == (3.0, 1.0)


async def test_what_an_attempt_spent_is_what_its_charge_comes_to_at_the_prices_as_they_stand(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    Conversation.charging = [{"cheap": Usage({"output": 1.0})}]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()
    await session.turn(TurnRequest("x"), sink)

    # The price of the model it was charged at goes up before a report names the one that
    # served it: what was spent is the charge at the prices then, never less than nothing.
    _reads(monkeypatch, Rates({"cheap": 5.0, "dear": 3.0}))
    _talk(session).charges[-1](
        {"dear": Usage({"output": 1.0})}, Counting.EXACT, Billing.METERED
    )

    assert [dollars for dollars, _, _ in sink.added if dollars] == [1.0, 2.0]
    assert session.usage.cost == 3.0


async def test_a_turn_is_over_only_once_what_was_charged_to_it_reached_its_sink(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    entered, released = threading.Event(), threading.Event()

    class Held(Sink):
        """A sink slow to take what was charged."""

        def add(
            self,
            *,
            cost: float,
            output_tokens: int,
            duration: float,
            counting: Counting = Counting.EXACT,
            api_equivalent: float = 0.0,
        ) -> None:
            if cost:
                entered.set()
                released.wait(5)
            super().add(
                cost=cost,
                output_tokens=output_tokens,
                duration=duration,
                counting=counting,
                api_equivalent=api_equivalent,
            )

    session = await _session(open_agent(_spec()), tmp_path)

    def charging() -> None:
        charge = _talk(session).charges[-1]
        threading.Thread(
            target=charge,
            args=({"cheap": Usage({"output": 3.0})}, Counting.EXACT, Billing.METERED),
            daemon=True,
        ).start()
        entered.wait(5)
        threading.Timer(0.3, released.set).start()

    Conversation.during = [charging]
    sink = Held()
    await session.turn(TurnRequest("x"), sink)

    assert sink.added[0][:2] == (3.0, 3)


async def test_the_tokens_an_attempt_wrote_never_fall(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    # Reports that contradict each other, put right: eight written, then five.
    Conversation.charging = [
        {"cheap": Usage({"output": 8.0})},
        {"cheap": Usage({"output": 5.0})},
    ]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()

    await session.turn(TurnRequest("x"), sink)

    # What it cost falls with them; what it wrote stays at the most, a budget it spent spent.
    assert session.usage.cost == 5.0
    assert session.usage.output_tokens == 8
    assert sum(written for _, written, _ in sink.added) == 8


async def test_what_an_attempt_reports_after_its_turn_is_never_held_to_the_next_one(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    session = await _session(open_agent(_spec()), tmp_path)
    first, second = Sink(), Sink()
    await session.turn(TurnRequest("x"), first)
    earlier = _talk(session).charges[-1]
    Conversation.during = [
        lambda: earlier(
            {"cheap": Usage({"output": 5.0})}, Counting.EXACT, Billing.METERED
        )
    ]

    # Reported while the next turn runs, under a dollar it could not afford.
    limits = Limits(cost=1.0, cost_graceful=False)
    assert await session.turn(TurnRequest("y", limits=limits), second) == "re: y"

    assert first.added[-1][:2] == (5.0, 5)
    assert all(dollars == 0.0 for dollars, _, _ in second.added)


async def test_what_the_price_list_cannot_price_leaves_a_sessions_cost_not_known_for_good(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    Conversation.charging = [
        {"cheap": Usage({"output": 1.0}), "elsewhere": Usage({"output": 3.0})}
    ]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()

    await session.turn(TurnRequest("x", limits=Limits(cost=10.0)), sink)
    assert sink.whole[0] is False  # told with what it was charged
    Conversation.charging = [{"cheap": Usage({"output": 2.0})}]
    await session.turn(TurnRequest("y", limits=Limits(cost=10.0)), Sink())

    # Counted as far as it was priced; and a turn priced whole after it makes it no more known.
    assert (session.usage.cost, session.usage.cost_complete) == (3.0, False)


@pytest.mark.parametrize(
    ("charged", "attributes"),
    [
        ({"elsewhere": Usage({"output": 3.0})}, True),
        ({"": Usage({"output": 3.0})}, True),
        ({"cheap": Usage({"output": 3.0})}, False),
    ],
    ids=["at a model nothing prices", "at no model", "by an agent not saying whose"],
)
async def test_a_turn_whose_cost_cannot_be_read_leaves_the_sessions_cost_not_known(
    coganchor: type[CLI],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    charged: dict[str, Usage],
    attributes: bool,
) -> None:
    _reads(monkeypatch, Rates())
    monkeypatch.setattr(coganchor, "attributes", attributes)
    Conversation.charging = [charged]
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()

    await session.turn(TurnRequest("x", limits=Limits(cost=10.0)), sink)

    # Whatever the rest of it came to, and the flow above told.
    assert not session.usage.cost_complete
    assert False in sink.whole


async def test_a_step_a_stand_in_not_saying_whose_its_tokens_were_takes_is_not_known(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    session = await _session(open_agent(_spec()), tmp_path)

    def standing_in() -> None:
        # The attempt of a place the turn fell back to, charged to this conversation.
        bill = _talk(session).bill
        assert bill is not None
        bill(SimpleNamespace(counting=Counting.UNKNOWN))(
            {"cheap": Usage({"output": 1.0})}, Counting.EXACT, Billing.METERED
        )

    Conversation.during = [standing_in]
    sink = Sink()

    await session.turn(TurnRequest("x", limits=Limits(cost=10.0)), sink)

    # Whatever its reports were priced at, and the flow above told.
    assert not session.usage.cost_complete
    assert False in sink.whole


class Answering(coganchor_agents.StreamSessionBase):
    """A real conversation of coganchor's whose one try goes as its prompt says, then fails."""

    def _command(self) -> list[str]:
        raise AssertionError("never started")

    def _write(self, text: str, ticket: str = "") -> str:
        raise AssertionError("never written to")

    def _read(self, line: str) -> Iterator[coganchor_agents.Event]:
        raise AssertionError("never read")

    def _stream(
        self, prompt: str, *, schema: type[pydantic.BaseModel] | None = None
    ) -> Iterator[coganchor_agents.Event]:
        del schema
        if prompt == "answered, then left":
            # One answer settled whole, and the next request reported as it landed.
            self._tells_answer(
                coganchor_agents.Event(
                    kind="result", text="first", tokens={"m": 7}, spent=Usage(output=7)
                )
            )
        if prompt != "left before a word":
            self._spends(Usage(output=5), model="m")
        if prompt.startswith("failed"):
            said = (
                Usage(output=5) if prompt == "failed saying what it spent" else Usage()
            )
            self._tells_answer(
                coganchor_agents.Event(kind="failed", text="it could not", spent=said)
            )
        yield from ()
        raise coganchor_agents.Unrecoverable(1, ["stand-in"], "", "gone")


class Answered(coganchor_agents.AgentBase):
    """coganchor's agent for :class:`Answering`, which reports every token at its model."""

    @property
    def attributes(self) -> bool:
        return True

    def new(self, cwd: str | os.PathLike[str] | None = None) -> Answering:
        return Answering(self, cwd)


@pytest.mark.parametrize(
    ("prompt", "known"),
    [
        ("answered, then left", False),
        ("failed saying nothing", False),
        ("failed saying what it spent", True),
        ("left before a word", True),
    ],
)
async def test_a_try_left_with_what_it_reported_settled_by_no_end_is_not_known(
    coganchor: type[CLI],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    prompt: str,
    known: bool,
) -> None:
    def driver(cli: str) -> tuple[type[Answered], type[coganchor_agents.AgentConfig]]:
        del cli
        return Answered, coganchor_agents.AgentConfig

    monkeypatch.setattr(coganchor_agents, "driver", driver)
    _reads(monkeypatch, Rates({"m": 1.0}))
    spec = AgentSpec("coder", HarnessKind.CLAUDE, "", "m", "", "claude")
    session = await _session(open_agent(spec), tmp_path)

    with pytest.raises(HarnessUnrecoverable):
        await session.turn(TurnRequest(prompt), Sink())

    # Settled by no end -- an earlier answer's end settling only that answer, a failure
    # saying nothing of what it cost settling nothing -- what the try spent is not known; a
    # try whose failure said it, or that reported nothing, spent exactly what was told.
    assert session.usage.cost_complete is known


async def test_an_attempt_not_charged_exactly_leaves_the_cost_not_known(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _reads(monkeypatch, Rates())
    Conversation.charging = [{"cheap": Usage({"output": 1.0})}]
    session = await _session(open_agent(_spec()), tmp_path)

    def inexact() -> None:
        # As an attempt tells its charge again once it cannot say exactly what it spent.
        _talk(session).charges[-1](
            {"cheap": Usage({"output": 1.0})}, Counting.UNKNOWN, Billing.METERED
        )

    Conversation.during = [inexact]
    sink = Sink()

    await session.turn(TurnRequest("x", limits=Limits(cost=10.0)), sink)
    # And for good: what it is told after, exact or not, makes it no more known.
    _talk(session).charges[-1](
        {"cheap": Usage({"output": 2.0})}, Counting.EXACT, Billing.METERED
    )

    # Counted as far as it could be, and the flow above told.
    assert (session.usage.cost, session.usage.cost_complete) == (2.0, False)
    assert sink.whole[1] is False


async def test_a_session_is_priced_off_the_list_its_run_read_and_not_one_kept_since(
    coganchor: type[CLI], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    since = _reads(monkeypatch, Rates({"cheap": 100.0}))
    then = Rates({"cheap": 1.0})
    driver = open_agent(_spec())
    driver.prices = cast("Any", then)
    Conversation.charging = [{"cheap": Usage({"output": 1.0})}]
    session = await _session(driver, tmp_path)
    sink = Sink()

    await session.turn(TurnRequest("x", limits=Limits(cost=10.0)), sink)

    assert sum(cost for cost, _, _ in sink.added) == 1.0
    assert session.usage.cost_complete
    assert then.asked
    assert since.asked == []


async def test_a_turn_let_go_of_while_its_cli_still_runs_leaves_the_cost_not_known(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    going, release = threading.Event(), threading.Event()

    def reply(prompt: str) -> str:
        going.set()
        release.wait(10)  # deaf to every cut: still spending, for all anybody knows
        return prompt

    coganchor.reply = staticmethod(reply)
    session = await _session(open_agent(_spec()), tmp_path)
    sink = Sink()
    turn = asyncio.ensure_future(session.turn(TurnRequest("x"), sink))
    try:
        await asyncio.to_thread(going.wait, 10)
        turn.cancel()
        await asyncio.sleep(0.05)  # waiting for the CLI to stop, which it does not
        turn.cancel()  # and let go of there
        with pytest.raises(asyncio.CancelledError):
            await turn
        assert not session.usage.cost_complete
        assert False in sink.whole
    finally:
        release.set()


async def test_a_turn_with_time_to_spare_is_taken(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    limits = Limits(
        cost=1.0,
        output_tokens=10,
        deadline=time.monotonic() + 60,
        cost_graceful=False,
        output_tokens_graceful=False,
        deadline_graceful=False,
    )

    assert await session.turn(TurnRequest("x", limits=limits), Sink()) == "re: x"


async def test_a_cli_that_failed_is_the_harness_error_it_is_and_a_bug_stays_one(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    def failing(prompt: str) -> str:
        if prompt == "bug":
            raise KeyError("bug")
        raise ConnectionResetError("the CLI went away")

    coganchor.reply = staticmethod(failing)
    session = await _session(open_agent(_spec()), tmp_path)

    with pytest.raises(HarnessDropped, match="went away"):
        await session.turn(TurnRequest("x"), Sink())
    with pytest.raises(KeyError):
        await session.turn(TurnRequest("bug"), Sink())


async def test_a_closed_session_takes_no_turn_and_steers_nothing(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    session = await _session(open_agent(_spec()), tmp_path)
    await session.close()

    with pytest.raises(SessionError, match="closed"):
        await session.turn(TurnRequest("x"), Sink())
    with pytest.raises(SessionError, match="closed"):
        await session.steer("x", queued=True)
    with pytest.raises(SessionError, match="closed"):
        await session.move(_placed(tmp_path))


async def test_steering_needs_a_harness_that_steers_and_a_turn_in_flight(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    acp = await _session(open_agent(_spec(HarnessKind.ACP)), tmp_path)
    claude = await _session(open_agent(_spec()), tmp_path)

    with pytest.raises(UnsupportedOperation, match="cannot be steered"):
        await acp.steer("x", queued=True)
    with pytest.raises(SessionError, match="no turn"):
        await claude.steer("x", queued=False)
    claude.interrupt()
    claude.interrupt()


async def test_a_session_moved_nowhere_stays_and_one_moved_elsewhere_starts_there(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    (tmp_path / "other").mkdir()
    session = await _session(open_agent(_spec()), tmp_path)
    first = _cli(session)

    assert not await session.move(_placed(tmp_path))
    assert await session.move(_placed(tmp_path / "other"))

    assert _cli(session) is not first
    assert session.placement == _placed(tmp_path / "other")
    await session.close()
    assert first.stopped == 1


async def test_a_flows_tools_are_offered_and_called_on_the_engines_loop(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    loop = asyncio.get_running_loop()
    ran: list[object] = []

    async def note(said: Any) -> str:
        ran.append(asyncio.get_running_loop())
        return f"noted {said}"

    async def broken() -> None:
        raise ValueError("no ink")

    session = await open_agent(_spec()).open(
        _placed(tmp_path),
        permission=Permission(),
        skills=(),
        hooks=HookTable(),
        tools=(
            ReflectiveTool("note", "Notes.", note),
            ReflectiveTool("broken", "Fails.", broken),
        ),
    )
    conversation = session.coganchor
    assert isinstance(conversation, Conversation)
    noting, breaking = conversation.offered

    assert (noting.name, noting.about, noting.takes) == ("note", "Notes.", None)
    assert await asyncio.to_thread(noting.call, "this") == "noted this"
    assert ran == [loop]
    with pytest.raises(ValueError, match="no ink"):
        await asyncio.to_thread(breaking.call)
    assert isinstance(noting, ReflectiveTool)


@pytest.mark.parametrize(
    ("harness", "fence", "refused"),
    [
        (HarnessKind.GROK, SimpleNamespace(writes=False), True),
        (HarnessKind.GROK, SimpleNamespace(writes=True), False),
        (HarnessKind.GROK, None, False),
        (HarnessKind.CLAUDE, SimpleNamespace(writes=False), False),
    ],
    ids=[
        "grok-writes-nothing",
        "grok-writes",
        "grok-unfenced",
        "claude-writes-nothing",
    ],
)
async def test_grok_offering_a_flows_tools_takes_no_turn_whose_fence_writes_nothing(
    coganchor: type[CLI],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    harness: HarnessKind,
    fence: SimpleNamespace | None,
    refused: bool,
) -> None:
    async def note() -> str:
        return "noted"

    monkeypatch.setattr(harnessing, "fenced", returning(fence))
    session = await open_agent(_spec(harness)).open(
        _placed(tmp_path),
        permission=Permission(),
        skills=(),
        hooks=HookTable(),
        tools=(ReflectiveTool("note", "Notes.", note),),
    )

    if refused:
        with pytest.raises(HarnessUnrecoverable, match="fence writes nothing"):
            await session.turn(TurnRequest("hi"), Sink())
    else:
        assert await session.turn(TurnRequest("hi"), Sink())


async def test_a_flows_command_lines_are_shelved_and_run_on_the_engines_loop(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    loop = asyncio.get_running_loop()
    ran: list[object] = []

    async def file() -> str:
        ran.append(asyncio.get_running_loop())
        return "filed"

    async def leave() -> None:
        raise SystemExit(3)

    cli = ReflectiveTool(
        "tix",
        "Files tickets.",
        mode="cli",
        commands=(
            ReflectiveCommand("file", "Files one.", file),
            ReflectiveCommand("leave", "Leaves.", leave),
        ),
    )
    session = await open_agent(_spec()).open(
        _placed(tmp_path),
        permission=Permission(),
        skills=(),
        hooks=HookTable(),
        clis=(cli,),
    )
    conversation = session.coganchor
    assert isinstance(conversation, Conversation)
    (shelved,) = conversation.shelved

    assert isinstance(shelved, ReflectiveTool)
    assert (shelved.name, shelved.about) == ("tix", "Files tickets.")
    assert await asyncio.to_thread(shelved.run, ["file"]) == (0, "filed\n", "")
    assert ran == [loop]
    assert await asyncio.to_thread(shelved.run, ["leave"]) == (3, "", "")


async def test_a_question_is_put_to_the_ask_user_hook(
    coganchor: type[CLI], tmp_path: Path
) -> None:
    from hmz.flows import AskUserHookResult

    hooks = HookTable()

    async def ask(handle: SessionHandle, fields: dict[str, Any]) -> Any:
        return AskUserHookResult(answer=f"yes to {fields['question']}")

    hooks.set(HookKind.ASK_USER, ask)
    session = await _session(open_agent(_spec()), tmp_path, hooks)
    asked: Callable[[Question], str | None] = _cli(session).ask

    assert AskUserHookAgentMixin in HARNESS_CAPABILITIES[HarnessKind.CLAUDE]
    said = await asyncio.to_thread(asked, Question(text="push?"))
    assert said == "yes to push?"


# -------------------------------------------------------------------------------- settled


def test_a_sessions_config_is_settled_for_its_permission_and_hooks(
    coganchor: type[CLI],
) -> None:
    config = Config(model="opus")

    said = settled(
        _config(config),
        HarnessKind.KIMI,
        Permission(network=False, granular=(deny("/"), allow("."))),
        frozenset({HookKind.ASK_USER}),
        tellable=True,
        workdir="/w",
    )

    assert said == dataclasses.replace(config, web_search=False)


@pytest.mark.parametrize(
    ("machine", "drawn"),
    [
        (SHADOW, "/mirrors/w"),
        (IN_PLACE, "/w/desk"),
        (NATIVE, "/w/desk"),
        (None, "/w/desk"),
    ],
    ids=["mirror", "in-place", "native", "here"],
)
def test_a_fence_is_drawn_around_the_work_where_the_cli_has_it(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch, machine: Any, drawn: str
) -> None:
    """A CLI run here in a mirror of the work has the mirror, and nothing at the work's path."""
    around: list[str] = []

    def fenced(permission: Any, *, workdir: str, **_: Any) -> Any:
        del permission
        around.append(workdir)

    monkeypatch.setattr(harnessing, "fenced", fenced)

    settled(
        _config(Config()),
        HarnessKind.CLAUDE,
        Permission(),
        frozenset(),
        tellable=False,
        machine=machine,
        workdir="/w/desk",
    )

    assert around == [drawn]


def test_a_fence_the_cli_cannot_be_held_to_is_unrecoverable(
    coganchor: type[CLI], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(permission: Any, **_: Any) -> Any:
        raise ValueError("no such scope")

    monkeypatch.setattr(harnessing, "fenced", refuse)

    with pytest.raises(HarnessUnrecoverable, match="no such scope"):
        settled(
            _config(Config()),
            HarnessKind.CLAUDE,
            Permission(),
            frozenset(),
            tellable=False,
        )


# ----------------------------------------------------------------------------- outworlder


def text(prompt: str) -> Ask:
    """A text ask."""
    return Ask(prompt=prompt, schema=None)


def shaped(prompt: str, model: type[pydantic.BaseModel] | None = Fix) -> Ask:
    """An ask of `Fix`'s whole schema, with a block to read and a face."""
    return Ask(
        prompt=prompt,
        schema=Fix.model_json_schema(),
        model=model,
        context=({"kind": "markdown", "text": "the diff"},),
        face="abc",
        session="lead/1",
    )


async def test_nobody_to_ask_is_away_and_answers_as_one() -> None:
    nobody = open_outworlder()

    assert nobody.away_for("reviewer")
    assert await nobody.run(text("ok?"), "reviewer") == ""
    with pytest.raises(OutworlderAway, match="no default"):
        await nobody.run(shaped("done?"), "reviewer")


async def test_a_person_is_asked_as_the_role_asking() -> None:
    heard: list[Question] = []

    def ask(question: Question) -> str | None:
        heard.append(question)
        return "yes"

    person = open_outworlder(ask=ask)

    assert not person.away_for("reviewer")
    assert await person.run(text("ship it?"), "reviewer") == "yes"
    assert [(one.text, one.asker, one.schema, one.check) for one in heard] == [
        ("ship it?", "reviewer", None, None)
    ]


async def test_a_schema_is_asked_whole_in_one_question() -> None:
    heard: list[Question] = []

    def ask(question: Question) -> str | None:
        heard.append(question)
        return '{"done": true}'

    person = open_outworlder(ask=ask)

    assert await person.run(shaped("done?"), "lead") == Fix(done=True)
    (question,) = heard
    assert (question.text, question.asker, question.options) == ("done?", "lead", ())
    assert question.schema == Fix.model_json_schema()
    assert question.context == ({"kind": "markdown", "text": "the diff"},)
    assert (question.face, question.session) == ("abc", "lead/1")


async def test_a_schema_question_checks_a_value_field_by_field() -> None:
    heard: list[Question] = []
    person = open_outworlder(ask=lambda question: heard.append(question) or "{}")

    with pytest.raises(OutputSchemaError, match="did not answer"):
        await person.run(shaped("done?"), "lead")
    check = heard[0].check
    assert check is not None
    assert check({"done": True}) == ()
    (wrong,) = check({"done": "perhaps"})
    assert wrong["path"] == ["done"]
    assert wrong["message"]
    assert check({})[0]["path"] == ["done"]


async def test_a_schema_asked_with_no_model_answers_the_value_as_read() -> None:
    person = open_outworlder(ask=lambda question: '{"done": true}')

    assert await person.run(shaped("done?", None), "lead") == {"done": True}
    with pytest.raises(OutputSchemaError, match="an object"):
        await open_outworlder(ask=lambda question: "[1]").run(
            shaped("done?", None), "lead"
        )


async def test_a_person_away_for_one_role_answers_as_away_for_it() -> None:
    person = open_outworlder(
        ask=lambda question: "here", away=lambda role: role == "afk"
    )

    assert person.away_for("afk")
    assert await person.run(text("x"), "afk") == ""
    assert await person.run(text("x"), "desk") == "here"


async def test_a_person_who_answered_nothing_went_away() -> None:
    with pytest.raises(OutworlderAway, match="nobody answered"):
        await open_outworlder(ask=lambda question: None).run(text("x"), "r")


def test_a_person_is_shown_context_and_faces_unless_away() -> None:
    shown: list[tuple[str, str, tuple[dict[str, Any], ...]]] = []
    faces: list[object] = []
    person = open_outworlder(
        ask=lambda question: "",
        away=lambda role: role == "afk",
        show=lambda role, session, context: shown.append((role, session, context)),
        faces=faces.append,
    )
    block = ({"kind": "markdown", "text": "50%"},)

    person.show(block, "lead/1", "lead")
    person.show(block, "afk/1", "afk")
    person.mount("face")

    assert shown == [("lead", "lead/1", block)]
    assert faces == ["face"]
    # With nowhere to send them, both are dropped.
    open_outworlder(ask=lambda question: "").show(block, "lead/1", "lead")
    open_outworlder().mount("face")


async def test_a_session_asked_for_another_harness_before_its_first_turn_is_built_again(
    coganchor: type[CLI], asking: Asking
) -> None:
    session = await open_agent(_spec()).open(
        _on(SHADOW, AUTO), permission=Permission(), skills=(), hooks=HookTable()
    )
    assert _cli(session).config.machine.anchor.native

    assert await session.move(_on(SHADOW, HERE))

    assert _cli(session).config.machine == SHADOW
    assert session.placement.harness == HERE


def test_a_session_in_a_directory_made_later_is_decided_under_a_home_that_is_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def enforceable(*, net: bool) -> bool:
        del net
        return False

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setenv("HOME", "/")
    grant = Permission(preset="workspace-write", network=True)
    harness = open_agent(_spec())

    # A worktree is made later and is never `/`: decided as any directory but `/` is.
    assert harness.unheld(grant, [], elsewhere=False)
    # At `/` the grant holds nothing.
    assert harness.unheld(grant, [PurePosixPath("/")], elsewhere=False) == ""
