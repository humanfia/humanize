"""mimocode: opencode under another name, and driven the same way.

The program is the same one, installed as `mimo` and serving models of its own, so what it is
driven by is opencode's driver with the command it answers to and the flags that differ. Here
rather than as a second name in opencode's driver (:mod:`hmz.harnessdrivers._shared.opencode`)
because it is a second backend: it has its own home, its own models and its own place at a
prompt, and a reader looking for what drives `mimo` should find a driver called that.

In a chat it carries what opencode's runs carry, the same way: `/<name>` as `--command`, `@path`
as `--file`, the catalog listed by its own `debug config` and `debug skill`, and `!` not at all.
What differs is its built-in commands, which are more than opencode's: the ones it serves
whatever it is configured with are listed here, and the two an experimental flag of its own
adds are left out, there being no asking a run whether they are on.
"""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.opencode.opencode_agent import (
    OpencodeAgent,
    OpencodeAgentConfig,
    OpencodeSession,
)
from hmz.harnessdrivers._shared.placed import is_here, reads_of_home
from hmz.harnessdrivers.engine import Failed, Unrecoverable, Unserved, named

from .mimo_profile import DATABASE

if TYPE_CHECKING:
    from collections.abc import Mapping

#: What a gateway way calls the provider it configures, the variable that says where it is --
#: which is how a turn knows its account is one -- and the one its model is named by. All three
#: are the gateway ways' own, in its profile
#: (:mod:`.mimo_profile`).
_GATEWAY, _URL, _MODEL = "humanize", "MIMO_GATEWAY_URL", "MIMO_GATEWAY_MODEL"

#: Where in its data home mimocode keeps its memory -- each project's, the user's and each
#: session's -- whose files its system prompt names whatever its config says, and which its
#: `memory` tool searches. A turn that keeps the CLI's memory out keeps this directory where
#: the run keeps its sessions (:meth:`MimoCodeAgent._keeping_swaps`).
_MEMORY = "memory"

#: Where under the user's home mimocode finds Claude Code's memory to index for that tool
#: where `memory.cc_index` says so, which such a turn keeps beside its own as well: empty,
#: whatever any config says.
_INDEXED = ".claude/projects"

#: What that turn's config says on top, so that the run's directory stays empty: under
#: `memory.disable_write` nothing is written there, no checkpoint rebuild puts it in front of
#: the model and no dream or distill runs.
_FORGETTING: dict[str, Any] = {_MEMORY: {"disable_write": True}}

#: What moves every directory of mimocode's -- its data home, memory and sessions with it --
#: under one of its own, ahead of the XDG ones Humanize finds them by.
_MOVED = "MIMOCODE_HOME"


