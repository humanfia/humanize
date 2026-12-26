"""Grok Build's harness driver: what `grok` is, and what drives it.

The profile is what everything outside the driver knows of the CLI -- its home, its logs, its
ladder, the ways an account of it is made. The agent and its sessions are :mod:`.agent`: a
`grok agent stdio` held open per conversation over the Agent Client Protocol, and a run of
`grok -p` for a turn only that command can take. Beyond those it can be asked which models
it runs, its session logs are read into a trace (:mod:`.reader`), a session a person had of it
in a workspace can be listed and carried on in a chat, its home stays on this machine when its
work is on another, and a flow's own tools are refused it under a fence that writes nothing.
"""

from __future__ import annotations

import json
import os
import urllib.parse
from typing import TYPE_CHECKING

from hmz.drivers._internal.model.accounts import Asked, Model, Way
from hmz.harnessdrivers import (
    Adoption,
    Flowing,
    Launcher,
    Listing,
    Mirroring,
    Profile,
    Sign,
)
from hmz.harnessdrivers.builtin.claude.claude_profile import CLAUDE_HOOK_HANDLER
from hmz.harnessdrivers.engine import mapping

from . import hosted, reader

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.harnessdrivers.engine import Fence, Session

    from .agent import GrokBuildAgent, GrokBuildAgentConfig

__all__ = ["PROFILE", "GrokDriver", "installed"]

#: What Grok Build calls its reasoning levels, hardest first, which is what it says when it
#: is given one it has not got: `unknown effort level; use one of: xhigh, high, medium, low`.
#: Written as it enumerates them rather than as the fuller ladders beside it: a rung it
#: refuses is a turn that never starts, and it refuses one before it does anything else.
_GROK = ("xhigh", "high", "medium", "low")

