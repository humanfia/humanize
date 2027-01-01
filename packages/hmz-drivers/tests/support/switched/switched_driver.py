"""A harness whose owner starts its CLI, `cli.py`: once a turn, or held open by its model's name."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from hmz.harnessdrivers import Flowing, Listing, Profile
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Edits,
    Event,
    Fence,
    Model,
    SessionBase,
    StreamSessionBase,
    merged,
    merger,
    work_file,
)

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

PROFILE = Profile(
    name="switched",
    aliases=("switched",),
    home_var="SWITCHED_HOME",
    home_dir=".switched",
    logs=(),
    efforts=("high", "low"),
    forks=True,
    rewrites=("config.json",),
    silence=5.0,
)


@dataclass(frozen=True, slots=True)
class Config(AgentConfig):
    """The common settings, nothing of its own."""


def _merged(read: Mapping[str, str | None]) -> dict[str, str]:
    said = json.loads(read["config.json"] or "{}")
    return {"config.json": json.dumps({**said, "driver": "merged"})}


@merger
def _writes(home: Path, said: object, readable: object, writable: object) -> None:
    del said, readable, writable
    (home / "config.json").write_text('{"driver": "merged"}')


#: What each asks of the home its CLI is started in.
EDITS = Edits(reads=("config.json",), files=_merged, own=(("logs", True),))


class Merging(SessionBase):
    """One that only merges into its CLI's home, of a model called `*-merging`."""

    def _edits(self) -> Edits | None:
        return None if self._agent.config.model.endswith("-merging") else EDITS

    def _merges(self) -> tuple[tuple[str, str], ...]:
        return () if self._edits() else (merged(_writes),)


class Once(Merging, CommandSessionBase):
    """A conversation that is one run of the CLI a turn."""

    takes_tools: ClassVar[bool] = True

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        if prompt.startswith("work:"):
            held = work_file(self, prompt.removeprefix("work:"))
            prompt = json.dumps([["print", repr(held)]])
        return ["switched", "turn"], prompt

    def _read_session_id(self, transcript: str) -> str:
        del transcript
        return "once"


class Open(Merging, StreamSessionBase):
    """A conversation that is one run of the CLI, held open."""

    takes_tools: ClassVar[bool] = True

    def _starts(self) -> Mapping[str, Any]:
        if self._agent.config.model != "open-listening":
            return {}
        return {"needs": {"listen": [8080]}, "native": True}

    def _command(self) -> list[str]:
        return ["switched", "serve"]

    def _write(self, text: str, ticket: str = "") -> str:
        del ticket
        return text + "\n"

    def _read(self, line: str) -> Iterable[Event]:
        said = json.loads(line)
        if "text" in said:
            yield Event(kind="text", text=said["text"])
            return
        if self._id is None:
            self._adopt("open")
        yield Event(kind="result", text=said["result"])


class SwitchedAgent(AgentBase):
    """An agent of it: a model called `open*` holds its CLI open."""

    memories: ClassVar[bool] = False

    def new(self, cwd: str | os.PathLike[str] | None = None) -> SessionBase:
        return (Open if self.config.model.startswith("open") else Once)(self, cwd)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    said: list[Any] = json.loads(run(["models"]))
    return [Model(one, profile.efforts) for one in said]


def _unoffered(fence: Fence | None) -> str | None:
    if fence is not None and not fence.writes:
        return "it writes nothing"
    return None


class Switched:
    """The harness driver its `hmz.toml` names."""

    profile = PROFILE
    agent = SwitchedAgent
    config = Config

    def listing(self) -> Listing:
        """The models it runs, which its CLI says."""
        return Listing(read=_models, advisory=("small",))

    def flowing(self) -> Flowing:
        """What it cannot do for a flow, as a harness says that has to write to be offered tools."""
        return Flowing(unoffered=_unoffered)