class MimoCodeSession(OpencodeSession):
    """A mimocode conversation, held and resumed exactly as an opencode one is."""

    command: ClassVar[str] = "mimo"
    permits: ClassVar[str] = "MIMOCODE_PERMISSION"
    configures: ClassVar[str] = "MIMOCODE_CONFIG_CONTENT"
    # Its database under its own name. Its builds keep to it unless told otherwise -- its
    # `MIMOCODE_DISABLE_CHANNEL_DB` is on unless set to `0` (0.1.18) -- but an exported
    # `MIMOCODE_DB` still moves it, so it is said here as opencode's is.
    stores: ClassVar[str] = "MIMOCODE_DB"
    database: ClassVar[str] = DATABASE
    builtins: ClassVar[tuple[tuple[str, str], ...]] = (
        *OpencodeSession.builtins,
        (
            "dream",
            "manually consolidate project memory from memory files and raw trajectory",
        ),
        (
            "distill",
            (
                "find repeated workflows in recent work and package them into skills, "
                "subagents, or commands"
            ),
        ),
        ("goal", "set a stop-condition goal; runs until a judge says it's met"),
        ("rebuild", "rebuild the conversation context now from the latest checkpoint"),
    )

    def _environment(self) -> dict[str, str]:
        """What opencode's driver runs a turn with, and what mimocode needs beside it.

        One thing opencode does not do: mimocode reads Claude Code's `~/.claude.json` as it
        starts, for the MCP servers configured there, and dies where it may not -- which a fence
        that keeps the home from being read is. That file is another CLI's, secrets and all, so
        it is not granted; mimocode is told to leave Claude Code's settings alone instead, which
        where the fence would have refused it reading them is nothing it could have had.

        And under a gateway account, the model this turn is of as the one its provider lists:
        see :meth:`_gateway`.

        And its web search, where the agent is to have it. Since 0.1.17 mimocode offers its
        `websearch` and `codesearch` tools only where `MIMOCODE_ENABLE_EXA` is set, so a
        permission table allowing them allows nothing on its own: the variable is what puts
        them in front of the model. Left alone everywhere else -- unsaid, the turn has whatever
        the person at this machine has set, and denied, the table takes them away whatever
        the variable says.
        """
        environment = dict(super()._environment())
        config = self._agent.config
        if not reads_of_home(self._agent, ".claude.json"):
            environment["MIMOCODE_DISABLE_CLAUDE_CODE"] = "1"
        if config.web_search:
            environment["MIMOCODE_ENABLE_EXA"] = "1"
        if served := self._gateway():
            environment[_MODEL] = served
        return environment

    def _starts(self) -> Mapping[str, Any]:
        """What opencode's asks for, and where its memory is kept apart from the user's.

        Said of every process of a turn that keeps the CLI's memory out, its `debug config`
        too (:meth:`MimoCodeAgent.apart`), by who starts it: a CLI that this process starts has
        it with the sessions that are kept apart.
        """
        asked = super()._starts()
        agent = cast("MimoCodeAgent", self._agent)
        if agent.config.memory or agent.owned is None:
            return asked
        return {**asked, "answered": agent.apart()}

    def _permissions(self) -> dict[str, str | dict[str, str]]:
        """MiMo's notebook editor has its own permission, separate from edit."""
        allowed = super()._permissions()
        if allowed.get("edit") == "deny":
            allowed["notebook_edit"] = "deny"
        return allowed

    def _offers(self, lodged: list[str]) -> bool:
        """Whether this turn writes the config variable, as opencode's does or to forget.

        Always for a turn that keeps the CLI's memory out, whose config says
        :data:`_FORGETTING` (:meth:`_added`).

        Args:
          lodged: Where the flow's skills this session carries are.
        """
        return super()._offers(lodged) or not self._agent.config.memory

    def _added(self, config: dict[str, Any]) -> dict[str, Any]:
        """The config this turn writes, with :data:`_FORGETTING` said over it to forget.

        For a turn that keeps the CLI's memory out, beside whatever else it says of memory.

        Args:
          config: The config, the flow's callbacks and skills added.

        Returns:
          It, so said.
        """
        if not self._agent.config.memory:
            memory: object = config.get(_MEMORY)
            config[_MEMORY] = (
                cast("dict[str, Any]", memory) if isinstance(memory, dict) else {}
            ) | _FORGETTING[_MEMORY]
        return config

    def _forgets(self) -> None:
        """Refuses a turn whose config says otherwise than :data:`_FORGETTING` after all.

        Its config variable is merged under its managed config and its organization's rather
        than over them, so what those say is what holds: memory written in the run's directory
        for the run's next turn to find. Asked of mimocode itself before every turn, as its
        `debug config` resolves every layer in the turn's own environment: an organization's
        config is fetched afresh, and may change between two.

        Raises:
          ValueError: If the config variable is no object to add to (:meth:`_offering`).
          Failed: If it could not be asked, which another try may come out differently on.
          Unrecoverable: If a layer over the run's own says one of them otherwise.
        """
        command = type(self).command
        # Strict: what the turn starts with is refused as its own start would refuse it -- a
        # config variable that is no object -- rather than as an answer that could not be had.
        resolved = self._debug("config", strict=True)
        if not isinstance(resolved, dict):
            why = (
                f"{command}: its `debug config` did not say what keeps its memory out; "
                f"`{command} debug config` run by hand says why"
            )
            raise Failed(1, [command], "", why)
        memory: object = cast("dict[str, Any]", resolved).get(_MEMORY)
        said = cast("dict[str, Any]", memory) if isinstance(memory, dict) else {}
        crossed = [
            key
            for key, value in _FORGETTING[_MEMORY].items()
            if said.get(key) is not value
        ]
        if not crossed:
            return
        settings = " and ".join(f"{_MEMORY}.{key}" for key in crossed)
        why = (
            f"{command}: a config it reads over the run's own -- its managed or its "
            f"organization's -- sets {settings} otherwise, which keeps mimocode's memory "
            "in the turn; set it to true there"
        )
        raise Unrecoverable(1, [command], "", why)

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        """Opencode's turn, with a gateway account's model spelled as mimocode is asked for it.

        And refused where it keeps the CLI's memory out and nothing keeps mimocode's memory
        directory out of it (:meth:`MimoCodeAgent._forgetting`), or its config says otherwise
        after all (:meth:`_forgets`).

        Args:
          prompt: The input prompt for this turn.

        Returns:
          The command and the prompt to write to it.
        """
        agent = self._agent
        if not agent.config.memory:
            if isinstance(agent, MimoCodeAgent):
                agent._forgetting()  # noqa: SLF001 -- the session is the agent's own
            self._forgets()
        argv, stdin = super()._turn(prompt)
        if served := self._gateway():
            argv[argv.index("--model") + 1] = f"{_GATEWAY}/{served}"
        return argv, stdin

    def _gateway(self) -> str:
        """The id a gateway account's endpoint serves this turn's model under, if it is one.

        A gateway way configures one provider, `humanize`, with one model under it, named by a
        variable: mimocode refuses a model its provider does not list, and what the endpoint
        lists is far more than the one the account was made with. So the variable is set to
        this turn's model, which makes every id the endpoint serves one a turn may name. Either
        spelling of it is taken -- the bare id the endpoint lists, which is what the catalogue
        of such an account is, and `humanize/<id>`, which is what mimocode lists it as -- and
        nothing past the first `/` is read as a provider, an endpoint's own ids having those.
        Every model of such an account is the gateway's, then, even one spelled like a
        provider of mimocode's own: `anthropic/claude-x` is an id a router serves, and the
        account is the gateway rather than whatever else the CLI could reach.

        Returns:
          The id, or "" for an account that is not a gateway's, whose model is its own to
          spell.
        """
        if _URL not in self._agent.environment():
            return ""
        return self._agent.config.model.removeprefix(f"{_GATEWAY}/")

    def _unattended(self) -> list[str]:
        """What tells mimocode that nobody is there to answer it.

        Its own spelling of opencode's `--auto`: the same setting under the name this fork
        gives it, which is Claude Code's. Not to be confused with its top-level `--never-ask`,
        which is the other thing a session can be asked to stop stopping for and leaves the
        permissions exactly where they were. And, as opencode's, one no managed config of it
        forbids (0.1.17).
        """
        return ["--dangerously-skip-permissions"]


