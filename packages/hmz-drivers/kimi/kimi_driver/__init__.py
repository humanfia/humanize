"""Kimi Code's harness driver: what the CLI is, what drives it, and what else hmz asks of it.

:class:`KimiDriver` is the object the package's `hmz.toml` names. Its profile is
:data:`PROFILE`; its agent is
:class:`~.kimi_agent.KimiCodeCLIAgent`, built from
:class:`~.kimi_agent.KimiCodeCLIAgentConfig`. And it has a
capability for everything else Humanize does with it: its models are asked of
`kimi provider list --json`; its wire logs are read into a trace
(:mod:`.kimi_traces`); its own sessions are listed for a chat to
read; a run's spending is read off the usage each agent of a session records in its wire log;
its state stays on this machine when its work is elsewhere; a flow's session starts it at
`yolo` while a hook only asking reaches is hung; and it needs the websocket client its app
server's notifications ride on, which is a package of this Python.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from hmz.harnessdrivers import (
    Adoption,
    Flowing,
    Installing,
    Launcher,
    Listing,
    Mirroring,
    Profile,
    Tallying,
)
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.ways import Asked, Way
from hmz.harnessdrivers.engine import Model, loaded, mapping, rungs

from . import kimi_traces

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.harnessdrivers.engine import AgentConfig, Session

    from .kimi_agent import KimiCodeCLIAgent, KimiCodeCLIAgentConfig

__all__ = ["PROFILE", "KimiDriver"]

#: What Kimi Code calls its thinking levels. It says which its models take too, and they
#: differ: this is the ladder, not a promise that every model has every rung.
_KIMI = ("max", "high", "medium", "low")

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (Launcher(".kimi-code/mcp.json", ("mcpServers.*.command",)),)

#: What Kimi Code is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="kimi",
    # Its project's MCP servers, its own and a `.mcp.json`; its hooks and its status line
    # are its user's alone.
    launchers=beside(
        _APART,
        (
            Launcher(".kimi-code/mcp.json", ("mcpServers.*.command",)),
            Launcher(".mcp.json", ("mcpServers.*.command",)),
        ),
    ),
    # Two regions, each an OAuth host and a coding API -- `.com` mainland, `.ai` global --
    # and the Moonshot platform's own two for a key.
    hosts=(
        "api.kimi.com",
        "auth.kimi.com",
        "api.kimi.ai",
        "auth.kimi.ai",
        "api.moonshot.ai",
        "api.moonshot.cn",
    ),
    # One daemon per agent serves every conversation with it, as Codex's app server does.
    # That daemon is `kimi web` -- Kimi Code 2.7.0 or later, which speaks the Kimi Agent
    # Protocol 1.x -- and not `kimi -p --output-format stream-json`: the prompt mode has no
    # route into a turn already running, no session profile to put a rung, a thinking level
    # or a swarm width in, and no question an unattended flow can answer. `kimi web` is where
    # a session is a thing.
    shares=True,
    # `disabled_tools`, which the daemon's prompt body takes and which names `WebSearch`
    # and `FetchURL` -- the two tools it reaches the web with, in 2.9.1 as in 0.42.0. A
    # deny-list rather than a word to the model: the session's tool policy is what filters
    # the tool list a request carries, so a withheld tool is not in the request at all, and
    # the executor refuses one reached for anyway. Said in both directions, because the list
    # is session state written to disk and a forked session would otherwise inherit a deny.
    searches=True,
    installs="npm i -g @moonshot-ai/kimi-code",
    # Installed as a Node script with a `node` shebang, so the runtime it starts on is one
    # `NODE_OPTIONS` is read by -- the daemon included, which is what a turn of it runs in.
    preloads="NODE_OPTIONS",
    aliases=("kimi", "kimi-code"),
    # `kimi fork`, which cuts a second session from one already on disk. The command
    # rather than its daemon's route for the same thing: that one is dispatched to a
    # manager knowing none of the workspaces its sessions are in, and refuses them all.
    forks=True,
    home_var="KIMI_CODE_HOME",
    home_dir=".kimi-code",
    # The wire log each agent of a session writes, which records what every request it made
    # cost (`usage.record`). 2.x writes no per-session server events any more.
    logs=("sessions/*/{ident}/agents/*/wire.jsonl",),
    # `kimi web`, traced through a turn, another and a `kimi fork`: the sessions, a
    # directory per workspace, the index of them and the table of those workspaces, the
    # events a 0.x server logged per session (which 2.x no longer writes), the search index,
    # and what it checkpoints per session. The registry of running servers is the process's
    # and stays where it is.
    sessions=(
        "sessions",
        "session_index.jsonl",
        "workspaces.json",
        "server/events",
        "search-index",
        "file-history",
    ),
    efforts=_KIMI,
    # Every model Kimi runs takes a turn as a fleet as well as as one agent: `swarmmax`
    # and `max` are the same thinking at two widths.
    swarms=True,
    # Kimi Code discovers both its own and the shared skill directories without a command
    # line flag, including for sessions served by `kimi web`. A flow's own go into its
    # own, in the virtual home its daemon is started in, beside links to the user's.
    skills=("skills/*/SKILL.md",),
    shared=(".agents/skills/*/SKILL.md",),
    works=(".kimi-code/skills/*/SKILL.md", ".agents/skills/*/SKILL.md"),
    lodges="skills",
    #
    # A directory apiece: kimi keeps one file per endpoint it has signed into, named
    # after that endpoint, and a lock beside it that two of its processes rotate a
    # refresh token under. Both move together or a provider would refresh into the
    # other one's token.
    creds=("credentials", "oauth"),
    # Every variable 2.1.1 builds an account out of beside the ones the ways below ask for:
    # its own service's key and endpoints, and the rest of the `KIMI_MODEL_*` family, which
    # shape the provider and model the gateway ways make -- a context size, a reasoning key
    # or a temperature left in a shell profile would be laid over somebody's gateway as if
    # its account had said so. Not the vendors' own names -- `OPENAI_API_KEY`,
    # `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY` and their base URLs -- although it does read
    # them: only for a `[providers.*]` table of that vendor's type that names no key of its
    # own, never as an account by themselves. Listed here they would also say an Anthropic
    # key made for Claude is an account kimi could run as, which it is not.
    ambient=(
        "KIMI_API_KEY",
        "KIMI_BASE_URL",
        "KIMI_CODE_BASE_URL",
        "KIMI_CODE_CUSTOM_HEADERS",
        "KIMI_CODE_OAUTH_HOST",
        "KIMI_MODEL_ADAPTIVE_THINKING",
        "KIMI_MODEL_CAPABILITIES",
        "KIMI_MODEL_DISPLAY_NAME",
        "KIMI_MODEL_MAX_COMPLETION_TOKENS",
        "KIMI_MODEL_MAX_CONTEXT_SIZE",
        "KIMI_MODEL_MAX_OUTPUT_SIZE",
        "KIMI_MODEL_MAX_TOKENS",
        "KIMI_MODEL_REASONING_KEY",
        "KIMI_MODEL_TEMPERATURE",
        "KIMI_MODEL_THINKING_EFFORT",
        "KIMI_MODEL_THINKING_KEEP",
        "KIMI_MODEL_TOP_P",
        "KIMI_OAUTH_HOST",
        "KIMI_REGISTRY_API_KEY",
    ),
    # The endpoint every way but the login asks for, rather than either of the two that
    # move Kimi's own service: each of those ways builds a provider out of it in memory
    # and makes it the default, so it is where the turns of such an account go.
    endpoint="KIMI_MODEL_BASE_URL",
    # Every way but the login is the one provider 2.1.1 builds out of `KIMI_MODEL_*` in
    # memory and makes the default, so nothing is written to the `config.toml` of the home
    # every account shares. What tells them apart is `KIMI_MODEL_PROVIDER_TYPE`: its env
    # loader validates the variable as any string and hands it to the same factory a
    # `[providers.*]` table goes through, so every type that table takes is one this
    # variable takes too -- and each was run here against a recording endpoint, landing
    # at `/chat/completions`, `/responses`, `/v1/messages` and Gemini's
    # `:streamGenerateContent` with the key the account was made with. All but Vertex:
    # `vertexai` refuses a model that does not name its wire protocol, and that is said
    # only in a `[models.*]` table, which no variable reaches.
    ways=(
        Way(
            name="login",
            about="sign in to a Kimi account, by the code it prints",
            # `--region` said rather than left to the CLI, whose bare login picks one off
            # whatever the home already holds and otherwise lands on mainland China.
            argv=("kimi", "login", "--region", "{KIMI_REGION}"),
            asks=(
                Asked(
                    env="KIMI_REGION",
                    about="which Kimi: global (kimi.ai) or mainland-cn (kimi.com)",
                    keep=False,
                    fixed="global",
                ),
            ),
        ),
        Way(
            name="kimi-key",
            about=(
                "a Moonshot platform key, or a Kimi for Coding one at "
                "https://api.kimi.com/coding/v1"
            ),
            asks=(
                Asked(env="KIMI_MODEL_API_KEY", about="the API key", secret=True),
                Asked(
                    env="KIMI_MODEL_BASE_URL",
                    about="where it is, as a URL",
                    fixed="https://api.moonshot.ai/v1",
                ),
                Asked(env="KIMI_MODEL_NAME", about="the model to run, as it names it"),
            ),
            sets=(("KIMI_MODEL_PROVIDER_TYPE", "kimi"),),
        ),
        Way(
            name="openai-gateway",
            about="an endpoint speaking OpenAI's API -- a proxy, a router, another vendor",
            asks=(
                Asked(env="KIMI_MODEL_BASE_URL", about="where it is, as a URL"),
                Asked(env="KIMI_MODEL_API_KEY", about="the key it takes", secret=True),
                Asked(
                    env="KIMI_MODEL_NAME",
                    about="the model to run, as the endpoint names it",
                ),
                # A question rather than two ways: the one endpoint usually serves both,
                # and which of them a turn goes to is the provider type itself.
                Asked(
                    env="KIMI_MODEL_PROVIDER_TYPE",
                    about=(
                        "which of its APIs: openai (Chat Completions) or "
                        "openai_responses (Responses)"
                    ),
                    fixed="openai",
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about=(
                "an endpoint speaking Anthropic's Messages API -- "
                "a proxy, a router, another vendor"
            ),
            asks=(
                Asked(env="KIMI_MODEL_BASE_URL", about="where it is, as a URL"),
                Asked(env="KIMI_MODEL_API_KEY", about="the key it takes", secret=True),
                Asked(
                    env="KIMI_MODEL_NAME",
                    about="the model to run, as the endpoint names it",
                ),
            ),
            sets=(("KIMI_MODEL_PROVIDER_TYPE", "anthropic"),),
        ),
        Way(
            name="gemini-gateway",
            about="an endpoint speaking Gemini's API -- a proxy, a router, another vendor",
            # Its root, which the Gemini SDK puts `/v1beta/models/...` under itself.
            asks=(
                Asked(env="KIMI_MODEL_BASE_URL", about="where it is, as a URL"),
                Asked(env="KIMI_MODEL_API_KEY", about="the key it takes", secret=True),
                Asked(
                    env="KIMI_MODEL_NAME",
                    about="the model to run, as the endpoint names it",
                ),
            ),
            sets=(("KIMI_MODEL_PROVIDER_TYPE", "google-genai"),),
        ),
    ),
)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Kimi Code's models, which are the ones its providers between them front.

    Args:
      profile: Kimi Code's own.
      run: What puts the question.

    Returns:
      One per model it is configured for, at the efforts it said each takes.

    Raises:
      ValueError: If what it dumped cannot be read.
    """
    said = loaded(run(["provider", "list", "--json"]))
    return [
        Model(
            str(name),
            rungs(profile, cast("dict[str, Any]", one).get("supportEfforts")),
            profile.swarms,
        )
        for name, one in cast("dict[str, Any]", said.get("models") or {}).items()
    ]