#: What Grok Build is, as everything outside its driver needs to know it.
PROFILE = Profile(
    name="grok",
    # Its project config's MCP servers and plugins, its hook files, and command and HTTP
    # hooks from the project's Claude settings.
    launchers=(
        Launcher(".grok/config.toml", ("mcp_servers.*.command", "plugins")),
        Launcher(".grok/hooks/"),
        Launcher(".claude/settings.json", (CLAUDE_HOOK_HANDLER,)),
        Launcher(".claude/settings.local.json", (CLAUDE_HOOK_HANDLER,)),
    ),
    # Its log is two hosts: the OIDC issuer a sign-in is refreshed at, and the chat proxy
    # every turn goes to. The API is the key way's.
    hosts=("cli-chat-proxy.grok.com", "auth.x.ai", "api.x.ai"),
    installs="npm i -g @xai-official/grok",
    # `--disable-web-search`, which Grok Build documents as `Disable web search and web
    # fetch tools` -- the one flag for the two tools that reach outside the workspace.
    # On the top-level command only,
    # so an agent told this is one whose every turn is a run of it.
    searches=True,
    # `--fork-session`, spelled and meant as Claude's is: resume, but under a new id.
    forks=True,
    # `grokbuild` among them because that is what the class driving it is called, and an
    # agent names its backend by its own class name.
    aliases=("grok", "grok-build", "grokbuild"),
    home_var="GROK_HOME",
    home_dir=".grok",
    # A directory per session, under one per directory the work was done in: the id names
    # the directory rather than a file, and `updates.jsonl` is the conversation itself --
    # the others beside it are the plan, the rewind points and what it was told. That is the
    # shell route's; the daemon route of 2.0.x (the `unified` channel) writes none of it, and
    # keeps a directory per session named by the id alone -- where it worked and when, the
    # store the conversation is in -- with the write-ahead log the daemon holds beside it
    # while the session is open, whose pages a copy of the store alone would be missing --
    # and what each turn cost (:mod:`.hosted`).
    logs=(
        "sessions/*/{ident}/updates.jsonl",
        "agent-host/sessions/{ident}/meta.json",
        "agent-host/sessions/{ident}/session.sqlite",
        "agent-host/sessions/{ident}/session.sqlite-wal",
        "agent-host/sessions/{ident}/usage.json",
    ),
    # grok 1.0.24, traced through a turn and another in the same session: a directory per
    # workspace per session, with the search index of them beside, and the registry of
    # the ones running -- its JSON, its lock and the temporary it is written through. And
    # 2.0.13 on its daemon route, traced the same way: everything that service keeps is
    # under `agent-host` -- its sessions, the store indexing them, their locks and their
    # projects' transcripts -- beside the `sessions` it still keeps a prompt history in. So
    # the whole of it is where a session is kept: a session directory moved without the
    # index the service looks it up in would be one a resume could not find.
    sessions=("sessions", "active_sessions.*", "agent-host"),
    # What it says when the model it was handed is not in the catalogue it is
    # holding -- which is not the same as the model not being the account's.
    # `grok models` with no account answers out of a list built into the
    # binary (`grok-4.6`, `grok-4.5`, the plain xAI names); the ids a gateway
    # account runs are fetched, and where that fetch does not land it falls
    # back to the built-in list and refuses everything else by this sentence.
    # So a run of one process per turn asks for that catalogue once a turn,
    # and the turn after the endpoint gets busy is refused a model the turn
    # before it ran on perfectly well -- seen across a matrix of twenty-three
    # cells on one account, where the first turn of each worked and the rest
    # did not.
    #
    # `throttled` rather than `unlisted` for that reason: what is wrong is the
    # fetch rather than the list, so waiting is what answers it, and walking
    # to another account after that is right either way. A model that really
    # is not the account's ends up here too, waits, and is refused again --
    # a minute spent finding out, with grok's own sentence still saying what
    # it said.
    signs=(Sign("throttled", r"couldn't set model.*unknown model id"),),
    counts=("cache_read", "cache_write", "input", "output"),
    efforts=_GROK,
    # Eight places, which is what `grok inspect` answers with: its own home and the
    # shared one under yours, both of the directories a project may keep them in, and
    # the two other harnesses' directories it reads for compatibility -- at both tiers,
    # and on by default, as its own `Harness Compatibility` says.
    skills=("skills/*/SKILL.md",),
    shared=(
        ".agents/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
        ".cursor/skills/*/SKILL.md",
    ),
    works=(
        ".grok/skills/*/SKILL.md",
        ".agents/skills/*/SKILL.md",
        ".claude/skills/*/SKILL.md",
        ".cursor/skills/*/SKILL.md",
    ),
    # What it is started with a copy of in a virtual home for each process
    # (:mod:`hmz.coganchor.homes`): `config.toml`, into which the `[model.*]` entry an
    # account behind a gateway is asked for by is written, and which goes with it.
    rewrites=("config.toml",),
    # And a flow's own skills go beside the user's, in that same home.
    lodges="skills",
    #
    # Two files: the accounts it has signed into, keyed by the way each was signed in, and
    # the tokens its MCP servers handed back, which are somebody else's and kept apart.
    creds=("auth.json", "mcp_credentials.json"),
    ambient=(
        "GROK_AUTH",
        "GROK_AUTH_PATH",
        "GROK_AUTH_PROVIDER_COMMAND",
        "GROK_CLI_CHAT_PROXY_BASE_URL",
        "GROK_CODE_XAI_API_KEY",
        "GROK_DEFAULT_MODEL",
        "GROK_MODELS_BASE_URL",
        "GROK_MODELS_LIST_URL",
        "GROK_OAUTH2_CLIENT_ID",
        "GROK_OAUTH2_ISSUER",
        "GROK_OIDC_CLIENT_ID",
        "GROK_OIDC_ISSUER",
        # And the rest of what 1.0.46 takes an account from. The overlay pair is a config
        # layer rather than a credential, but it carries `[models] extra_headers`, which is
        # every request's headers -- a token in one is an account like any other. The OIDC
        # pair narrow the sign-in the issuer and client id above start, and the label and
        # the lifetime belong to the provider command. The protocol the gateways ask about
        # is Humanize's own rather than Grok Build's, and is here so that one exported in a
        # shell is not read as the answer an account gave.
        "GROK_AUTH_PROVIDER_LABEL",
        "GROK_AUTH_TOKEN_TTL",
        "GROK_CONFIG",
        "GROK_CONFIG_PATH",
        "GROK_GATEWAY_API_BACKEND",
        "GROK_OIDC_AUDIENCE",
        "GROK_OIDC_SCOPES",
        "GROK_XAI_API_BASE_URL",
        "XAI_API_KEY",
    ),
    # The one a turn's requests go to, rather than `GROK_MODELS_BASE_URL`, which moves
    # only where the CLI looks up its own catalogue: a list from somewhere a turn does
    # not go is the same fresh-and-wrong answer as the CLI's own.
    endpoint="GROK_XAI_API_BASE_URL",
    ways=(
        Way(
            name="login",
            about="sign in to an xAI account, in a browser",
            argv=("grok", "login"),
        ),
        Way(
            name="device",
            about="the same, from a machine with no browser on it",
            argv=("grok", "login", "--device-auth"),
        ),
        Way(
            name="oidc",
            about="your own identity provider, for an organisation that signs in through one",
            # A login like the two above, through the issuer these name rather than xAI's:
            # 1.0.46 reads the pair as the way to sign in and nothing else, so an account
            # holding them and no token is a turn that says `Not signed in` and stops --
            # traced headless, where no sign-in is ever started on a turn's behalf.
            argv=("grok", "login"),
            asks=(
                Asked(env="GROK_OIDC_ISSUER", about="the issuer, as a URL"),
                Asked(env="GROK_OIDC_CLIENT_ID", about="the client id"),
            ),
        ),
        Way(
            name="provider-command",
            about="a command of your organisation's that prints a token",
            # Grok Build's external auth provider: a command run through `sh -c` whose
            # stdout is a bearer token, bare or as `{"access_token": ..., "expires_in":
            # ...}`, sent to xAI as a sign-in's would be. Kept, because the CLI runs it
            # again whenever the token nears its end or is refused -- with
            # `GROK_AUTH_EXPIRED=1` and stdin closed. And signed in with once here, because a
            # headless turn on 1.0.46 never runs it for a token it has not got yet -- it
            # says `Not signed in` -- while `grok login` under it runs it, says `Signed in`
            # and writes the token into `auth.json` as `"auth_mode": "external"`, which is
            # the file an account keeps.
            argv=("grok", "login"),
            asks=(
                Asked(
                    env="GROK_AUTH_PROVIDER_COMMAND",
                    about="the command, as a shell would run it",
                ),
            ),
        ),
        Way(
            name="key",
            about="an xAI API key, from the console",
            asks=(Asked(env="XAI_API_KEY", about="the API key", secret=True),),
        ),
        Way(
            name="openai-gateway",
            about="an endpoint speaking OpenAI's API -- a proxy, a router, another vendor",
            # Which of OpenAI's two APIs is asked rather than left to the CLI, because left
            # to it the answer is the model's name and not the endpoint's: under
            # `GROK_XAI_API_BASE_URL` alone, 1.0.46 posts a model it ships -- `grok-4.5` --
            # to `/responses` and any other id to `/chat/completions`, so one gateway was
            # spoken to in two protocols by which id a flow happened to name. The answer
            # is read by the driver, which says it to Grok Build the only way it can be
            # said -- an `api_backend` on a `[model.*]` entry of the CLI's own
            # `config.toml` (:mod:`.agent`) -- while the URL and the key
            # are what the CLI reads itself: the catalogue it fetches at `{url}/models`,
            # and the bearer every request carries.
            asks=(
                Asked(
                    env="GROK_XAI_API_BASE_URL",
                    about="where it is, as a URL: its models are listed at /models",
                ),
                Asked(env="XAI_API_KEY", about="the key it takes", secret=True),
                Asked(
                    env="GROK_GATEWAY_API_BACKEND",
                    about="the API it speaks: responses or chat_completions",
                    fixed="responses",
                ),
            ),
        ),
        Way(
            name="anthropic-gateway",
            about=(
                "an endpoint speaking Anthropic's Messages API -- a proxy, a router, "
                "another vendor"
            ),
            # The same two answers as the way above and the third one settled: `messages`
            # is the `api_backend` 1.0.46 speaks Anthropic's API in, at `{url}/messages`.
            # The key goes out as `x-api-key`, Anthropic's own header, beside the bearer --
            # said by the driver in the environment a turn runs under, and never in a file.
            asks=(
                Asked(
                    env="GROK_XAI_API_BASE_URL",
                    about="where it is, as a URL: its models are listed at /models",
                ),
                Asked(env="XAI_API_KEY", about="the key it takes", secret=True),
            ),
            sets=(("GROK_GATEWAY_API_BACKEND", "messages"),),
        ),
    ),
)