@dataclass(frozen=True, kw_only=True)
class MimoCodeAgentConfig(OpencodeAgentConfig):
    """What mimocode is configured with: everything opencode is, being the same program.

    The model is written as mimocode writes it, `provider/id`, since a model here belongs to
    the provider that serves it and mimocode is asked for the pair.
    """


class MimoCodeAgent(OpencodeAgent):
    """mimocode, driven through its own command line, one run per turn."""

    configured: ClassVar[str] = "mimocode"
    #: Its memory is kept out by the supervisor that keeps its sessions where the run does
    #: (:meth:`_keeping_swaps`), which is this machine's.
    forgets_afar: ClassVar[bool] = False

    def _keeping_swaps(self) -> tuple[tuple[str, str], ...]:
        """Where its sessions are kept, and for a turn keeping its memory out, its memory too.

        mimocode names its memory files in its system prompt whatever its config says, and
        `memory.disable_write` stops it writing them, not reading them. So a turn that keeps
        the CLI's memory out keeps that directory where the run keeps its sessions, as Claude
        Code's `projects/` is: one of the run's own, which holds nothing of the user's, and
        which its config keeps empty (:data:`_FORGETTING`). And Claude Code's, which it would
        index into the run's database where a config said so (:data:`_INDEXED`).

        Returns:
          The kept sessions' pairs, and for such a turn its memory's and Claude Code's under
          both spellings of the home each is in.

        Raises:
          Unserved: For such a turn where the run keeps no sessions of it
            (:meth:`_forgetting`).
        """
        kept = super()._keeping_swaps()
        return kept if self._config.memory else (*kept, *self.apart())

    def apart(self) -> tuple[tuple[str, str], ...]:
        """Its memory's directory and Claude Code's, and where a turn finds them instead.

        Returns:
          A pair for each spelling of the home each is in.

        Raises:
          Unserved: Where the run keeps no sessions of it (:meth:`_forgetting`).
        """
        instead = self._forgetting()
        profile = named(self.backend)
        assert profile is not None  # noqa: S101 -- mimocode's profile is always there
        environment = self._environ() or os.environ
        homes = [(profile.directory(environment), _MEMORY)]
        if self.runs is not None and self.runs.home:
            homes.append((Path(self.runs.home), _MEMORY))
        homes.append((Path(environment.get("HOME") or Path.home()), _INDEXED))
        pairs = (
            (str(Path(spelled) / name), str(instead / name))
            for at, name in homes
            for spelled in sorted({str(at), os.path.realpath(at)})
        )
        return tuple(dict.fromkeys(pairs))

    def _forgetting(self) -> Path:
        """Where a turn that keeps the CLI's memory out keeps what it keeps apart: its sessions'.

        Returns:
          Its directory among the run's sessions, which what is kept apart is kept under.

        Raises:
          Unserved: Where the run keeps no sessions of it -- a machine that cannot supervise
            a turn, `sessions_in_epic = false`, or an agent no run drives -- or :data:`_MOVED`
            moves them, and so nothing keeps the user's memory out of the turn.
        """
        at, runs = self.keeps, self.runs
        if runs is None:
            is_kept = self._keeping()
        else:
            # It names the CLI's own home where the run keeps none.
            is_kept = (
                at is not None
                and runs.kept is not None
                and Path(runs.kept).is_relative_to(at)
                and runs.answers
                and is_here(self)
            )
        if at is None or not is_kept:
            msg = (
                f"{type(self).__name__} keeps its CLI's own memory out of a turn only where "
                "the run keeps its sessions, which it does not for this one; run the flow "
                "on a Linux machine where Humanize can supervise the CLI, with "
                "sessions_in_epic on"
            )
            raise Unserved(msg)
        if moved := (self._environ() or os.environ).get(_MOVED):
            # Its data home is under that one then, its sessions with it, and neither is
            # where the run keeps what it keeps of mimocode's.
            msg = (
                f"{type(self).__name__} keeps its CLI's own memory out of a turn only in the "
                f"data home Humanize keeps its sessions from, and {_MOVED}={moved} moves it; "
                f"unset {_MOVED} for the run"
            )
            raise Unserved(msg)
        return at / self.backend if runs is None else Path(runs.kept or at)

    def new(self, cwd: str | os.PathLike[str] | None = None) -> MimoCodeSession:
        """Opens a new mimocode session, in the directory it is given or in this one."""
        return MimoCodeSession(self, cwd)