#: What Kimi Code's wire log calls each kind of token, as `(kind, field)` pairs: the kinds
#: named as every harness's are counted, so that the prices, which are per kind, go against
#: them. `inputOther` is the input no cache served, so the four add up to the whole request.
_KINDS: Final = (
    ("input", "inputOther"),
    ("output", "output"),
    ("cache_read", "inputCacheRead"),
    ("cache_write", "inputCacheCreation"),
)

#: Past this, a time a log wrote down as a number is in milliseconds rather than seconds:
#: a hundred billion seconds is three thousand years off, and as many milliseconds 1973.
_MILLISECONDS = 1e11


def _spent(row: dict[str, Any]) -> tuple[str | None, int, dict[str, float], str | None]:
    """What one row of its log says was spent: a `usage.record` is one request's usage.

    Every request an agent makes is recorded once, in that agent's own wire log, whatever it
    was for -- a turn's step, a compaction, a title -- so these rows add up to the session's
    bill. The step ends written beside them carry the same usage again, nested in their loop
    event, and are not counted.

    Args:
      row: The row, as read.

    Returns:
      No model, which is left to whoever asked; the tokens the step cost, nought for a row
      that is no step; those tokens kind by kind, holding only the kinds the row reported;
      and no name for the request, each row being one of its own.
    """
    said = row.get("usage") if row.get("type") == "usage.record" else None
    usage = mapping(said)
    broken = {
        kind: float(usage.get(named) or 0) for kind, named in _KINDS if usage.get(named)
    }
    return None, int(sum(broken.values())), broken, None


