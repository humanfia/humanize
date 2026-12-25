"""A harness driver for `echo-cli`: the worked example of `docs/builder/harness-drivers.md`.

`echo-cli --json [--resume <id>]` reads a prompt on stdin and prints one JSON line,
`{"session": <id>, "answer": <prompt>, "tokens": <n>}`: a new session's id when none is
resumed, the same one when it is. That is a CLI run once per turn, so its session is a
:class:`~hmz.harnessdrivers.engine.CommandSessionBase`: `_turn` builds the command, `_reads`
reads each line it prints, `_result` the answer it ends on and `_read_session_id` the id every
later turn resumes. Its facts are a :class:`~hmz.harnessdrivers.Profile`; and it can be asked
which models it runs, which is the one optional capability it has
(:class:`~hmz.harnessdrivers.CanListModels`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from hmz.coganchor.types import Model
from hmz.harnessdrivers import Listing, Profile
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Event,
)

if TYPE_CHECKING:
    import os
    from collections.abc import Callable, Iterable

#: What `echo-cli` is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="echo-cli",
    aliases=("echo-cli", "echo"),
    home_var="ECHO_CLI_HOME",
    home_dir=".echo-cli",
    logs=(),
    efforts=("high", "low"),
)


@dataclass(frozen=True, slots=True)
class EchoCliConfig(AgentConfig):
    """What an `echo-cli` agent is built from: the common settings, nothing of its own."""


class EchoCliSession(CommandSessionBase):
    """One `echo-cli` session: a run of the command per turn, resumed by the id it printed."""

    protocol: ClassVar[bool] = True

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        argv = ["echo-cli", "--json", "--model", self._agent.config.model]
        if self._id is not None:
            argv += ["--resume", self._id]
        return argv, prompt

    def _reads(self, line: str, *, error: bool) -> Iterable[Event]:
        # The one line it prints is the answer, which `_result` reads; what it says on
        # stderr is what it is doing.
        if error:
            yield Event(kind="tool", text=line.rstrip("\n"))

    def _result(self, transcript: str) -> Event:
        said = json.loads(transcript.strip().splitlines()[-1])
        return Event(kind="result", text=str(said["answer"]))

    def _read_session_id(self, transcript: str) -> str:
        return str(json.loads(transcript.strip().splitlines()[-1])["session"])


class EchoCliAgent(AgentBase):
    """An `echo-cli` agent: one account, model and effort, and the sessions it holds."""

    def new(self, cwd: str | os.PathLike[str] | None = None) -> EchoCliSession:
        """Opens a new session, which `echo-cli` names at its first turn."""
        return EchoCliSession(self, cwd)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Asks `echo-cli --list-models`, one model a line."""
    return [
        Model(line.strip(), profile.efforts, profile.swarms)
        for line in run("echo-cli", "--list-models").splitlines()
        if line.strip()
    ]


class EchoCliDriver:
    """The harness driver its `hmz.toml` names: the profile, the agent and its config."""

    profile = PROFILE
    agent = EchoCliAgent
    config = EchoCliConfig

    def listing(self) -> Listing:
        """How `echo-cli` is asked which models it runs."""
        return Listing(read=_models)