def _models(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Grok Build's catalogue, which it prints as a list with the default marked.

    A banner about how it is signed in, then the default, then one model a line behind a
    marker: a star for the one it would use and a dash for the rest. It fetches the live
    catalogue to answer, so what comes back is what this account may actually name.

    Args:
      profile: Grok Build's own.
      run: What puts the question.

    Returns:
      One per model it offers, at its own reasoning levels -- which it says of itself rather
      than of each model, so a level a model does not advertise is refused when it is asked
      for rather than left out here.
    """
    found: list[Model] = []
    for line in run(["models"]).splitlines():
        said = line.strip()
        # The lines about a model are the only marked ones; the banner and the default are
        # sentences, and a sentence is not a model.
        if not said.startswith(("* ", "- ")):
            continue
        name = said[2:].removesuffix(" (default)").strip()
        if name:
            found.append(Model(name, profile.efforts, profile.swarms))
    return found


def _within(path: Path) -> str:
    """The id of a session, which names the directory its log is in, on either route."""
    return path.parent.name


def _placed(home: Path, ident: str, log: Path) -> str:
    """Where a session worked, which its log does not say.

    On the shell route Grok Build keeps a directory per workspace, named after it
    percent-encoded, and a directory per session under that; so where a session worked is
    that name decoded, and nowhere else. On the daemon route the directory is named by the
    id alone, and its `meta.json` -- the log adoption reads -- says where.
    """
    del home, ident
    if log.name == "meta.json":
        try:
            said: object = json.loads(log.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return hosted.worked(mapping(said))
    return urllib.parse.unquote(log.parent.parent.name)


def _unoffered(fence: Fence | None) -> str | None:
    """Why a turn under a fence may not be offered the flow's own tools, or None where it may.

    Grok Build takes the flow's tools only over the conversation it holds open, and holds
    open only a fence that writes somewhere: one that writes nothing is an allowlist of tools,
    which only `grok -p` carries, and `grok -p` takes no MCP server. Refused before the turn,
    so that whether the flow's tools reach grok turns on the fence alone.
    """
    if fence is not None and not fence.writes:
        return "a turn whose fence writes nothing cannot be offered the flow's own callbacks"
    return None


class GrokDriver:
    """The harness driver its `hmz.toml` names: Grok Build, and every capability it has."""

    profile = PROFILE

    @property
    def agent(self) -> type[GrokBuildAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .agent import GrokBuildAgent

        return GrokBuildAgent

    @property
    def config(self) -> type[GrokBuildAgentConfig]:
        """What that is built from."""
        from .agent import GrokBuildAgentConfig

        return GrokBuildAgentConfig

    def listing(self) -> Listing:
        """How Grok Build is asked which models it runs: `grok models`."""
        return Listing(read=_models)

    def collect(
        self,
        home: Path,
        workspace: Path | None,
        sessions: tuple[str, ...] | None,
        window: tuple[float, float],
    ) -> list[Session]:
        """The sessions asked for, read off its home (:func:`.reader.collect`)."""
        return reader.collect(home, workspace, sessions, window)

    def adoption(self) -> Adoption:
        """Where it keeps a person's sessions: a log per session, under the workspace's own.

        The workspace is its directory's name URL-quoted whole, which is what `{quoted}`
        is; and a session of it is carried on in a chat from a copy of its files. The
        daemon route's are found by their `meta.json` instead, which names the workspace.
        """
        return Adoption(
            logs=(
                "sessions/{quoted}/*/updates.jsonl",
                f"{hosted.SESSIONS}/*/meta.json",
            ),
            ident=_within,
            placed=_placed,
            carried=True,
        )

    def mirroring(self) -> Mirroring:
        """Its home, which stays on this machine when its work is on another.

        And what of it is the CLI itself rather than its state (:func:`installed`).
        """
        return Mirroring(state_paths=("~/.grok",), programs=installed)

    def flowing(self) -> Flowing:
        """A flow's own tools refused a turn under a fence that writes nothing."""
        return Flowing(unoffered=_unoffered)


#: What of Grok Build's home is Grok Build itself: the native binary its npm launcher re-runs,
#: and the builds its own installer downloads and links its commands to.
_INSTALLED = ("bin", "downloads")


def installed(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Where Grok Build keeps itself under its home, whichever program was started.

    Named whether or not it is there yet: its npm launcher fills `bin` on its first run.

    Args:
      program: The program started: its npm launcher, or a link into its home.
      shebang: The command its `#!` line names.

    Returns:
      Both directories, under `~/.grok` and under the home `GROK_HOME` names instead.
    """
    del program, shebang
    homes = (os.path.expanduser(f"~/{PROFILE.home_dir}"), str(PROFILE.directory()))  # noqa: PTH111
    return [
        os.path.join(home, one)  # noqa: PTH118
        for home in dict.fromkeys(homes)
        for one in _INSTALLED
    ]