def _moment(said: object) -> float | None:
    """A time a log wrote down, in seconds since the epoch, however that log spells it.

    Args:
      said: What the row says: an ISO 8601 string, or a count of milliseconds -- or of
        seconds, for a count too small to be milliseconds of any year a log was written in.

    Returns:
      The moment, or None for a row that says none or says it in a way not read here. A
      time that names no zone is read as UTC, which is what every one of these logs writes.
    """
    try:
        if isinstance(said, bool):
            return None
        if isinstance(said, int | float):
            return said / 1000 if said > _MILLISECONDS else float(said)
        if isinstance(said, str) and said:
            moment = datetime.fromisoformat(said)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            return moment.timestamp()
    except (ValueError, OverflowError, OSError):
        # A time nobody could have meant: the row is counted as one nobody can place, and
        # the thread reading the logs goes on reading them.
        return None
    return None


def _written(row: dict[str, Any]) -> float | None:
    """When one row of its log says its request came back, or None where it does not say."""
    return _moment(row.get("time"))


def _wired(path: Path) -> str:
    """The id of a Kimi Code session, which the directory its agents are in is named by."""
    return path.parents[2].name


#: How many sessions' states are remembered as they were last read.
_KEPT = 20_000

#: Each session's state as it was last read, by its path: when it was written and its size,
#: and where it says the session worked. A state that has not changed is not opened again.
_states: dict[Path, tuple[tuple[int, int], str]] = {}


