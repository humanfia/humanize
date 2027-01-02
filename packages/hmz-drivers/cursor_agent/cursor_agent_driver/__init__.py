"""Cursor Agent, `cursor-agent`: Humanize's own harness driver of Cursor's command line.

The driver its `hmz.toml` names is :class:`CursorAgentDriver`: Cursor Agent's
:class:`~hmz.harnessdrivers.Profile` (:data:`PROFILE`), the agent driving it one
`cursor-agent --print` a turn (:mod:`.agent`), and the two capabilities it has. It can be asked
which models it runs (:mod:`.listing`), and it keeps state of its own that stays on this
machine when its work is elsewhere. It has no log a trace can read -- a chat is kept in its
agent store rather than as a file per session -- so it reads no traces, adopts no sessions and
tallies nothing as a run goes.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from hmz.harnessdrivers import Launcher, Listing, Mirroring, Profile, Sign
from hmz.harnessdrivers._shared import grokbuild
from hmz.harnessdrivers._shared.apart import beside
from hmz.harnessdrivers._shared.ways import Asked, Way

if TYPE_CHECKING:
    from .agent import CursorAgent, CursorAgentConfig

#: Where Grok Build keeps itself, which is where a `cursor-agent` it installed keeps its
#: sign-in, its sessions and the versions of its binary: Cursor became Grok Build on
#: 2026-11-30, and Grok Build's installer (2.0.9 on) and `cursor-agent update --channel grok`
#: leave `cursor-agent` a link into it (:func:`.agent.grok_backed`). Said where Grok
#: Build's own driver reads it too, rather than spelled again here.
_GROK_HOME = f"~/{grokbuild.HOME_DIR}"

#: What Cursor calls a reasoning effort, hardest first. Not a flag of its own, and -- on a
#: signed-in account -- not the bracket its `--help` still documents either: `cursor-agent
#: models` lists the rung as a suffix of the id, `gpt-5.2-low` beside `gpt-5.2`, and an
#: account asked for `gpt-5.2[effort=low]` answers `Cannot use this model` with that same
#: list. So these are the words its own ids are spelled with, read off the catalogue of a
#: live account on 2026-09-17: seven of them rather than three, `gpt-5.6-sol-none` through
#: `claude-opus-4-8-max`, with `muse-spark-1.3-minimal` under `low`.
#:
#: `extra-high` is the eighth and it is one model's spelling of `xhigh`: `gpt-5.5-extra-high`
#: is the only id on that account written that way. It is here because what this list is for
#: is telling a rung in an id from the rest of the id, and a rung nothing here knows the
#: spelling of is one that reads as `high` -- a model named one rung under what it runs.
#: Which rungs a given model actually has is the catalogue's to say and not this list's: the
#: ladder is the vocabulary, and :mod:`.listing` narrows it per model to the ids the account
#: was offered.
_LADDER = ("max", "xhigh", "extra-high", "high", "medium", "low", "minimal", "none")

#: What a gateway is asked for, in the words every harness says it in: one question, whoever is
#: dialling the endpoint.
_GATEWAY = (
    "an endpoint speaking this CLI's own protocol -- a proxy, a router, another vendor"
)

#: What of a project's a CLI run apart from its work is refused on. The rest of what it
#: reads counts for trust alone.
_APART = (
    Launcher(".cursor/hooks.json", ("hooks.*.*.command",)),
    Launcher(".cursor/mcp.json", ("mcpServers.*.command",)),
)

PROFILE = Profile(
    # Installed under two names, `agent` being the one its installer calls primary and
    # `cursor-agent` the one it has always also written. The second, because `agent` is a
    # name anything on a machine could have taken and this one has to be that CLI -- and
    # this name, because a backend here is called what it is installed as, so that `-a`
    # takes the word somebody would type at a shell to run the thing itself.
    name="cursor-agent",
    # Its hooks, its MCP servers and its plugins, which it shares with the editor.
    launchers=beside(
        _APART,
        (
            Launcher(".cursor/hooks.json"),
            Launcher(".cursor/mcp.json", ("mcpServers.*.command",)),
            Launcher(".cursor/settings.json", ("plugins",)),
        ),
    ),
    # `api2.cursor.sh` signs in and configures; the host a turn then goes to is one the
    # server names at run time, under `cursor.sh` rather than written in the bundle. And
    # Grok Build's own, for a `cursor-agent` that is Grok Build's: where its sign-in is
    # refreshed and its turns go.
    hosts=("*.cursor.sh", *grokbuild.HOSTS),
    installs="curl https://cursor.com/install -fsS | bash",
    # Its own command line has no way of taking a tool away: what an agent may reach for
    # is `~/.cursor/cli-config.json`, which is the person at this machine's file and not
    # one a driver writes. So web search is refused off here rather than said and ignored.
    searches=False,
    # `--resume` picks a chat back up under its own id and it has no second spelling:
    # a conversation of Cursor's is one conversation.
    forks=False,
    aliases=("cursor-agent", "cursor-cli"),
    # Its own variable, else the directory every program keeps its configuration in, else
    # `~/.cursor` -- which is what `config` below covers the middle of.
    home_var="CURSOR_CONFIG_DIR",
    home_dir=".cursor",
    # Its user-level MCP servers, copied rather than linked -- and only where the agent may
    # read them -- so that a turn offered the flow's own tools has them merged into a file
    # of the virtual home's (:mod:`.agent`), never into the user's.
    rewrites=("mcp.json",),
    # None to read: a chat is kept in the agent store rather than as a file per session,
    # so there is no trajectory here for a trace to gather.
    logs=(),
    # That store, a directory per chat, and the transcripts it writes beside each project
    # it trusts. The rest of a project's directory is not a session's: it is the trust
    # itself, and the socket its worker listens on.
    sessions=("chats", "projects/*/agent-transcripts"),
    efforts=_LADDER,
    # Both tiers, under the layout every one of these CLIs reads a skill in. It reads
    # several other CLIs' directories too, and those are theirs rather than this one's.
    skills=("skills/*/SKILL.md",),
    config=("cursor/skills/*/SKILL.md",),
    works=(".cursor/skills/*/SKILL.md",),
    # A flow's own go into the first, in the virtual home each turn is started in, beside
    # links to the user's.
    lodges="skills",
    # What a login leaves behind: the account it shows, in the settings file, and the
    # tokens, which are not under its home at all. `cursor-agent` puts `auth.json` under
    # the directory every program keeps its configuration in on Linux, and under
    # `~/.cursor` on macOS whatever `CURSOR_CONFIG_DIR` says -- both spelled here, since
    # a path nobody reads on this machine costs nothing to point somewhere else.
    #
    # A `cursor-agent` that is Grok Build's signs in -- with Cursor or with Grok -- into Grok
    # Build's home instead, under the names Grok Build keeps them by.
    creds=(
        "cli-config.json",
        "config/cursor/auth.json",
        "~/.cursor/auth.json",
        *(f"{_GROK_HOME}/{one}" for one in grokbuild.CREDS),
    ),
    # `CURSOR_LOCAL_AGENT_API_KEY` because the key its own local runtime is served under
    # is still a key, read whoever exported it: one left in a shell profile is the account
    # a turn under a provider would be answered as. Its endpoint and its authless switch
    # are deliberately not here. They say which runtime a turn is, not whose it is, and a
    # turn taken away from the endpoint it was pointed at is a turn somewhere else.
    ambient=(
        "CURSOR_API_BASE_URL",
        "CURSOR_API_ENDPOINT",
        "CURSOR_API_KEY",
        "CURSOR_API_URL",
        "CURSOR_AUTH_TOKEN",
        "CURSOR_LOCAL_AGENT_API_KEY",
        # And every variable Grok Build takes an account from, which a `cursor-agent` that is
        # Grok Build's takes one from too.
        *grokbuild.AMBIENT,
    ),
    # What Grok Build's `cursor-agent` says, before a turn reaches a model, of a rung the model
    # does not take: `unknown effort level 'max'; use one of: low, medium, high, xhigh`. Its
    # list names no rung per model, so this is where a rung it has not got is found out.
    signs=(Sign("unlisted", r"unknown effort level"),),
    ways=(
        Way(
            name="login",
            about="sign in to a Cursor account, in a browser",
            argv=("cursor-agent", "login"),
        ),
        Way(
            name="key",
            about="a Cursor API key, from the dashboard",
            asks=(Asked(env="CURSOR_API_KEY", about="the API key", secret=True),),
        ),
        # Named for the protocol it speaks, which is Cursor's own: `CURSOR_API_ENDPOINT`
        # stands in for `api2.cursor.sh`, the backend that signs a turn in and runs it,
        # and not for a model's API. So what answers there is a proxy in front of Cursor
        # rather than another vendor. Taking a turn to an endpoint speaking OpenAI's or
        # Anthropic's API is something its bundle has the flags for -- `--base-url`,
        # `--authless` -- and refuses outside an `agent-cli-local` build the installer
        # does not ship, with `--authless can only be used with agent-cli-local`: so no
        # third-party gateway is offered here, there being none it would answer through.
        Way(
            name="cursor-gateway",
            about=_GATEWAY,
            asks=(
                Asked(env="CURSOR_API_ENDPOINT", about="where it is, as a URL"),
                Asked(env="CURSOR_API_KEY", about="the key it takes", secret=True),
            ),
        ),
    ),
)

#: What of Cursor Agent stays on this machine when its work is on another. It keeps its
#: settings, its rules and its login under one directory, and the versions of the CLI itself
#: under another -- the second being where it re-execs from, so it stays on this machine like
#: every other agent's own program. And Grok Build's home, which is both of those for a
#: `cursor-agent` that is Grok Build's.
_STATE = ("~/.cursor", "~/.local/share/cursor-agent", _GROK_HOME)


def _installed(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Every version of the CLI it keeps, not only the one running, and Grok Build's own.

    Args:
      program: The program started, which is one of those versions or Grok Build's; or "" for
        a cursor-agent not installed here.
      shebang: The command its `#!` line names.

    Returns:
      The directory of its versions where it is, and where Grok Build keeps itself: where it
      is, or for a `cursor-agent` that is Grok Build's, whether or not it is there yet, as
      Grok Build's own driver says it; asked with no program, both wherever they might be.
    """
    from .agent import grok_backed

    versions = Path.home() / ".local" / "share" / "cursor-agent" / "versions"
    grok = grokbuild.installed(program, shebang)
    backed = grok_backed(program)
    return [
        *([str(versions)] if not program or versions.is_dir() else []),
        *(one for one in grok if not program or backed or Path(one).is_dir()),
    ]


class CursorAgentDriver:
    """The harness driver its `hmz.toml` names: the profile, the agent and its config."""

    profile = PROFILE

    @property
    def agent(self) -> type[CursorAgent]:
        """The class driving it, imported with the engine it is written on."""
        from .agent import CursorAgent

        return CursorAgent

    @property
    def config(self) -> type[CursorAgentConfig]:
        """What that is built from."""
        from .agent import CursorAgentConfig

        return CursorAgentConfig

    def listing(self) -> Listing:
        """How `cursor-agent` is asked which models it runs: `--list-models`, read."""
        from .listing import catalogue

        return Listing(read=catalogue)

    def mirroring(self) -> Mirroring:
        """Its state directories, which stay here when its work is elsewhere.

        And the versions of the CLI itself among them (:func:`_installed`).
        """
        return Mirroring(state_paths=_STATE, programs=_installed)
