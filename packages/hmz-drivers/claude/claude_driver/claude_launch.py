"""What a Claude Code process starts with, and the policy it starts under.

The lowest layer of a Claude Code session (:class:`~.claude_agent.ClaudeCodeSession`): the
environment its process is given, the version probe, the model it is routed to and the aliases it
is told, the grants its fence makes and the managed settings that refuse a launch, and the gating
of its hook table; with the permission modes Humanize tells Claude Code.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import TYPE_CHECKING, Any

from hmz.harnessdrivers._shared.placed import is_here, is_online, writes
from hmz.harnessdrivers.engine import (
    AgentBase,
    Failed,
    Moment,
    StreamSessionBase,
    Unrecoverable,
    Unserved,
    backends,
    run,
)

from . import claude_clouds
from .claude_settings import MANAGED_MCP, managed

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


#: The CLI normally backgrounds work. A flow opts in to waiting for it only
#: through an explicit false value in the account or inherited environment.
_BACKGROUND = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
_ENABLED = frozenset({"0", "false", "no", "off"})

#: Humanize falls back only where `agent.spec` says a turn may move to.
#: And a fresh session remembers nothing of the last: the `projects/` it shares with the run's
#: other sessions keeps transcripts to resume, not notes Claude would read into the next one.
_TURN_ENV = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_NO_MODEL_FALLBACK": "1",
}

#: The names Claude Code takes for a model besides its id, which it resolves to one: a model it
#: is told by one of these is running under another name than it was told, and rightly.
#: `[1m]` after any of them, or after an id, is the same model with a longer context window.
ALIASES = frozenset({"default", "best", "opus", "sonnet", "haiku", "fable", "opusplan"})

#: The family each alias of Claude Code's stands for, where an account can point it elsewhere.
#: Not `opusplan`, which is two -- one to plan on and one to work on -- and a choice of both.
_ALIASED = {"opus": "OPUS", "sonnet": "SONNET", "haiku": "HAIKU", "fable": "FABLE"}

#: The families Claude Code names a model by where nobody named one: an agent defined to run
#: on `sonnet` or `haiku` -- `Explore` among them -- an `Agent` call that asks for one, and the
#: small requests Claude makes on `haiku` by itself. Each is read from
#: `ANTHROPIC_DEFAULT_<FAMILY>_MODEL` where that is set, as 2.1.345 reads them. Not `fable`:
#: 2.1.345 tells a main model whose id is the one `fable` stands for that it is Claude Fable,
#: in its own system prompt, and a subagent asked for `fable` is held by the subagents' own
#: model below anyway.
_FAMILIES = ("OPUS", "SONNET", "HAIKU")


def _pinned(model: str) -> dict[str, str]:
    """Every choice of model Claude Code makes beside `--model`, made `model`.

    The families, the small requests' own model (which 2.1.345 still reads, for a title it
    writes by itself), and every subagent's, forced past whatever an `Agent` call or an
    agent's definition names -- a definition can name a full id rather than a family.

    Args:
      model: The model every one of them is to be.

    Returns:
      The variables, as Claude Code reads them.
    """
    return {
        **{f"ANTHROPIC_DEFAULT_{family}_MODEL": model for family in _FAMILIES},
        "ANTHROPIC_SMALL_FAST_MODEL": model,
        "CLAUDE_CODE_SUBAGENT_MODEL": model,
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
    }


#: An id that says it is one of Anthropic's: a part of it that is `claude-` and a family or a
#: generation, wherever a cloud or a router puts it -- `us.anthropic.claude-opus-5-5-v1:0`,
#: `anthropic/claude-sonnet-5`. A name that merely has `claude` in it says nothing, and nor
#: does a router's path before the model: read from the last `/` on.
_CLAUDE_ID = re.compile(
    r"(?:^|[.:])claude-(?:opus|sonnet|haiku|fable|mythos|instant|\d)"
)

#: The switches that send a turn to a cloud rather than to an endpoint of somebody's own:
#: every model a cloud serves under them is Anthropic's. On as Claude Code reads one (:func:`_on`).
_CLOUDS = (
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_USE_MANTLE",
    "CLAUDE_CODE_USE_ANTHROPIC_AWS",
    "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
)


def _on(value: str | None) -> bool:
    """Whether a switch is on, as Claude Code reads one: `0` and `false` are off."""
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


#: Every variable a choice of model for a turn is read from (:meth:`ClaudeCodeSession._aliased`).
_ROUTING = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    *_pinned(""),
    *_CLOUDS,
)


def anthropic(model: str) -> bool:
    """Whether a model is one of Anthropic's: an alias of Claude Code's or a Claude id.

    No model at all is Claude Code's own default, which is one too.

    Args:
      model: The model, as Claude Code is told it.

    Returns:
      Whether it is Anthropic's.
    """
    asked = model.lower().removesuffix("[1m]").rsplit("/", 1)[-1]
    return not asked or asked in ALIASES or _CLAUDE_ID.search(asked) is not None


#: The mode a fenced agent runs at: `bypassPermissions`, the mode that asks nothing. A fence
#: is the grant: what the agent may change is held by the wall
#: around the CLI and everything it starts, so nothing is left for a mode to hold, and a mode that
#: put an action to approval would be a second grant standing in front of the first -- plan
#: mode above all, which holds an agent that may change nothing by having it work everything
#: out and do none of it. An agent that writes nothing is held by its tools instead (see
#: :data:`_WRITING_TOOLS`), and runs at this mode as well.
#:
#: An agent with no fence, one driven by hand, is told no mode at all: the flag is left off
#: altogether, which leaves it at whatever `claude --print` would have run at on this account
#: -- the way :meth:`ClaudeCodeSession._command` says `--effort` only where there is an
#: effort. A mode spelled "" would be a flag carrying nothing, which is a mode named badly
#: rather than a mode unasked for.
#:
#: An account's managed settings may forbid this mode (`"disableBypassPermissionsMode":
#: "disable"`), and a Claude told it on such an account does not refuse: it starts the turn at
#: `default` and says so in its `system/init`. So :data:`DECLINED` is where a fenced agent
#: runs there, with every request it still makes answered yes (see
#: :meth:`ClaudeCodeSession._declined`) -- told it from the start where this machine's managed
#: settings say so (:func:`managed`), and moved to it where only the `system/init` does, a
#: user's own settings saying it; and :data:`ASKING` is where it runs while a hook is
#: hung on `PERMISSION_REQUEST`, which a mode that asks nothing would never reach.
BYPASS = "bypassPermissions"

#: Where a fenced agent runs on an account whose managed settings forbid `bypassPermissions`,
#: or as root, where Claude refuses it: the most permissive of Claude's modes that is neither
#: that nor `auto`, whose requests a model answers. What it still asks about is answered yes,
#: and the same tools are withheld.
DECLINED = "acceptEdits"

#: Where a fenced agent runs while a hook is hung on `PERMISSION_REQUEST`: the mode that asks
#: before every tool that would change something, so that the hook is asked and may say no to
#: what `bypassPermissions` would have let through. Every account allows it.
ASKING = "manual"

#: The managed setting that forbids `bypassPermissions`.
BYPASS_OFF = "permissions.disableBypassPermissionsMode"


class Launching(StreamSessionBase):
    """The environment, route, grants and policy each process of a session starts under."""

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has started nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: Whether the process now up was given a hook table of its own, and whether the
        #: command line just built gave one -- the same pair, for the same reason: a hook hung
        #: or taken down between two turns is a process started under the wrong answer.
        self._gated: bool | None = None
        self._gating = False
        #: What this machine's managed settings forbid, read as the command line was built
        #: (:func:`managed`), against where each is said.
        self._forbidding: dict[str, str] = {}
        #: Whether the command line just built serves `PreToolUse` over the stream rather than
        #: by a table, and whether the process now up was started so.
        self._serving = False
        self._served = False
        self._switch = "1"

    def _environment(self) -> dict[str, str]:
        """What the turn runs with, plus :data:`_TURN_ENV`, which nothing else outranks."""
        env = {**super()._environment(), **_TURN_ENV}
        config = self._agent.config
        if config.memory and config.memory_dir is not None:
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "0"
        return env

    def _launch_environment(self) -> dict[str, str]:
        """The engine always builds a full environment because we add _TURN_ENV."""
        environ = super()._environ()
        assert environ is not None  # noqa: S101
        return environ

    def _environ(self) -> dict[str, str]:
        """Set the switch in the launch environment the engine composed for this account."""
        environ = self._launch_environment()
        environ[_BACKGROUND] = self._switch
        return environ

    def _starts(self) -> Mapping[str, Any]:
        """What each process of it reaches beyond the session's permission.

        Hosts alone, for where the session has no network: those of the cloud its account is
        on, without which no turn is taken and which its owner cannot tell. By what the account
        says, or this process's own environment where it runs as none, and never by a variable
        of the flow's or a setting of the project's, neither of which is to open a host.
        """
        account = self._agent.provider
        signed = os.environ if account is None else account.env
        hosts = claude_clouds.hosts(signed)
        return {"needs": {"hosts": hosts}} if hosts else {}

    def _background_switch(self) -> str:
        """The engine applies account overrides to inherited variables before we decide."""
        value = self._launch_environment().get(_BACKGROUND, "")
        return value if value.lower() in _ENABLED else "1"

    def _check_version(self) -> None:
        """Probe through the same provider, home and target as the process we will start.

        A probe that fails as the launch itself would fails the turn that way, with its own
        output: a sandbox that cannot start is no unreadable version.
        """
        why = "could not read the Claude Code version"
        try:
            argv, environ, home = self._spawning(["claude", "--version"])
            try:
                probe = run(
                    argv,
                    env=environ,
                    cwd=self._workspace(),
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=True,
                    stdin=subprocess.DEVNULL,
                )
            finally:
                if home is not None:
                    home.drop()
        except subprocess.CalledProcessError as error:
            status, out, err = error.returncode, error.output, error.stderr
            if backends.trouble(self._agent.backend, err, out, status=status):
                raise Failed(status, ["claude", "--version"], out, err) from error
            said = " ".join(f"{err or ''} {out or ''}".split())[:200]
            why += f" (exit status {status}{': ' + said if said else ''})"
        except (subprocess.SubprocessError, UnicodeError) as error:
            why += f" ({type(error).__name__})"
        else:
            version = re.fullmatch(
                r"(\d{1,5})\.(\d{1,5})\.(\d{1,5})(?: \(Claude Code\))?",
                probe.stdout.strip(),
            )
            if version:
                if tuple(map(int, version.groups())) >= (2, 1, 339):
                    return
                why = f"Claude Code {'.'.join(version.groups())} is too old"
        raise Unrecoverable(
            1,
            ["claude", "--version"],
            "",
            f"{why}. For background tasks, use Claude Code 2.1.339 or later with a "
            "readable --version, or set CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1.",
        )

    def _surroundings(self) -> dict[str, str]:
        """The environment this session's processes start in, as far as a model is chosen by it.

        This process's own, less what the agent's provider hushes, and with what it sets.
        """
        hushed = self._agent.hushed()
        own = dict(super()._environment())
        around = {
            name: value
            for name in _ROUTING
            if name not in hushed and (value := os.environ.get(name))
        }
        return around | {name: own[name] for name in _ROUTING if name in own}

    def _runs_on(self, around: Mapping[str, str]) -> str:
        """The model the turn runs on: the agent's, or the one its environment names.

        An alias is the model the environment points it at, where it points it anywhere.
        """
        model = self._agent.config.model or around.get("ANTHROPIC_MODEL", "")
        if (family := _ALIASED.get(model.lower().removesuffix("[1m]"))) is not None:
            model = around.get(f"ANTHROPIC_DEFAULT_{family}_MODEL") or model
        return model

    def _aliased(self) -> dict[str, str]:
        """Every other choice of model Claude makes, made the agent's, where it is not Anthropic's.

        An agent on another vendor's model, behind an endpoint speaking Anthropic's protocol,
        is still a Claude Code whose subagents ask for `sonnet` and `haiku`, and whose small
        requests go to `haiku` -- which Claude Code turns into models of Anthropic's, and which
        an endpoint serving several vendors answers. The turn then runs partly on a model
        nobody chose, at its price, and an experiment comparing models compares a mix. Pointed
        at the agent's model (:func:`_pinned`), every request of the turn is one the flow
        asked for.

        Only where the turn goes to such an endpoint, since Anthropic and the clouds serve
        nothing but Anthropic's models; and only where the model the turn runs on -- the one
        an alias stands for in the turn's environment, or the one that environment names where
        the agent names none -- is not one of Anthropic's, whose families are Claude Code's own
        choices working as made. What the turn's environment says itself is left standing: an
        account that points a family elsewhere, or names its subagents' model, has chosen --
        and one that names it by a family's alias has chosen that family as Claude Code makes
        it, which is left unpointed.

        And only for a `claude` started here, whose environment is this process's: one on
        another machine starts in that machine's, which may choose models of its own that
        settings said here would outrank.

        Returns:
          The variables to set, or nothing.
        """
        if not is_here(self._agent):
            return {}
        around = self._surroundings()
        if not around.get("ANTHROPIC_BASE_URL") or any(
            _on(around.get(one)) for one in _CLOUDS
        ):
            return {}
        model = self._runs_on(around)
        if anthropic(model):
            return {}
        # What the turn's environment says of one stands, and is said here too, where the
        # person's own settings cannot move it from under the rest.
        pinned = {
            name: around.get(name) or value for name, value in _pinned(model).items()
        }
        pinned["ANTHROPIC_SMALL_FAST_MODEL"] = (
            around.get("ANTHROPIC_SMALL_FAST_MODEL")
            or pinned["ANTHROPIC_DEFAULT_HAIKU_MODEL"]
        )
        chosen = around.get("CLAUDE_CODE_SUBAGENT_MODEL", "")
        if chosen and not around.get("CLAUDE_CODE_SUBAGENT_MODEL_FORCE"):
            # The subagents' model is the account's, and so is whether it holds them.
            pinned.pop("CLAUDE_CODE_SUBAGENT_MODEL_FORCE")
        if (family := _ALIASED.get(chosen.lower().removesuffix("[1m]"))) is not None:
            named = f"ANTHROPIC_DEFAULT_{family}_MODEL"
            if not around.get(named):
                pinned.pop(named, None)
        return pinned

    def _asking(self, moment: Moment) -> bool:
        """Whether the Claude now running this conversation was given a table of its own.

        What the process was told rather than what is hung now: `--settings` is read when
        Claude starts, so a hook hung after that is one this process will never stop to ask
        about, and the moment has to go on being read off this turn's own stream until the
        turn after has started a Claude that was told.

        Args:
          moment: The moment.

        Returns:
          True where this process asks about it and waits to be told.
        """
        if self._served:
            return moment is Moment.PRE_TOOL_USE and self._agent.hooks.hooked(moment)
        return bool(self._gated) and super()._asking(moment)

    def _hooking(self) -> bool:
        """Whether a Claude started now would be given a hook table of its own.

        Returns:
          True where something is hung on the one moment a table is for (a turn anchored to
          another machine is refused one, :meth:`_settings`). Asked as a question of its own
          because two places need the same answer: the line that builds the settings, and the
          one that says whether the process now up was built under a different one.
        """
        return self._agent.hooks.hooked(Moment.PRE_TOOL_USE)

    def _configured(self) -> tuple[tuple[str, ...], bool, bool, bool | None, bool]:
        """What of the config a Claude started now would be built with and cannot be told.

        Claude's own tool rules -- the allow rules, the web tools withheld, and the grant its
        fence holds it to -- whether it says a reach as it happens, and whether a fenced agent
        asks, which is the mode it starts at,
        are arguments of the process, the way the effort is: read when it starts and held for
        its life. So they are read here, once, and compared against what the process up was
        built with.

        Returns:
          The allow rules, whether the fragments were asked for, whether the web tools are
          withheld, the grant and whether a fenced agent asks, as one value to compare.
        """
        config = self._agent.config
        return (
            tuple(getattr(config, "allowed_tools", ())),
            bool(getattr(config, "partial_messages", True)),
            self._offline(),
            self._grant(),
            self._asks(),
        )

    def _grant(self) -> bool | None:
        """What the session's permission lets a Claude started now write.

        Returns:
          None for an agent driven by hand, which has no permission and is told nothing; else
          whether that writes anywhere, by its rules alone: what its fence has besides is the
          CLI's own state, which every one of them grants.
        """
        permit = self._agent.permit
        return None if permit is None else writes(permit)

    def _offline(self) -> bool:
        """Whether a Claude started now is to be refused the web.

        Returns:
          True where the flow said no to web search, or its permission cuts the network: see
          :data:`_WEB_TOOLS`.
        """
        return self._agent.config.web_search is False or not is_online(
            self._agent.permit
        )

    def _canonical(self, model: str) -> str:
        """The name a model is counted under: the turn's own, for a gateway's name for it.

        An endpoint routing the turn's model may name it without the route the agent names it
        by -- `deepseek-v4-pro` for `hosting/deepseek-v4-pro` -- which is one model
        (:meth:`_runs_on`).
        """
        bound = self._runs_on(self._surroundings())
        if "/" in bound and "/" not in model and bound.rsplit("/", 1)[1] == model:
            return bound
        return model

    def _asks(self) -> bool:
        """Whether a fenced agent is to ask before every tool that would change something.

        Returns:
          What the config says, and where it says nothing, whether a hook is hung on
          `PERMISSION_REQUEST`: a flow says, since it hangs one of its own on every agent it
          drives and answers through it only while the flow's own is hung.
        """
        said: bool | None = getattr(self._agent.config, "asks", None)
        if said is not None:
            return said
        return self._agent.hooks.hooked(Moment.PERMISSION_REQUEST)

    def _policy(self) -> dict[str, str]:
        """What this machine's managed settings forbid a Claude started now, as :func:`managed`.

        Read off the files Claude itself reads them from, before it is started, rather than
        found out by starting one: a launch the settings forbid is then never made. Nothing
        for work on another machine, whose Claude runs under that machine's settings -- what
        that one refuses is still found out as it refuses it.

        Returns:
          Each setting forbidding something, against the file that says so.
        """
        if self._agent.works_afar:
            return {}
        return managed(self._home())

    def _home(self) -> Path:
        """Claude's own home for the account, which the virtual home a Claude starts in copies.

        By Claude's own rule (:meth:`~hmz.harnessdrivers.Profile.directory`), read off the
        environment a Claude started now is composed with before its home is moved: an account
        may give it a `HOME` of its own, and that is where its home is.

        Returns:
          Where the account's `CLAUDE_CONFIG_DIR` moves it, else `.claude` under its `HOME`:
          the account's own, never the copy a process is given.
        """
        from .claude_profile import PROFILE

        return PROFILE.directory(self._environ())

    def _refuses(self) -> None:
        """Refuses a Claude the managed settings would leave unable to do what is asked of it.

        Raises:
          Unserved: If they drop the flow's own callbacks, which reach Claude only on an
            `--mcp-config`, or the allow rules an agent with no fence was given, which are the
            only grant such an agent has: started, it would run without either and say
            nothing of it.
        """
        offers = bool(self._agent.toolbox.names())
        bounds = self._grant() is None and bool(
            getattr(self._agent.config, "allowed_tools", ())
        )
        dropped = [
            f"{key} in {self._forbidding[key]} drops {what}"
            for key, what, needed in (
                ("disableSideloadFlags", "the flow's callbacks", offers),
                (MANAGED_MCP, "the flow's callbacks", offers),
                ("allowManagedPermissionRulesOnly", "allowed_tools", bounds),
            )
            if needed and key in self._forbidding
        ]
        if dropped:
            raise Unserved(
                "claude: this machine's managed settings forbid what this agent needs: "
                + "; ".join(dropped)
            )