def _stated(state: Path) -> str:
    """Where a Kimi Code session worked, as the state beside its agents says, or "".

    `cwd` in a 2.x state, `workDir` in one 0.x left behind.
    """
    try:
        held = mapping(json.loads(state.read_bytes()))
        said = held.get("cwd") or held.get("workDir")
    except (OSError, ValueError):
        return ""
    return said if isinstance(said, str) else ""


def _placed(under: Path, ident: str, log: Path) -> str:
    """Where a session worked, which its wire does not say and the state beside it does."""
    del under, ident
    state = log.parents[2] / "state.json"
    try:
        stat = state.stat()
    except OSError:
        return ""
    stamp = (stat.st_mtime_ns, stat.st_size)
    kept = _states.get(state)
    if kept is None or kept[0] != stamp:
        if len(_states) > _KEPT:
            _states.clear()
        kept = _states[state] = (stamp, _stated(state))
    return kept[1]


#: The hooks Kimi Code runs at `yolo` for, by their `HookKind` values: its approvals, and its
#: agent's questions.
_ASKS: Final = frozenset({"permission_request", "ask_user"})


def _configure(config: AgentConfig, hung: frozenset[str]) -> Mapping[str, Any]:
    """What a flow's session's config is changed by, for the hooks hung on its agent.

    Kimi's `auto` asks nothing and denies the agent's questions outright, so while a
    PERMISSION_REQUEST or an ASK_USER hook is hung it runs at `yolo`, which asks about what
    the CLI deems risky and is the mode where the agent may ask its user at all. Humanize
    answers every request yes unless the hook says no.

    Args:
      config: The session's config.
      hung: The hooks hung on its agent now, among those its start depends on.

    Returns:
      `asks`: True while a PERMISSION_REQUEST or an ASK_USER hook is hung. Nothing for a
      config that is not Kimi Code's own, which has no `asks` to set.
    """
    # By its field rather than its class: a config made before the driver was loaded afresh
    # is of the class it was then.
    if not hasattr(config, "asks"):
        return {}
    return {"asks": not _ASKS.isdisjoint(hung)}


