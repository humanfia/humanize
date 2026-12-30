"""A harness that runs no CLI: its prompt is a JSON list of steps, taken in order.

Each step is a list, its name first:

- `["say", text]`, `["think", text]`, `["tool", line]`, `["child", line]`, `["childs-end", line]`
- `["spend", model, {kind: tokens}]`, with `{"hour": .., "tiered": ..}` after it or not
- `["accounted"]`, `["subscribed"]`, `["inexact"]`
- `["state", {model: {kind: tokens}}]` says what the turn came to, in place of what was spent
- `["late", seconds, model, {kind: tokens}]` spends once the turn may be over
- `["gate", tool, input]` and `["permit", tool, input]` ask before a tool, and say what became
  of it; `["ask", question, options]` says what was answered
- `["call", tool, arguments]` and `["run", program, argv]` reach for the flow's own
- `["name", id]` as the CLI says it, `["held", kind]` what holds it from now on
- `["sleep", seconds]`, `["wait"]` until the turn is cut, `["deaf", seconds]`,
  which no cut ends, `["word"]` until a word is put in
- `["spawn", argv]` runs a program to its end, which no cut ends either
- `["fail", status, words]`, `["raise", words]`, `["end", text, cut]`

A prompt that is no list is answered `did: <prompt>`, and `recall` with every prompt before it.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.drivers._internal.model.accounts import Model
from hmz.drivers._internal.steering import NotOpenError
from hmz.harnessdrivers import Listing, Profile, Sign
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    AnchoredConfig,
    Event,
    Failed,
    Moment,
    NativeCommand,
    Question,
    SessionBase,
    Usage,
    runs_elsewhere,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pydantic import BaseModel

PROFILE = Profile(
    name="scripted",
    aliases=("scripted", "scrip"),
    home_var="SCRIPTED_HOME",
    home_dir=".scripted",
    logs=(),
    efforts=("high", "low"),
    forks=True,
    signs=(
        Sign("throttled", "too many requests"),
        Sign("dropped", "connection lost"),
        Sign("unlisted", "no such model"),
    ),
)


@dataclass(frozen=True, slots=True)
class Config(AgentConfig):
    """The common settings, nothing of its own."""


class Conversation(SessionBase):
    """One conversation, held in this process."""

    takes_tools: ClassVar[bool] = True
    forks_elsewhere: ClassVar[bool] = True

    def __init__(self, agent: AgentBase, cwd: str | os.PathLike[str] | None) -> None:
        super().__init__(agent, cwd)
        self.said: list[str] = []
        self.called = ""
        self.held: dict[str, Any] = {}
        self.gone = threading.Event()
        self.words: list[str] = []
        self.stirred = threading.Event()
        self.taking = False
        self.origin: Conversation | None = None

    def fork(self, **where: Any) -> SessionBase:
        made = super().fork(**where)
        assert isinstance(made, Conversation)
        made.origin = self
        return made

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        if self.origin is not None:
            self.said, self.origin = [*self.origin.said], None
        self.gone.clear()
        self.words = []
        self.charged: dict[str, Usage] = {}
        self.taking = True
        try:
            yield from self._taken(prompt, schema)
        finally:
            self.taking = False

    def _scripted(self) -> dict[str, str]:
        """The variables of its own it would start a CLI with."""
        left = {
            name: value
            for name, value in os.environ.items()
            if name not in self._agent.hushed()
        }
        return {
            name: value
            for name, value in {**left, **self._agent.environment()}.items()
            if name.startswith("SCRIPTED_")
        }

    def _pursue(self, objective: str) -> Iterator[Event]:
        for n in range(2):
            yield Event(kind="text", text=f"step {n}")
            self._attempting().spends(Usage(output=1), "goal-model")
        self._lands()
        yield Event(kind="result", text=f"goal met: {objective}")

    def _holder(self) -> dict[str, Any] | None:
        return self.held or super()._holder()

    def recalls(self, name: str, said: list[str]) -> None:
        """Stands for a conversation that was kept."""
        self._id, self.said = name, said

    def keep(self, into: str | os.PathLike[str]) -> None:
        at = pathlib.Path(into)
        at.mkdir(parents=True)
        (at / self.id).write_text(json.dumps(self.said), encoding="utf-8")

    def _lands(self) -> None:
        """Takes the name its CLI gave it, or one of its own, as a turn lands."""
        if self._id is None:
            self._adopt(self.called or f"talk-{uuid.uuid4()}")

    def _taken(self, prompt: str, schema: type[BaseModel] | None) -> Iterator[Event]:
        heard = "\n".join(self.said)
        self.said.append(prompt)
        answer = f"did: {prompt}"
        if prompt == "recall":
            answer = heard
        if prompt == "where":
            answer = json.dumps(
                {
                    "cwd": self.cwd,
                    "effort": self.effort,
                    "env": self._scripted(),
                    "offered": [one.name for one in (*self.tools, *self.clis)],
                    "schema": schema and schema.model_json_schema(),
                }
            )
        if self.native_turn and prompt.startswith("/model "):
            self.model = prompt.removeprefix("/model ")
            answer = ""
        cut = ""
        for step in _steps(prompt):
            match step:
                case ["end", answer, *rest]:
                    cut = rest[0] if rest else ""
                    break
                case ["name", name]:
                    self.called = name
                    self._tells(name)
                case ["fail", status, words]:
                    raise Failed(status, ["scripted"], "", words)
                case ["raise", words]:
                    raise RuntimeError(words)
                case _:
                    yield from self._step(step)
        self.taking = False
        self._lands()
        yield Event(kind="result", text=answer, cut=cut, models=self.charged)

    def _step(self, step: list[Any]) -> Iterator[Event]:
        trying = self._attempting()
        match step:
            case ["say", text]:
                yield Event(kind="text", text=text)
            case ["think", text]:
                yield Event(kind="reasoning", text=text)
            case ["tool", line]:
                yield Event(kind="tool", text=line)
            case ["child", line]:
                yield Event(kind="subagent", text=line, whose="child-1")
            case ["childs-end", line]:
                yield Event(kind="subagent-ends", text=line, whose="child-1")
            case ["spend", model, kinds, *dear]:
                also: dict[str, Any] = dear[0] if dear else {}
                spent = Usage(kinds, **also)
                trying.spends(spent, model)
                self.charged[model] = self.charged.get(model, Usage()) + spent
            case ["state", models]:
                self.charged = {name: Usage(one) for name, one in models.items()}
                trying.states(self.charged, Usage(), whole=True)
            case ["accounted"]:
                trying.accounted()
            case ["subscribed"]:
                trying.subscribed()
            case ["inexact"]:
                trying.inexact()
            case ["held", kind]:
                self.held = {"kind": kind, "limitations": []}
            case ["late", seconds, model, kinds]:
                threading.Timer(seconds, trying.spends, (Usage(kinds), model)).start()
            case ["sleep", seconds]:
                time.sleep(seconds)
            case ["wait"]:
                assert self.gone.wait(60)
            case ["deaf", seconds]:
                time.sleep(seconds)
            case ["spawn", argv]:
                with subprocess.Popen(argv, start_new_session=True) as program:
                    yield Event(kind="text", text=str(program.pid))
            case ["word"]:
                assert self.stirred.wait(60)
                self.stirred.clear()
                for word in self.words:
                    self.said.append(word)
                    yield Event(kind="took", text=word)
            case _:
                yield Event(kind="text", text=self._asks(step))

    def _asks(self, step: list[Any]) -> str:
        """What the flow made of what the agent reached for."""
        match step:
            case ["gate" | "permit" as how, tool, given]:
                moment = (
                    Moment.PRE_TOOL_USE if how == "gate" else Moment.PERMISSION_REQUEST
                )
                said = self._fire(moment, tool=tool, called=given)
                return f"refused: {said.because}" if said.refused else f"ran {tool}"
            case ["ask", question, options]:
                answer = self._agent.asked(Question(question, tuple(options)))
                return f"answered: {answer}"
            case ["call", name, given]:
                (tool,) = [one for one in self.tools if one.name == name]
                try:
                    return f"said: {tool.called(given)}"
                except Exception as why:  # noqa: BLE001 -- what the agent reads
                    return f"failed: {why}"
            case ["run", name, argv]:
                (cli,) = [one for one in self.clis if one.name == name]
                return json.dumps(cli.run(argv))
            case _:
                raise ValueError(f"there is no step {step}")

    def interject(self, text: str) -> None:
        if not self.taking:
            raise NotOpenError("nothing is being taken")
        if text == "no":
            raise RuntimeError("it will not have it")
        self.words.append(text)
        self.stirred.set()

    def natives(self) -> list[NativeCommand]:
        return [NativeCommand("/", "model", "Picks the model.", "pass")]

    def _cuts(self) -> None:
        self.gone.set()

    def _shut(self) -> None:
        self.gone.set()


def _steps(prompt: str) -> list[list[Any]]:
    try:
        said = json.loads(prompt)
    except ValueError:
        return []
    return cast("list[list[Any]]", said) if isinstance(said, list) else []


class ScriptedAgent(AgentBase):
    """An agent of it. A model called `counted-*` says every token it spends."""

    moments: ClassVar[frozenset[Moment]] = frozenset(Moment)

    @property
    def attributes(self) -> bool:
        return self.config.model.startswith("counted")

    def new(self, cwd: str | os.PathLike[str] | None = None) -> Conversation:
        """Opens a conversation, which its first turn names."""
        return Conversation(self, cwd)

    def recall(
        self,
        session_id: str,
        kept: str | os.PathLike[str],
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        at = pathlib.Path(kept) / session_id
        if not at.exists():
            raise RuntimeError(f"scripted: no conversation {session_id} under {kept}")
        held = self.new(cwd)
        held.recalls(session_id, json.loads(at.read_text(encoding="utf-8")))
        return held

    def resume(
        self, session_id: str, cwd: str | os.PathLike[str] | None = None
    ) -> SessionBase:
        held = super().resume(session_id, cwd)
        assert isinstance(held, Conversation)
        machine = self.config.machine
        afar = isinstance(machine, AnchoredConfig) and (
            machine.anchor.native or runs_elsewhere(machine.anchor)
        )
        if not afar:
            at = pathlib.Path(self.keeps or "", "scripted", session_id)
            own = self.kept()
            if not at.exists() and own is not None:
                at = own / session_id
            if not at.exists():
                raise RuntimeError(f"scripted: no conversation {session_id} under {at}")
            held.said = json.loads(at.read_text(encoding="utf-8"))
        return held


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    del run
    return [Model("small", profile.efforts), Model("large", ("high",))]


class Scripted:
    """The harness driver its `hmz.toml` names."""

    profile = PROFILE
    agent = ScriptedAgent
    config = Config

    def listing(self) -> Listing:
        """The models it runs, which nothing is asked for."""
        return Listing(read=_models, advisory=("small",))