class KimiDriver:
    """The harness driver its `hmz.toml` names: Kimi Code, and everything hmz asks of it."""

    profile = PROFILE

    @property
    def agent(self) -> type[KimiCodeCLIAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .kimi_agent import KimiCodeCLIAgent

        return KimiCodeCLIAgent

    @property
    def config(self) -> type[KimiCodeCLIAgentConfig]:
        """What that is built from."""
        from .kimi_agent import KimiCodeCLIAgentConfig

        return KimiCodeCLIAgentConfig

    def listing(self) -> Listing:
        """Asked of `kimi provider list --json`, which says the efforts each model takes."""
        return Listing(read=_models)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """The sessions and sub-agent wires asked for, read off its home."""
        return kimi_traces.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """A wire per agent of a session, of which the session's own is its `main` agent's.

        Where a session worked is said by the state beside its agents. None is carried on
        in a chat.
        """
        return Adoption(
            logs=("sessions/*/session_*/agents/main/wire.jsonl",),
            ident=_wired,
            placed=_placed,
        )

    def tallying(self) -> Tallying:
        """Read off the wire log each agent of a session writes, a request's usage a row."""
        return Tallying(kinds=_KINDS, spent=_spent, written=_written)

    def mirroring(self) -> Mirroring:
        """Its home, `~/.kimi-code`, and `~/.kimi`.

        And the CLI itself, which its own installer keeps in that home (:func:`_installed`).
        """
        return Mirroring(state_paths=("~/.kimi-code", "~/.kimi"), programs=_installed)

    def flowing(self) -> Flowing:
        """Started at `yolo` while a hook only asking reaches is hung."""
        return Flowing(configure=_configure)

    def installing(self) -> Installing:
        """The websocket client its app server's notifications ride on, beside its program."""
        return Installing(
            modules=("websockets",),
            missing="Kimi Code is installed, but the websockets package is not",
            requirement="'websockets>=17.4,<18'",
        )


def _installed(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Where Kimi Code's own installer puts `kimi`: `bin` under its home.

    Args:
      program: The program started, or "" for a Kimi Code not installed here.
      shebang: The command its `#!` line names, which says nothing here.

    Returns:
      The directory, beside the backup of the version before that the installer keeps, under
      `~/.kimi-code` and under the home `KIMI_CODE_HOME` names instead: where that installer
      made it, or, asked with no program, wherever it might have.
    """
    del shebang
    homes = (Path.home() / PROFILE.home_dir, PROFILE.directory())
    stores = [home / "bin" for home in dict.fromkeys(homes)]
    return [str(one) for one in stores if not program or one.is_dir()]
