"""Codex: every turn on the app server, which is the same binary its own client speaks to.

``codex exec`` runs a turn and stops, which leaves nowhere to put a later word: by the time
there is something to say to a turn, the process saying it has gone. ``codex app-server``
holds the thread instead, so a turn is a message on a conversation that is still running --
which is what ``turn/steer`` steers, and what ``thread/goal/set`` sets a goal on. Both are
features of the thread rather than flags of a command line, and neither is a word in a prompt.

Which is the answer to the question anyone reading this asks first: Codex's own headless mode
is ``codex exec``, and this drives ``codex app-server`` instead. Three things live on the app
server and on nothing else. A flow's own callbacks reach a turn as ``mcp_servers.humanize`` on
a server started for this agent, so a tool is offered without a line being written into the
person at this machine's ``config.toml``. A word typed at a turn already running is
``turn/steer`` on a thread that is still there, which a process that has already exited has no
answer to. And an approval is a request the server makes and waits on, which is the one gate
``Moment.PERMISSION_REQUEST`` can actually refuse something at -- Codex's hook table cannot
be reached headlessly at all, since a hook is untrusted until its hash is in that same
``config.toml`` and the flag that lifts it, ``--dangerously-bypass-hook-trust``, is on
``codex exec`` and not on ``codex app-server`` (checked against codex-cli 0.153.4). So the
transport is chosen for what it can be asked to do, not for what it is called; everything
this driver would have written on a ``codex exec`` command line is sent as a parameter of the
thread or the turn instead, where it belongs to this agent alone.

What this driver writes that a bare ``codex app-server`` would not, each reachable and each
declared so a flow can ask beforehand: ``-c web_search=`` in both directions, which
:attr:`hmz.coganchor.agents.config.AgentConfig.web_search` says and `search` names;
``--disable goals`` when :attr:`~hmz.coganchor.agents.config.AgentConfig.goals` is off, which
`pursue` and `goal` name; a ``serviceTier`` of ``priority`` when
:attr:`~hmz.coganchor.agents.config.AgentConfig.service_tier` is ``fast``, which `tier:fast`
names; and a sandbox and approval policy read off the grant
:attr:`~hmz.coganchor.agents.config.AgentConfig.fence` holds (:func:`sandboxing`):
`read-only` for a fence that writes nothing, `danger-full-access` for one that writes
somewhere, and approval `never` at both, the fence holding where the writes land. Two of those
have a third answer that is neither on nor off: a `web_search` nobody said writes no ``-c`` at
all, and an agent with no fence -- one driven by hand -- opens the thread with no sandbox and
no approval policy, which is this driver saying nothing, and the app server left wherever it
leaves itself. Codex's own settings that none of those already answer are
:class:`CodexAgentConfig`'s, and every one of them defaults to whatever the bare CLI does: an
install that sets nothing runs the command line Codex would have run for itself.

A fence (:attr:`~hmz.coganchor.agents.config.AgentConfig.fence`) is held from outside, all of
it, although Codex is the one CLI here with a sandbox that speaks of writable roots, read
restrictions and allowed domains. That sandbox is put around the commands the agent runs and
around nothing else: not around Codex's own process, which reaches `ab.chatgpt.com` beside
its model on every turn (seen refused by the fence's proxy on codex-cli 0.153.4, the turn
going on without it), and not around the MCP servers and hooks it starts -- Humanize's own
callbacks, and whatever the person at this machine's `config.toml` names -- which run as
Codex runs. A fence claimed natively would be one those reach straight past, so
:meth:`~hmz.coganchor.agents.AgentBase.natively` is left saying Codex enforces none of it. And
on a machine that lends no user namespace the claim would be empty besides: bubblewrap cannot
start there, and the Landlock backend 0.153.4 falls back to (:data:`_LANDLOCK`) holds nothing
but `read-only`. Unless the person at the machine names `codex` in `sandbox.native`: then
Codex's sandbox is told what it can say of the fence, turn by turn, and nothing is put around
Codex -- its commands held, and Codex itself, its MCP servers and its hooks not
(:meth:`CodexAgent.holds`), which the agent is told once. What the fence does lean on Codex
for is what no wall around a process can stop, being run by OpenAI rather than here: its web
search, and the ChatGPT apps an account has connected. A fence that cuts the network turns
both off, whatever `web_search` says -- ``-c web_search="disabled"``, which is the setting
that does, and ``--disable apps``. And at `read-only` a fence that grants it is not cut by
Codex instead: that sandbox cuts a command's
network with its writes, so a `read-only` turn whose fence grants the network is sent that
sandbox with the network left on (:data:`_REACHING`). On Linux and macOS a sandbox under a
fence held around Codex is left to that fence (:func:`_abroad`): Codex's own sandbox cannot
start inside it.

What the app server is started with -- the web search, the fence, the features, the overrides
-- it reads once, so an agent set up as something else there runs its next turn on a server
started again, as :meth:`CodexAgent._knowing` says.

A chat's native input (:mod:`hmz.coganchor.agents.native`) is the app server's too, which has
a call for most of what Codex's own prompt does with a line: a `$` skill and an `@` file go
into the turn as input items of their own, `!` is `thread/shellCommand`, and `/compact`,
`/review` and `/rename` are `thread/compact/start`, `review/start` and `thread/name/set`
(:meth:`CodexSession.natives`). What it has no call for is a dialog of Codex's interactive
interface, and is refused.
"""

# A session and the agent holding it are two halves of one object declared in one
# file, which is what the underscore keeps out of the package rather than out of them.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import dataclasses
import json
import os
import re
import sys
import threading
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from hmz.harnessdrivers.builtin.codex.server import (
    _KINDS,
    _AppServer,
    _Knows,
    _Running,
)
from hmz.harnessdrivers.builtin.codex.settings import (
    _DRAWN,
    _FULL,
    _LANDLOCK,
    _MEMORIES,
    _READING,
    _SANDBOXED,
    _landlocked,
    _offered,
    _starts,
    sandboxing,
    turning,
)
from hmz.harnessdrivers.engine import (
    EVERYWHERE,
    SUBAGENTS,
    AgentBase,
    AgentConfig,
    Event,
    Failed,
    Moment,
    NativeCommand,
    SessionBase,
    Unrecoverable,
    Usage,
    Watchdog,
    merged,
    merger,
    say,
    strict,
)

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )

    from pydantic import BaseModel

    from hmz.harnessdrivers.engine import Fence, Loaded, Virtual

#: `-c` keys this driver may take. They are process configuration of the app server, and
#: none of them is already a field of AgentConfig -- model, effort and the fence are asked
#: elsewhere, and a second place for them would be two answers.
#:
#: Both are still keys codex-cli 0.153.4 knows: `codex app-server --strict-config -c KEY=...`
#: answers `unknown configuration field` for one it does not, and answers nothing for these.
#: They stay the whole of the list because they are the whole of what `-c` is the right shape
#: for here -- a number a flow picks, with no name to check it against. Everything else 0.153.4
#: lets an app server be started with is a named thing rather than a free key, and a named
#: thing is a field of :class:`CodexAgentConfig`: a feature is `features`, and refusing a
#: setting this Codex has never heard of is `strict_config`. `-c features.<name>=` would reach
#: the first of those as a raw key, which is the same switch written where nothing can check
#: the name, so it is not admitted here.
_OVERRIDE_KEYS = frozenset({"model_context_window", "model_auto_compact_token_limit"})

#: How long a feature's name may be and what may be in it. Not a list of the features there
#: are: `codex features list` says a hundred and forty of them on 0.153.4 and says a different
#: hundred and forty on the next release -- one written down here would be a list that goes
#: stale into a flow refusing a switch the CLI in front of it has. So what is checked is that
#: the name is a name, and Codex is left to say whether it is one of its own.
_FEATURE_MAX_CHARS = 64

#: What a feature may not be about, each of them a question the flow has already been asked
#: somewhere else. Whether the agent may reach out of the machine is `web_search` and what it
#: may do at all is `fence`, both said where the flow declares the place an agent fills
#: -- and both of them tightened onto an agent handed down to a subflow, which a setting that
#: travelled beside them untouched would tighten around. A flow that declared no web and was
#: given an agent with a browser switched on is a setting that lies, which is the failure
#: declaring these beforehand exists to prevent.
#:
#: Matched as the start of a name rather than as a name, because Codex renames these between
#: releases: `web_search_cached` and `web_search_request` are deprecated on 0.153.4,
#: `standalone_web_search` is the one under development, and `search_tool` and `tool_search`
#: are already removed. A list of exact names would be one that lets the next spelling of the
#: same thing straight through.
_ANSWERED = ("browser_use", "computer_use", "standalone_web_search", "web_search")

#: The approval policies a config may put in place of the one its grant is told with, "" being
#: that one (:func:`sandboxing`).
_APPROVAL_POLICIES = ("", "untrusted", "on-failure", "on-request", "never")

#: What a thread is opened under in place of :data:`_WRITING` where Codex's own sandbox holds
#: the fence (:meth:`CodexAgent.holds`): that sandbox rather than none, which each turn then
#: says the whole of (:func:`_held`), and nothing asked. An approval granted is a command run
#: outside Codex's sandbox, and there nothing else is around it -- so such a thread is never
#: opened in a wider sandbox than this, and where requirements forbid `never` it asks and is
#: refused whatever would leave the sandbox (:meth:`CodexAgent.grants`).
_HOLDING = {"approvalPolicy": "never", "sandbox": "workspace-write"}

#: The feature that offers the agent the ChatGPT apps its account has connected, as tools
#: `chatgpt.com` serves and runs: a connector reaches whatever service it connects to from
#: OpenAI's side, where no fence around the CLI is. On by default on codex-cli 0.153.4, and
#: switched off for a fence that cuts the network, as the web search is.
_APPS = "apps"

#: The feature that has Codex take its proxy from the system's own settings -- on a Mac, the
#: network panel's -- rather than from `HTTPS_PROXY`. Under development and off by default on
#: codex-cli 0.154.0, but a `config.toml` may turn it on, and a Codex that has it on reaches
#: past the proxy a fence that cuts the network hands it in the environment: on 0.154.0 every
#: request of a turn so started went straight to `chatgpt.com`, was refused by the fence, and
#: was retried until the turn timed out. Switched off for such a fence, where this Codex has it
#: at all: one that does not know the name refuses to start (:func:`_offered`).
_SYSTEM_PROXY = "respect_system_proxy"

#: The feature that has Codex capture its shell's start-up state once per thread and source
#: it before every command, rather than start each one as a login shell. On by default on
#: codex-cli 0.153.4, which writes the capture into its own home and then checks it by running
#: `. <that file>` in a shell -- a command, which a supervised Codex runs on the target, where
#: its home is not. Every thread so started logged `Shell snapshot validation failed: ...: No
#: such file or directory` and went on as a login shell per command. So it is switched off for
#: a Codex whose commands land on another machine: each command is still a login shell on
#: that machine, which is the state a capture taken there would have restored.
_SHELL_SNAPSHOT = "shell_snapshot"

#: A turn's `sandboxPolicy` for a `read-only` sandbox whose fence grants the network: the
#: filesystem read-only, as the fence writes nothing, and the network the fence grants left to
#: the commands. `turn/start` takes it and keeps it for every turn after, and it is sent with each.
_REACHING = {"type": "readOnly", "networkAccess": True}

#: A turn's `sandboxPolicy` for a sandbox whose turns land on another machine, where the
#: fence holds what that sandbox would: Codex's own sandbox left out, and the model told the
#: commands it runs are held by one from outside. Codex wraps a sandboxed command in a helper
#: -- `bwrap`, or itself as `codex-linux-sandbox` -- and under an anchor that helper is a
#: command like any other, run on the target where it may not be installed, cannot start, and
#: would be handed this machine's paths besides: on codex-cli 0.153.4 every command of a
#: `read-only` thread under a supervised anchor answered `bwrap: setting up uid map:
#: Permission denied` and never ran. The anchor holds the fence on both machines instead
#: (:meth:`~hmz.coganchor.agents.AgentBase._abroad`), and :func:`_abroad` says where that holds
#: the sandbox -- and where a fence around Codex here does, Codex's own sandbox being one that
#: cannot start inside it. `networkAccess` is filled in from the fence.
_EXTERNAL = {"type": "externalSandbox"}

#: What the agent is noted to have been told where its own sandbox holds its fence, beside
#: the sandbox it has been told it runs below (:meth:`CodexAgent._stepped`).
_NATIVE = "sandbox.native"


def _abroad(config: AgentConfig, sandbox: object) -> bool:
    """Whether a sandbox a turn runs in is held by the fence rather than by Codex.

    Where the agent's turns land on another machine and its fence -- held there by the
    anchor, on both machines -- is at least as narrow as the sandbox: writing nothing at
    `read-only`, and nothing but the workdir at `workspace-write`. A fence wider than the
    sandbox, or none, leaves it to Codex's own, which is what it always was.

    And on Linux or a Mac wherever a fence is held around Codex here, in a sandbox, whatever
    its width: Codex's own sandbox cannot start inside it. On Linux Landlock forbids the
    mounts bubblewrap makes (`bwrap: Failed to make / slave: Operation not permitted`), and
    codex-cli 0.163.0 with :data:`_LANDLOCK` on panics with `filesystem-restricted execution
    requires bubblewrap`, so every command of a sandboxed turn failed. On a Mac the fence is
    Seatbelt, and Codex's own sandbox is Seatbelt too, which cannot be applied inside another
    -- on codex-cli 0.154.0 every command of a `read-only` thread inside a fence answered
    `sandbox-exec: sandbox_apply: Operation not permitted` and never ran. What is held there
    is the fence, which is the grant, its network included; a sandbox narrower than it --
    `workspace-write` that a Codex refusing `danger-full-access` stepped down to, under a
    fence that writes the home -- is not held beyond it.

    Args:
      config: What the agent runs at.
      sandbox: The sandbox a turn runs in, as the server may have stepped it down.

    Returns:
      True where the turn is to be told its commands are sandboxed from outside
      (:data:`_EXTERNAL`).
    """
    fence = config.fence
    if fence is None or fence.open or sandbox not in _SANDBOXED:
        return False
    if config.machine is None:
        return sys.platform in ("darwin", "linux")
    if not fence.drawn:
        return False
    if sandbox == _READING["sandbox"]:
        return not fence.writes
    return not fence.outward


def _held(fence: Fence, cwd: str) -> dict[str, Any]:
    """The `sandboxPolicy` a turn is sent where Codex's own sandbox holds its fence.

    Read-only where the fence does not let the directory it works in be written, the network
    as the fence has it; else `workspaceWrite`, whose roots are what the fence writes but for
    the devices and `/proc`, which a sandbox Codex makes already lets a command use, and
    which leaves out `/tmp` and `$TMPDIR` where the fence does. Reading is everything, which
    is all Codex's sandbox can say of it.

    Args:
      fence: The fence.
      cwd: Where the session works.

    Returns:
      The policy.
    """
    if not fence.allows(cwd, write=True):
        return {"type": "readOnly", "networkAccess": fence.online}
    tmpdir = os.environ.get("TMPDIR", "")
    return {
        "type": "workspaceWrite",
        "writableRoots": [
            one
            for one in fence.write
            if not any(
                one == at or one.startswith(f"{at}/") for at in ("/dev", "/proc")
            )
        ],
        "networkAccess": fence.online,
        "excludeSlashTmp": not fence.allows("/tmp", write=True),  # noqa: S108
        "excludeTmpdirEnvVar": not (
            tmpdir.startswith("/") and fence.allows(tmpdir, write=True)
        ),
    }


def _overrides(given: Sequence[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
    """The app-server `-c` pairs, or a reason they cannot be taken.

    Args:
      given: What was asked for, as ``(key, value)`` in the order it was written.

    Returns:
      The same pairs, stripped, in that order.

    Raises:
      ValueError: If a key is not one of :data:`_OVERRIDE_KEYS`, is repeated, is not a
        positive integer, or the compact limit is not below the context window.
    """
    held: list[tuple[str, str]] = []
    seen: set[str] = set()
    for key, value in given:
        name, said = key.strip(), value.strip()
        if name not in _OVERRIDE_KEYS:
            raise ValueError(
                f"{name} is not a Codex override; expected "
                f"{', '.join(sorted(_OVERRIDE_KEYS))}"
            )
        if name in seen:
            raise ValueError(f"{name} was given twice")
        if not said.isdigit() or int(said) < 1:
            raise ValueError(f"{name} must be a positive integer, not {value!r}")
        seen.add(name)
        held.append((name, said))
    window = next(
        (int(said) for name, said in held if name == "model_context_window"), None
    )
    compact = next(
        (int(said) for name, said in held if name == "model_auto_compact_token_limit"),
        None,
    )
    if window is not None and compact is not None and compact >= window:
        raise ValueError(
            "model_auto_compact_token_limit must be below model_context_window"
        )
    return tuple(held)


def _features(given: Sequence[tuple[str, bool]]) -> tuple[tuple[str, bool], ...]:
    """The app-server `--enable` and `--disable` names, or a reason they cannot be taken.

    Args:
      given: What was asked for, as ``(name, on)`` in the order it was written.

    Returns:
      The same pairs, stripped, in that order.

    Raises:
      ValueError: If a name is empty, too long, not a bare lower-case identifier, repeated,
        or one the flow has already been asked -- `goals`, which is
        :attr:`hmz.coganchor.agents.config.AgentConfig.goals`, or anything beginning with one
        of :data:`_ANSWERED`, which is what `web_search` and `fence` say.
    """
    held: list[tuple[str, bool]] = []
    seen: set[str] = set()
    for key, on in given:
        name = key.strip()
        if (
            not name
            or len(name) > _FEATURE_MAX_CHARS
            or not name.replace("_", "").isalnum()
            or name != name.lower()
        ):
            raise ValueError(
                f"{key!r} is not a Codex feature name; expected one of the names "
                "`codex features list` says, as lower-case words joined by underscores"
            )
        if name == "goals":
            raise ValueError(
                "goals is the flow's to say, as AgentConfig(goals=...) -- a second place "
                "for it would be two answers"
            )
        if name.startswith(_ANSWERED):
            raise ValueError(
                f"{name} is what the agent may reach for, which the flow says as "
                "AgentConfig(web_search=...) and AgentConfig(fence=...) where it "
                "declares the place -- a feature is not a second place for it"
            )
        if name in seen:
            raise ValueError(f"{name} was given twice")
        seen.add(name)
        held.append((name, on))
    return tuple(held)


@dataclass(frozen=True, kw_only=True)
class CodexAgentConfig(AgentConfig):
    """What Codex is configured with: the common model and effort, and its app server's own.

    Every field here defaults to whatever a bare `codex app-server` does, so an agent nobody
    configured runs the command line Codex would have run for itself. Each is this agent's
    rather than this machine's: two Codex agents of one flow may take different windows and
    different features, and neither writes the user's `config.toml`.

    Attributes:
      overrides: The `-c` keys Codex treats as process configuration and that
        :class:`AgentConfig` does not already name, as `(key, value)` -- which is
        :data:`_OVERRIDE_KEYS` and no more. Empty for the window and compaction limit Codex
        works out for the model itself.
      features: Codex's own feature flags, on or off by name, as `(name, on)`. These are
        `--enable` and `--disable`, which is what `codex features list` reports and what the
        CLI itself says `-c features.<name>=` means. Empty for the defaults that command
        prints, which is what a bare app server runs at. What is not sayable here is whatever
        the flow has already been asked: `goals` is
        :attr:`~hmz.coganchor.agents.config.AgentConfig.goals`, and the browser, the computer
        and the web families are
        :attr:`~hmz.coganchor.agents.config.AgentConfig.web_search` and
        :attr:`~hmz.coganchor.agents.config.AgentConfig.fence` -- see :data:`_ANSWERED`.
      approvals: Codex's own approval policy, in place of the `never` the fence is told with
        (:func:`sandboxing`), or "" for that. Asked for by a caller that wants every command
        put to it first while the sandbox stays where the fence puts it -- `untrusted` under a fence
        that writes somewhere is full access with nothing but a known-safe read run unasked,
        and every request answered by this client, which grants it unless a hook hung on
        `PERMISSION_REQUEST` refuses. A policy said here is kept on an installation that
        refuses `danger-full-access`, in the sandbox it is stepped down to -- but for `never`,
        which is read as "" there and everywhere; an agent with no fence is told nothing,
        this included.
      unsandboxed: The `cli`-mode tools (:meth:`~hmz.coganchor.agents.SessionBase.shelves`)
        Codex runs outside its own sandbox, each by an execpolicy rule in the virtual home
        (:func:`_ruled`). Codex's `read-only` sandbox refuses the socket a `cli`-mode tool
        reaches this process on, so one that must run there is named here; every other
        command stays in the sandbox, network and all. A name is ruled only while the agent
        shelves a command line of that name, so it never lets out a program of the machine's.
      strict_config: Whether the app server refuses a setting it does not recognise rather
        than passing over it -- `--strict-config`. False, as Codex's own default is. A flow
        that turns it on finds out at the first turn that a key it names has been renamed by
        a newer Codex, rather than finding out from an agent quietly not doing the thing; the
        cost is that it also refuses the person at this machine's `config.toml` over a key
        *they* have left behind, which is why it is theirs to ask for rather than ours to
        assume.

    Two things a reader will look for and not find, because codex-cli 0.153.4 does not put
    them on this subcommand at all: `-p/--profile`, which layers `$CODEX_HOME/<name>.config.toml`,
    and `--add-dir`, which widens the workspace. Both are on `codex` and on `codex exec`, and
    `codex app-server` answers `error: unexpected argument` to either. A profile has no
    equivalent here -- `-c profile=` is the older table in `config.toml` rather than the file
    `-p` layers -- and the extra writable directory Codex does have on the app server is a
    field of a turn's `sandboxPolicy` rather than of a server, which is a larger thing than a
    flag and not one anything here has asked for yet.
    """

    #: `overrides` and nothing else. Both keys :data:`_OVERRIDE_KEYS` admits are measurements
    #: of one model -- how much context it holds, and where compaction has to start to stay
    #: inside that -- so a step onto another model of this same CLI is the one moment they
    #: stop being true. A window that was right for `gpt-5.6-sol` handed to a smaller model
    #: is not a setting a reader would ever see go wrong: the turns simply overrun what the
    #: new model actually has. `features` and `strict_config` are the app server's own and
    #: stay, being true of the CLI whichever model it is pointed at.
    of_model: ClassVar[tuple[str, ...]] = ("overrides",)

    overrides: tuple[tuple[str, str], ...] = ()
    features: tuple[tuple[str, bool], ...] = ()
    strict_config: bool = False
    approvals: str = ""
    unsandboxed: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.approvals not in _APPROVAL_POLICIES:
            raise ValueError(
                "approvals must be one of "
                f"{', '.join(repr(one) for one in _APPROVAL_POLICIES)}, "
                f"not {self.approvals!r}"
            )
        object.__setattr__(self, "overrides", _overrides(self.overrides))
        object.__setattr__(self, "features", _features(self.features))
        if not self.memory and any(name in _MEMORIES for name, _ in self.features):
            msg = "features names Codex's memory, which memory=False keeps out; drop it"
            raise ValueError(msg)


#: The `/` commands of Codex's own prompt that hmz serves by calling the app server, with what
#: each does, in the words of Codex's own list where it has one (codex-cli 0.163.0).
_CALLED_COMMANDS = (
    ("compact", "summarize conversation to prevent hitting the context limit"),
    ("review", "review my current changes and find issues"),
    ("rename", "rename the current thread"),
    ("model", "choose what model to use from the next turn on"),
    ("effort", "choose what reasoning effort to use from the next turn on"),
)

#: The `/` commands of Codex's own prompt that are a dialog, a picker or a setting of its own
#: interactive interface, which the app server has no call for (codex-cli 0.163.0). The ones a
#: frontend keeps for hmz -- `/clear`, `/resume`, `/exit`, `/quit`, `/btw` and the rest
#: -- and the ones that are a conversation of their own rather
#: than a turn of this one -- `/new`, `/fork`, `/archive` -- are no entry of the catalogue at all.
_INTERACTIVE = (
    "permissions",
    "approvals",
    "mcp",
    "apps",
    "plugins",
    "hooks",
    "memories",
    "skills",
    "experimental",
    "status",
    "diff",
    "theme",
    "statusline",
    "title",
    "keymap",
    "vim",
    "logout",
    "feedback",
)

#: What a refused command is said to be.
_REFUSED = "served only by Codex's own interactive interface"

#: The files an `@` names that go as an image rather than as a mention, by suffix.
_IMAGES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"})

#: A `/` command as typed: its name, and whatever follows it. A first word with another `/` in
#: it is a path rather than a command, and is not matched.
_SLASH = re.compile(r"/([A-Za-z0-9_-]+)(?:\s+(.*))?", re.DOTALL)

#: A `$` skill and an `@` path, each at the start of a word.
_DOLLAR = re.compile(r"(?<!\S)\$([A-Za-z0-9_.:-]+)")
_AT = re.compile(r"(?<!\S)@(\S+)")


@dataclass(frozen=True)
class _Skill:
    """One skill of Codex's own, as `skills/list` says it."""

    name: str
    path: str
    about: str


@dataclass(frozen=True)
class _Served:
    """How one native line is served.

    Attributes:
      method: The app server's call that serves it -- `turn/start`, `review/start`,
        `thread/shellCommand`, `thread/compact/start` or `thread/name/set` -- or "" for a line
        answered with :attr:`said` and nothing called.
      params: What that call is made with, besides the thread.
      said: What a line nothing is called for is answered with.
      line: What a turn of the model is given.
      native: Whether that turn is a native line, whose skills and files go beside it as
        items of their own.
    """

    method: str
    params: dict[str, Any] = field(default_factory=dict[str, Any])
    said: str = ""
    line: str = ""
    native: bool = False


def _target(args: str) -> dict[str, Any]:
    """What `/review` is to review, out of what was typed after it.

    Codex's own `/review` offers four targets in a picker, and typed they are its entries'
    words: nothing for the working tree's uncommitted changes, `base <branch>` for the changes
    against a base branch, `commit <sha>` for one commit, and anything else as the review's
    own instructions.

    Args:
      args: What followed `/review`.

    Returns:
      The `target` of `review/start`.
    """
    words = args.split()
    if not words:
        return {"type": "uncommittedChanges"}
    head = words[0].lower().lstrip("-")
    if len(words) == 2 and head in ("base", "branch"):  # noqa: PLR2004
        return {"type": "baseBranch", "branch": words[1]}
    if len(words) == 2 and head == "commit":  # noqa: PLR2004
        return {"type": "commit", "sha": words[1]}
    return {"type": "custom", "instructions": args.strip()}


class CodexSession(SessionBase):
    """A Codex conversation, held as a thread by the app server the agent runs.

    Every turn goes to the server rather than to a `codex exec` of its own, which is what
    leaves the turn somewhere to be talked to: the thread is still there, still running, so
    :meth:`interject` steers the turn under way instead of waiting for the next one.
    """

    _agent: CodexAgent  # every turn is run on the app server this agent holds

    #: `outputSchema` is the server's own: a turn started with one is constrained to answer
    #: in it, so the shape is asked for where the turn is started rather than in the prompt.
    shapes: ClassVar[bool] = True

    #: An app server takes a tool server as a `-c` of its own, so a flow's own callbacks
    #: reach this turn without a line being written into anybody's `config.toml`.
    takes_tools: ClassVar[bool] = True

    #: The thread is still there and still running, so a word put in is steered into the turn
    #: under way rather than answered as the next one -- which is what an app server buys.
    steers: ClassVar[bool] = True

    #: `thread/fork` takes the `cwd` the child is opened at, and reads the thread it cuts from
    #: out of the account's own store, which is not kept per directory.
    forks_elsewhere: ClassVar[bool] = True

    #: The app server holds every thread of the agent, and hears an interrupt only once the
    #: turn has answered; a goal is not a turn at all.
    cuts_transport: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session holding no thread yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: The turn under way, which is what a word put in has to name.
        self._running = _Running()
        #: Where this conversation was last picked up, asked for again by name when the next
        #: turn wants a server: a thread taken to another one is read back off the disk there.
        self._on: _AppServer | None = None
        #: The model this conversation was moved to by a `/model` of a chat, or None for the
        #: agent's own.
        self._model: str | None = None
        self._overridden_on: _AppServer | None = None
        self._default_effort: str | None = None
        #: Codex's own skills for this conversation's workspace, by name, as `skills/list`
        #: last said them; None until asked, and again whenever a conversation opens.
        self._listed: dict[str, _Skill] | None = None
        #: Where this conversation's last turn of the model was sent, and the sandbox policy
        #: it was sent, which the thread keeps for the turns after -- a review's included.
        self._policed: tuple[_AppServer, str, str] | None = None

    @property
    def model(self) -> str:
        """The model the next turn of this conversation runs on.

        The agent's, unless a `/model` said in a chat has moved this conversation to another.
        """
        return self._model or self._agent.config.model

    def fork(
        self,
        *,
        into: AgentBase | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> SessionBase:
        """A second conversation carrying this one's history, on the model this one is on.

        As :meth:`SessionBase.fork`, which carries the effort a conversation has got to: the
        model a `/model` moved it to goes with it too.
        """
        made = super().fork(into=into, cwd=cwd)
        if isinstance(made, CodexSession):
            made._model = self._model
        return made

    def natives(self) -> list[NativeCommand]:
        """Codex's native input, as its app server can be asked for it.

        Its skills for this conversation's workspace as `$`, each sent as a skill input item;
        `@` for a file, sent as a mention or, for an image, as the image; `!` for a command,
        run by the app server's own `thread/shellCommand` -- unless Codex's own sandbox is what
        holds this agent's fence (:meth:`CodexAgent.holds`), where nothing around Codex holds
        a command that call runs unsandboxed, and `!` is left to the chat to emulate inside
        the fence; the `/` commands the app server has a call for; and its interactive
        interface's own `/` commands, refused.

        Returns:
          The catalogue. The skills are listed once and again after a conversation opens; a
          Codex that cannot be asked for them yet has none listed.
        """
        fence = self._agent.config.fence
        held = fence is not None and self._agent.holds(fence)
        return [
            *(
                NativeCommand(sigil="$", name=one.name, about=one.about, how="call")
                for one in self._listing().values()
            ),
            NativeCommand(sigil="@", name="", about="mention a file", how="call"),
            NativeCommand(
                sigil="!",
                name="",
                about="run a shell command",
                how="emulate" if held else "call",
            ),
            *(
                NativeCommand(sigil="/", name=name, about=about, how="call")
                for name, about in _CALLED_COMMANDS
            ),
            *(
                NativeCommand(sigil="/", name=name, about=_REFUSED, how="refuse")
                for name in _INTERACTIVE
            ),
        ]

    def _listing(self) -> dict[str, _Skill]:
        """Codex's own skills for this conversation's workspace, by name.

        Asked of the server this conversation is on, or of any of the agent's where it is on
        none yet; and asked again once a conversation opens (:meth:`_thread`), which is where
        Codex reads a workspace's skills afresh.

        Returns:
          Every enabled skill, the first of a name where two scopes have one; none where the
          server cannot be asked, which is not remembered.
        """
        if self._listed is not None:
            return self._listed
        try:
            server = self._on or self._agent.server
            answered: dict[str, Any] = (
                server.call("skills/list", {"cwds": [self._workspace()]}) or {}
            )
        except (Failed, OSError, ValueError):
            return {}
        listed: dict[str, _Skill] = {}
        entries: list[dict[str, Any]] = answered.get("data") or []
        for entry in entries:
            skills: list[dict[str, Any]] = entry.get("skills") or []
            for one in skills:
                name = str(one.get("name") or "")
                if not name or one.get("enabled") is False or name in listed:
                    continue
                interface: dict[str, Any] = one.get("interface") or {}
                about = str(
                    interface.get("shortDescription")
                    or one.get("shortDescription")
                    or one.get("description")
                    or ""
                )
                listed[name] = _Skill(name, str(one.get("path") or ""), about)
        self._listed = listed
        return listed

    def _served(self, prompt: str) -> _Served:
        """How a turn's prompt is served: as text, or -- in a native turn -- as Codex would.

        A native line is read as Codex's own prompt reads it. `!<command>` is the app server's
        shell command, run on the thread with no turn of the model; `/compact`, `/review`,
        `/rename`, `/model` and `/effort` are the server's own calls or this conversation's
        settings; a `/` command only Codex's interactive interface serves is refused, and one
        Codex has never heard of is answered as Codex answers it. Anything else is a turn whose
        input carries, beside the line itself, a skill item for every `$<skill>` in it and a
        mention -- or an image -- for every `@<path>` that names a file.

        What a command reads is the line's first paragraph: whatever the turn was handed after
        it -- words put in while nobody was working, or what a hook added -- is not a command,
        and is not run as one.

        Args:
          prompt: What the turn was given.

        Returns:
          How to serve it.
        """
        if not self.native_turn:
            return _Served("turn/start", line=prompt)
        line = prompt.split("\n\n", 1)[0].strip()
        fence = self._agent.config.fence
        if line.startswith("!") and line[1:].strip():
            if fence is None or not self._agent.holds(fence):
                return _Served("thread/shellCommand", {"command": line[1:].strip()})
        elif (slash := _SLASH.fullmatch(line)) is not None:
            return self._commanded(slash[1], (slash[2] or "").strip())
        return _Served("turn/start", line=prompt, native=True)

    def _commanded(self, name: str, args: str) -> _Served:
        """How one `/` command of a native line is served.

        Args:
          name: The command, without its `/`.
          args: What followed it.

        Returns:
          How to serve it.
        """
        match name:
            case "compact":
                return _Served("thread/compact/start")
            case "review":
                return _Served(
                    "review/start", {"target": _target(args), "delivery": "inline"}
                )
            case "rename" if args:
                return _Served("thread/name/set", {"name": args})
            case "rename":
                return _Served("", said="/rename needs the thread's new name")
            case "model":
                return self._shifted(*args.split(maxsplit=1))
            case "effort":
                return self._shifted(self.model, args) if args else self._shifted()
            case _ if name in _INTERACTIVE:
                return _Served("", said=f"/{name} is {_REFUSED}")
            case _:
                # What Codex's own prompt answers a command it has no entry for with, rather
                # than sending it to the model.
                return _Served(
                    "",
                    said=f"Unrecognized command '/{name}'. "
                    'Type "/" for a list of supported commands.',
                )

    def _shifted(self, model: str = "", effort: str = "") -> _Served:
        """Moves this conversation to another model or effort, from the next turn on.

        Args:
          model: The model, or "" to say what it is now rather than move it.
          effort: The effort, in Codex's own words, or "" to leave it.

        Returns:
          What the line is answered with: what the conversation now runs at.
        """
        if model:
            if effort:
                try:
                    self.effort = effort
                except ValueError as refused:
                    return _Served("", said=str(refused))
            self._model = None if model == self._agent.config.model else model
        said = f"model {self.model}, effort {self.effort or 'Codex default'}"
        return _Served("", said=f"{said}, from the next turn on" if model else said)

    def _inputs(self, prompt: str, text: dict[str, Any]) -> list[dict[str, Any]]:
        """The input of a native turn: the line, and an item for each skill and file it names.

        Ordered as Codex's own prompt orders them: the images, the text, the skills, the
        mentions. The text is the line whole, `$` and `@` included, as Codex's own prompt
        sends it beside the items it names.

        Only the line's own first paragraph is read for them: what the turn was handed after
        it -- words put in while nobody was working, or what a hook added -- names nothing on
        the person's behalf.

        Args:
          prompt: The line, and whatever the turn was handed after it.
          text: The text item of it.

        Returns:
          The `input` of `turn/start`.
        """
        images: list[dict[str, Any]] = []
        mentions: list[dict[str, Any]] = []
        named: set[str] = set()
        line = prompt.split("\n\n", 1)[0]
        for word in _AT.findall(line):
            raw = str(word).rstrip(",.;:!?)]}'\"")
            given = local = Path(raw)
            try:
                given = Path(raw).expanduser()
                local = given if given.is_absolute() else Path(self.cwd, given)
                there = bool(raw) and local.exists()
            except (OSError, RuntimeError):  # `~nobody`, or a name no file could have
                there = False
            if not there or raw in named:
                continue  # not a file: an `@` that names none is text
            named.add(raw)
            sent = str(local if given.is_absolute() else Path(self._workspace(), given))
            if local.suffix.lower() in _IMAGES:
                images.append({"type": "localImage", "path": sent})
            else:
                mentions.append({"type": "mention", "name": local.name, "path": sent})
        listed = self._listing() if _DOLLAR.search(line) is not None else {}
        skills = [
            {"type": "skill", "name": skill.name, "path": skill.path}
            for name in dict.fromkeys(_DOLLAR.findall(line))
            if (skill := listed.get(str(name))) is not None
        ]
        return [*images, text, *skills, *mentions]

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Sends one turn to the server, saying what the agent says as it says it.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, which is a setting of the turn here: the server
            takes it as `outputSchema` and holds the last message to it.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          subprocess.CalledProcessError: If the turn was refused, or the server stopped.
        """
        served = self._served(prompt)
        if not served.method:
            # Answered here: a setting of this conversation, or a command Codex would not run.
            yield Event(kind="result", text=served.said)
            return
        with self._lock:  # a conversation is a sequence: one turn at a time
            # Taken once and held for the whole turn: asking the agent for a server again may
            # be starting another one, and the thread this turn is on is the first one's.
            server = self._agent._taken(self._on)
            if self._cut:
                # Cut off while a server was being found or started for it: a cut that came
                # before there was a server to put down ends the turn here, before anything of
                # it is sent, as one that came later ends it at the server.
                server.give()
                raise Failed(
                    1, server._argv, "", f"cut off before it began: {self._cut}"
                )
            try:
                self._on = server
                # Cleared first, so that a thread kept from a failed go that cannot be picked
                # back up is let go of like one whose turn was never taken.
                self._running.answered = False
                thread = self._thread(server)
                self._steps(server)
                # Known before the turn starts, so a word put in has a thread to name even
                # though the session is only opened once the turn has landed. The book goes
                # with it: the server reads every session's stream, and only this one knows
                # what it put in. The server too, so a steer goes to the one running this
                # rather than to whichever the agent hands out by the time somebody types.
                self._running.on = server
                self._running.thread = thread
                if self._id is None:
                    # The run's from here, as its rollout is, whether or not the turn lands.
                    self._tells(thread)
                self._running.took = self.took
                self._running.spends = self._spends
                said = ""
                spent: Mapping[str, int] = {}
                costing = Usage()
                # Under a clock: a turn here waits on a queue the server's reader fills, and
                # an app server that has stopped filling it without stopping fills it never.
                # The server's own process is what the clock looks at -- a wedge and a long
                # build are told apart by what the machine is doing -- but `hmz.coganchor.backends`
                # says this one is shared, so the watchdog puts it down through `_lets_go`
                # rather than signalling it out from under the agent's other conversations.
                with Watchdog(self, riding=lambda: server._proc) as watch:
                    for event in self._served_on(server, thread, served, schema):
                        watch.saw()
                        if event.kind == "result":
                            said, spent, costing = event.text, event.tokens, event.spent
                            continue
                        if not self._agent._watchers:
                            # On stderr, where every other backend puts its progress: a turn
                            # nobody can watch is a flow that reads as hung for as long as
                            # the turn takes. Something watching the agent shows the turn
                            # itself, and would then be showing it twice.
                            say(event.text, sys.stderr)
                        with (
                            watch.held()
                        ):  # a reader that pauses is not the server's silence
                            yield event
            except BaseException:
                # An opening turn the server never took: the thread opened for it may hold
                # nothing the server kept, so the next go opens another rather than picking it
                # up. One it did take stays this session's, for the next go to take again.
                if self._id is None and not self._running.answered:
                    self._running.thread = None
                raise
            finally:
                # Back for the next turn that wants one, whether this one ended or was
                # abandoned: a server nobody hands back is one the agent starts another beside.
                server.give()
            if not self._agent._watchers:
                # Where `codex exec` would have put the answer. Something watching the agent
                # has had it already, as the turn said it.
                say(said, sys.stdout)
            self._adopt(thread)  # a turn has landed, so the session is open
            yield Event(kind="result", text=said, tokens=spent, spent=costing)

    def _thinking(self, server: _AppServer) -> dict[str, Any]:
        """An omitted or null turn/start.effort keeps the previous override."""
        model, effort = self.model, self.effort
        if effort:
            self._overridden_on = server
        elif self._overridden_on is server:
            effort = self._default_effort
            if not effort:
                # A null effort in the mode's settings clears the override. Codex
                # picks the model default, even for a model absent from model/list.
                settings = {
                    "model": model,
                    "reasoning_effort": None,
                    # null injects the mode's built-in instructions on 0.153.4.
                    "developer_instructions": "",
                }
                return {
                    "model": model,
                    "collaborationMode": {"mode": "default", "settings": settings},
                }
        return {"model": model, "effort": effort} if effort else {"model": model}

    def _served_on(
        self,
        server: _AppServer,
        thread: str,
        served: _Served,
        schema: type[BaseModel] | None,
    ) -> Iterator[Event]:
        """Makes the call a turn is served by, saying what it says.

        Args:
          server: The server the turn is taken on.
          thread: The thread it is on.
          served: How it is served.
          schema: The shape to answer in, which only a turn of the model is asked for.

        Yields:
          What the call said, ending on its `result`.
        """
        params = {"threadId": thread, **served.params}
        turned = self._turned(server)
        policy = json.dumps(turned.get("sandboxPolicy"), sort_keys=True)
        match served.method:
            case "turn/start":
                text = {"type": "text", "text": served.line}
                started = params | {
                    "input": self._inputs(served.line, text)
                    if served.native
                    else [text],
                    **self._thinking(server),
                }
                if schema is not None:
                    started["outputSchema"] = strict(schema.model_json_schema())
                while True:
                    try:
                        yield from server.turn(started | turned, self._running)
                        if "collaborationMode" in started:
                            self._overridden_on = None
                        break
                    except Unrecoverable:
                        raise
                    except Failed as refused:
                        # Refused for requirements that changed under a running server: the
                        # thread is picked up under what they leave, and the turn taken again.
                        if self._running.answered or not server.learns(refused):
                            raise
                        self._thread(server)
                        self._steps(server)
                        turned = self._turned(server)
                        policy = json.dumps(turned.get("sandboxPolicy"), sort_keys=True)
                # Kept by the thread for every turn after, a review's among them.
                self._policed = (server, thread, policy)
            case "review/start" if "sandboxPolicy" in turned and self._policed != (
                server,
                thread,
                policy,
            ):
                # `review/start` takes no sandbox of its own: it runs at what the thread's
                # last turn was sent. A thread no turn has yet been held to the fence on
                # would run it at the bare rung, which is wider than the fence.
                yield Event(
                    kind="result",
                    text="/review runs at what this conversation's last turn was held to, "
                    "and no turn of it here has been held to its fence yet: say something "
                    "first, then review",
                )
            case "review/start":
                # A review is a turn of the thread's own, on what the thread last ran on.
                for event in server.turn(params, self._running, served.method):
                    if event.kind == "result" and event.tokens:
                        event = dataclasses.replace(  # noqa: PLW2901
                            event, tokens={self.model: sum(event.tokens.values())}
                        )
                    yield event
            case "thread/name/set":
                server.call(served.method, params)
                yield Event(kind="result", text=f"renamed to {served.params['name']}")
            case _:
                yield from server.operate(served.method, params, self._spends)

    def interject(self, text: str) -> None:
        """Steers the turn under way, which the server takes into the turn it is running.

        Args:
          text: What to say to the agent.

        The server takes it and answers at once, and that answer is not the agent having
        heard: it says only that the word is bound to the turn. What says the model has it is
        the `userMessage` item the turn plays back, which is a `took` event.

        Raises:
          RuntimeError: If no turn is running, so there is none for the server to steer.
        """
        running = self._running
        if running.turn is None or running.thread is None or running.on is None:
            raise RuntimeError("no turn is running to be talked to")
        ticket = self.steering(text)
        try:
            # The server the turn is on rather than the agent's now: they are the same one
            # unless something moved under it, and that is the case this is for.
            running.on.steer(running.thread, running.turn, text, ticket)
        except BaseException:
            self.took(ticket)
            raise

    def _permitted(self, server: _AppServer) -> dict[str, Any]:
        """What this session's calls tell the server the agent may do, and who is asked.

        What the agent wants (:meth:`CodexAgent.wants`), as the requirements the server runs
        under allow it (:meth:`_AppServer.chooses`).

        Args:
          server: The server the call is made on.

        Returns:
          The settings to send.

        Raises:
          Unrecoverable: Where those requirements allow nothing that will do.
        """
        return server.chooses(self._agent.wants(), self._agent.outside)

    def _under(self, server: _AppServer, call: Callable[[dict[str, Any]], Any]) -> Any:
        """Makes a call carrying what the agent may do, again each time Codex refuses that.

        Each refusal for the requirements it runs under is noted (:meth:`_AppServer.learns`)
        and the call made again under what they leave, until it is taken, refused for
        something else, or nothing is left (:meth:`_permitted`).

        Args:
          server: The server the call is made on.
          call: Makes it, given the settings.

        Returns:
          What it answered.
        """
        while True:
            try:
                return call(self._permitted(server))
            except Unrecoverable:
                raise
            except Failed as refused:
                if not server.learns(refused):
                    raise

    def _turned(self, server: _AppServer) -> dict[str, Any]:
        """What a turn of this session tells the server the agent may do.

        The thread's settings less those only a thread takes (:func:`turning`), and one more
        where the turn lands on another machine whose fence holds the sandbox, or on this
        Linux or Mac one where a fence is held around Codex at all -- the sandbox left to that
        fence (:data:`_EXTERNAL`) -- or where the sandbox is `read-only` and the fence it is
        held to grants the network. Codex's `read-only` sandbox cuts a command's network as
        well as its writes, which is narrower than a fence that writes nothing and reaches the
        web: so such a turn is sent :data:`_REACHING`, the same sandbox with the network left
        to its commands. Held by the Landlock sandbox a fenced thread runs (:data:`_LANDLOCK`)
        as it holds the bare sandbox -- on codex-cli 0.153.4 a `curl` under it answers 200 and
        a `touch` is refused.

        Args:
          server: The server the turn is taken on.

        Returns:
          The settings to send with `turn/start`.
        """
        settings = self._permitted(server)
        said = turning(settings)
        config = self._agent.config
        fence = config.fence
        if fence is not None and self._agent.holds(fence):
            said["sandboxPolicy"] = _held(fence, self.cwd)
            if self._agent._stepped(_NATIVE):
                self._narrates(
                    "codex: held to its permission by Codex's own sandbox, as sandbox.native "
                    "asks: that holds the commands the agent runs, reading everything, and "
                    "not Codex itself, its MCP servers or its hooks"
                )
        # Read off the sandbox as this server runs it, after any step down.
        elif _abroad(config, settings.get("sandbox")) and fence is not None:
            said["sandboxPolicy"] = _EXTERNAL | {
                "networkAccess": "enabled" if fence.online else "restricted"
            }
        elif (
            settings.get("sandbox") == _READING["sandbox"]
            and fence is not None
            and fence.online
        ):
            said["sandboxPolicy"] = dict(_REACHING)
        return said

    def _thread(self, server: _AppServer) -> str:
        """The thread this session is, started or picked back up as needed.

        Args:
          server: The server to start it on, bound by the caller: a thread started on one
            server and a turn taken on another are a turn naming a thread nobody has.

        Returns:
          The thread's id, which is also the session's.

        Raises:
          Unrecoverable: Where the requirements Codex runs under allow nothing that will do,
            before the thread is asked for.
        """
        # A thread opened for a turn that failed is still this conversation, though no turn
        # has landed on it yet: taken again on it rather than on another -- a fork's child
        # rather than another child -- so that what that turn did is still in it.
        if (thread := self._id or self._running.thread) is None:

            def opening(settings: dict[str, Any]) -> tuple[str, dict[str, Any]]:
                opened = {"cwd": self._workspace(), "model": self.model, **settings}
                if self._forked_from is None:
                    result = server.call("thread/start", opened)
                else:
                    result = server.call(
                        "thread/fork", {"threadId": self._forked_from, **opened}
                    )
                # A configured workspace effort is already in the opening reply.
                self._overridden_on = None
                self._default_effort = result.get("reasoningEffort")
                return str(result["thread"]["id"]), settings

            started, settings = self._under(server, opening)
            server.holding(started, settings, self)
            self._listed = None  # a conversation opens: its skills are asked for afresh
            return started
        if server.holds(thread, self._permitted(server)):
            # Already open here, under exactly what this turn asks for -- which is the whole
            # of what `holds` says, so there is nothing left to tell it. Picking a thread up
            # reads it off the disk again, minutes of conversation read back to say what it
            # already says, and saying it again here would change nothing but the wait.
            return thread

        def resuming(settings: dict[str, Any]) -> dict[str, Any]:
            # Naming the model also keeps a cold resume from restoring the saved effort.
            result = server.call(
                "thread/resume", {"threadId": thread, "model": self.model, **settings}
            )
            # A live rejoin echoes our last override.
            if self._overridden_on is not server:
                self._overridden_on = None
                self._default_effort = result.get("reasoningEffort")
            return settings

        # Said again on the way back in: a thread picked up is picked up under the settings it
        # was left with, and this session's are what its agent's fence says now.
        server.holding(thread, self._under(server, resuming), self)
        self._listed = None
        return thread

    def _steps(self, server: _AppServer) -> None:
        """Says, once for the agent, that this machine's Codex will not run it as it wants.

        Where the requirements the server runs under have it run the agent at another sandbox
        or approval policy than it wants -- found for this call or for another agent's on it
        -- and nobody has said so for this agent yet: on a server it started before, or one
        it starts after, the agent is told once and no more.

        Args:
          server: The server the thread was just opened or picked up on.
        """
        wanted = self._agent.wants()
        if "sandbox" not in wanted:
            return  # No fence, so nothing asked of Codex for it to forbid.
        chosen = self._permitted(server)
        was = f"sandbox {wanted['sandbox']} with approval {wanted['approvalPolicy']}"
        now = f"sandbox {chosen['sandbox']} with approval {chosen['approvalPolicy']}"
        if now == was or not self._agent._stepped(now):
            return
        if chosen["approvalPolicy"] == wanted["approvalPolicy"]:
            asked = ""
        elif not self._agent.grants():
            asked = ", where what it asks for beyond that sandbox is refused"
        else:
            asked = ", where what it asks for is granted"
        self._narrates(
            f"codex: this machine's requirements will not run an agent at {was}, so it runs"
            f" at {now}{asked}"
        )

    def _lets_go(self) -> None:
        """Takes down the app server, which is what a wedged turn here is waiting on.

        The agent's rather than this session's: one server holds every thread of it, so there
        is nothing of this conversation's own to put down. Every other turn on this agent goes
        with it, which is why this is the last thing tried rather than the first -- and why
        the watchdog says whose server it is before it does it. The threads survive on disk:
        the next turn starts another server and resumes this one by the id it already has.
        """
        self._agent._down()

    def _pursue(self, objective: str) -> str:
        """Runs the turn under a goal of Codex's own, which its runtime steers until it is met.

        Args:
          objective: What the agent is to have achieved before it stops.

        Returns:
          The agent's response once it stops, stripped.

        Raises:
          subprocess.CalledProcessError: If any of the calls a goal is made of is refused,
            leaving the session unopened so that the next call retries it.
        """
        with self._lock:  # a conversation is a sequence: one turn at a time
            server = self._agent._taken(self._on)
            try:
                self._on = server
                thread = self._thread(server)
                self._steps(server)
                if self._id is None:
                    # The run's from here, as for a turn: the goal may fail before it lands.
                    self._tells(thread)
                server.call(
                    "thread/goal/set", {"threadId": thread, "objective": objective}
                )
                thinking = self._thinking(server)
                # Bracketed and said as a turn is, for whoever is watching: a goal is turns
                # of the model the server starts itself, and they reach for things too.
                watched = bool(self._agent._watchers)
                if watched:
                    self._heard(Event(kind="begins", text=objective))
                try:
                    while True:
                        try:
                            answer = server.pursue(
                                {
                                    "threadId": thread,
                                    "input": [{"type": "text", "text": objective}],
                                    **thinking,
                                    **self._turned(server),
                                },
                                self._spends,
                                self._heard if watched else None,
                            )
                            if "collaborationMode" in thinking:
                                self._overridden_on = None
                            break
                        except Unrecoverable:
                            raise
                        except Failed as refused:
                            # As for a turn (:meth:`_served_on`): requirements that changed,
                            # where the goal was refused before it said anything.
                            if refused.output or not server.learns(refused):
                                raise
                            self._thread(server)
                            self._steps(server)
                    if watched:
                        self._heard(Event(kind="result", text=answer))
                    else:
                        say(answer, sys.stdout)  # where `codex exec` would have put it
                finally:
                    if watched:
                        self._heard(Event(kind="ends", text=""))
            finally:
                server.give()
            self._adopt(thread)
            return answer


#: The execpolicy file of Humanize's in a virtual home's `rules/` (:func:`_ruled`).
_RULES = "hmz.rules"


def _stop_all(servers: list[_AppServer]) -> None:
    """Takes down every server of a list, which is what an agent's finalizer holds."""
    for server in list(servers):
        server.stop()


@merger
def _ruled(home: Path, names: list[str]) -> None:
    """Lets Codex run the `cli`-mode tools named outside its sandbox, and nothing else.

    An execpolicy rule allowing a command is one Codex runs without its sandbox -- checked
    against codex-cli 0.160.0 on 2026-10-17, where under `--sandbox read-only` a script ruled
    `allow` reached a Unix socket and the same script under another name was refused it. The
    virtual home's `rules/` links to the user's own; it is made a directory of that home's own
    instead, holding a link to each of the user's rule files and Humanize's beside them, so
    the user's own directory is never written.

    Args:
      home: The virtual home, built moments ago and not yet started in.
      names: The `cli`-mode tools to rule, each as the one word that runs it.
    """
    into = home / "rules"
    theirs = into.resolve() if into.is_symlink() else None
    if theirs is not None:
        into.unlink()
    into.mkdir(exist_ok=True)
    if theirs is not None and theirs.is_dir():
        for entry in theirs.iterdir():
            if entry.name != _RULES:
                (into / entry.name).symlink_to(entry)
    (into / _RULES).write_text(
        "".join(
            f'prefix_rule(pattern=[{json.dumps(name)}], decision="allow")\n'
            for name in names
        ),
        encoding="utf-8",
    )


class CodexAgent(AgentBase):
    """Codex, driven over the app server so that a turn can be steered while it runs.

    Every moment a turn passes through, and one more: where the agent may ask for more than
    it has -- approval `untrusted` while a hook is hung on `PERMISSION_REQUEST`, or one of
    :data:`_ASKING` on a machine whose requirements forbid `never` or the sandbox the agent
    wants (:meth:`_Requirements.choose`) -- the server asks and waits for the
    answer, so that is the one place a hook here can say no to something and have the agent
    hear it. Everywhere else it is never asked, and a hook hung on that moment never fires.
    """

    moments: ClassVar[frozenset[Moment]] = (
        EVERYWHERE | SUBAGENTS | {Moment.PERMISSION_REQUEST}
    )

    service_tiers = ("default", "fast")

    #: codex keeps itself going toward an objective, which is what `pursue` reaches for.
    pursues: ClassVar[bool] = True

    #: What it counts, read off the same table its driver reads a usage with: the cached
    #: reads the server counts inside the input are reported beside it, as `cache_read`.
    counts: ClassVar[frozenset[str]] = frozenset(_KINDS)

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent whose app server is not running yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to.
        """
        super().__init__(config, name=name)
        #: The servers this agent has started, oldest first. As many as it has ever had
        #: conversations opened at once, and no more: a conversation is opened on a server
        #: nothing is running on, so a flow taking its turns one after another has exactly one
        #: however many sessions it opens and drops.
        self._servers: list[_AppServer] = []
        #: Every server this agent has started and not yet seen down, whatever the account or
        #: settings it is on now: one let go of from dispatch, one retired with a turn still
        #: running on it (:meth:`_knowing`) or one still being introduced to is this agent's
        #: to take down all the same. Pruned in place, so a server once down is not held on to.
        self._owned: list[_AppServer] = []
        #: What takes them down when the agent is collected, and at exit for one held to the
        #: end: holding the list rather than the agent. Made with the first server, so it runs
        #: before the sweep of the directory their homes are in, which is made with the first
        #: home.
        self._reaping: weakref.finalize[..., Any] | None = None
        #: Whether this agent has ever started one, which a server let go of is not enough to
        #: say: what goals cannot be disabled after is a server having run with them on, and
        #: one dropped for an account that moved is still up and still holding conversations.
        self._ever = False
        self._serving = threading.Lock()
        #: The sandboxes this machine's Codex was found to refuse that the agent has been told
        #: it runs below, and :data:`_NATIVE`, so that it is told once whatever server found
        #: it out.
        self._stepping: set[str] = set()

    def _stepped(self, refused: str) -> bool:
        """Notes that the agent has been told it runs below what it was meant to here.

        Args:
          refused: The sandbox refused, or :data:`_NATIVE`.

        Returns:
          Whether this is the first it has been told of it, and so something to say.
        """
        with self._serving:
            if refused in self._stepping:
                return False
            self._stepping.add(refused)
            return True

    def disable_goals(self) -> None:
        """Disables both ``pursue`` and Codex's goal tools for this agent.

        The feature is selected when the app server starts, so a running server cannot be
        changed underneath sessions it already holds.

        Raises:
          RuntimeError: If this agent's app server has already started with goals enabled.
        """
        with self._serving:
            if self._ever and self.goals_enabled:
                raise RuntimeError(
                    f"{self.id}: goals must be disabled before its first turn"
                )
            super().disable_goals()

    @property
    def server(self) -> _AppServer:
        """One of this agent's app servers, started the first time one is needed.

        Whichever of them is up, and without saying a turn is running on it: this is for a
        caller with something to ask of Codex rather than a turn to run. A turn asks through
        :meth:`_taken`, which is what says a server is busy for as long as the turn takes.
        """
        with self._serving:
            knows, going = self._knowing()
            first = self._servers[0] if self._servers else None
        for one in going:
            one.stop()
        return first if first is not None else self._start(knows)

    def _taken(self, held: _AppServer | None = None) -> _AppServer:
        """The app server a turn about to start runs on, started if none of this agent's is free.

        A conversation belongs to the server that opened it: Codex will not pick a thread up
        on a second server while the first still holds its rollout open, so a session goes
        back to the one it was opened on for every turn it ever takes. What is chosen here is
        therefore where a session with no server yet is opened -- one nothing is running on,
        and one more only when every server this agent has is busy. So an agent runs as many
        as it has ever had conversations going at once: one for a flow that takes its turns in
        sequence however many sessions it opens and drops, and one apiece for a fleet that
        opens them all at once and works them all at once.

        They are taken down when the agent is collected, or at exit for one held to the end.
        An anchored agent starts them through coganchor, which leaves the server here, holding
        the thread, and its work on the target -- the same split ``codex exec`` runs under. A
        flow that never sets a goal never starts one.

        Args:
          held: The server this session was opened on, if it has been opened: every later turn
            of it runs there, beside whatever else that server is running.

        Returns:
          The server, held for one turn until :meth:`_AppServer.give` hands it back.
        """
        with self._serving:
            knows, going = self._knowing()
            if held is not None and held in self._servers:
                held.share()
                taken: _AppServer | None = held
            else:
                taken = next((one for one in self._servers if one.take()), None)
        # Outside the lock, and before anything is started or picked up: a thread the retired
        # server still holds is one no other server can pick up until it is down.
        for one in going:
            one.stop()
        return taken if taken is not None else self._start(knows, taking=True)

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Virtual | None:
        """The virtual home a process of Codex starts in, with :func:`_ruled` merged in.

        As every CLI's (:meth:`AgentBase.virtual`), and ruling which of the `cli`-mode tools
        this agent shelves run outside Codex's sandbox: the ones
        :attr:`CodexAgentConfig.unsandboxed` names, and no other.

        Args:
          skills: The flow's skills the process is to carry, or None for every one.
          merges: What its session merges into it besides.
        """
        shelved = {one.name for one in self.shelf.shelved()}
        unsandboxed = getattr(self.config, "unsandboxed", ())
        names = [name for name in unsandboxed if name in shelved]
        if names:
            merges = (*merges, merged(_ruled, names))
        return super().virtual(skills, merges)

    def _knowing(self) -> tuple[_Knows, list[_AppServer]]:
        """What a server started now would know, dropping this agent's that know otherwise.

        Held with :attr:`_serving`. Read once for both the deciding and the starting: what a
        running server can be wrong about is which callbacks it enumerated, and a flow that
        builds an equal list of them afresh each turn has changed nothing.

        And what it was started with, as :meth:`_argv` writes it, and the fence it was started
        inside. The web search, the fence's network, the features, the overrides and the
        config's strictness are the server's command line and are read once, as it starts,
        so an agent :meth:`reconfigure`-d onto others is one whose server has to start again
        for its next turn to run at them -- a fence cut while the server that searched stayed
        up would be a fence that cut nothing. Restarted as the one that was said to stop
        asking is (:meth:`_down`), the threads staying on disk and each picked back up on the
        next server by the id it already has. And so is one started with nothing around it,
        Codex's own sandbox holding its fence (:meth:`holds`), once the agent is moved onto
        settings under which that sandbox no longer does -- a hook hung on
        `PERMISSION_REQUEST` between two turns: the fence is then held from outside, which
        only a server started inside it is.

        Returns:
          The account to start one as, the names of the flow's own callbacks to tell it about,
          the command that starts it and the fence it is started inside -- and the servers the
          caller is to stop once it has let go of the lock. A server started as an account
          this agent has since left, or knowing a list of callbacks that is not the list it is
          offering now, is let go of rather than taken down: a turn on another thread may
          still be talking to it. The agent still owns it, and it goes down when the agent
          stops, a cut or the watchdog takes its servers down (:meth:`_down`), or the agent
          is collected. One started with settings the agent has since been moved off
          is retired (:meth:`_AppServer.retire`): among those returned where no turn is
          running on it, and taken down by the last turn that is where one is.
        """
        offering = self.toolbox.names()
        fence = self.config.fence
        # Read before the environment is built out of it: a fallback landing between the two
        # reads would name the account the new server is *not* signed into, and a server that
        # believes it is already elsewhere is one nothing ever starts again.
        knows: _Knows = (
            self.node().name,
            offering,
            tuple(self._argv(offering)),
            fence,
            self.shelf.names(),
            tuple(one.name for one in self.loaded),
            None if fence is None else self.natively(fence),
        )
        self._forget_stopped()
        kept: list[_AppServer] = []
        going: list[_AppServer] = []
        for one in self._servers:
            if one._gone or one._proc.poll() is not None:
                # Exited under us: its threads are on disk, and picked up on the next server
                # rather than written to a pipe nobody reads.
                going.append(one)
            elif one.knows == knows:
                kept.append(one)
            elif one.knows[2:] != knows[2:] and one.retire():
                going.append(one)
        self._servers = kept
        return knows, going

    def _start(self, knows: _Knows, *, taking: bool = False) -> _AppServer:
        """Starts one more app server for this agent and remembers it.

        Called with :attr:`_serving` let go of. Its process is started and owned under it, so
        a stop cannot return with one still being started that it never saw; it is introduced
        to outside it, since a server takes a moment to answer for the first time and a fleet
        opening its sessions at once would otherwise start them in a queue, each session
        waiting out every start before its own.

        Args:
          knows: The account to start it as, the callbacks to tell it about and the command
            to start it with, as :meth:`_knowing` read them. Kept on the server rather than
            on the agent, so that two starting at once cannot leave the agent believing
            either is the other's.
          taking: Whether it is started for a turn, and so taken for it before anything else
            can see it: a server listed with no turn on it is one another thread's
            :meth:`_knowing` may retire and stop under the turn it was started for.

        Returns:
          The server, taken for one turn where `taking` says so and by no turn otherwise.

        Raises:
          subprocess.CalledProcessError: If it will not be introduced to, or the agent was
            stopped while it started.
        """
        # In a virtual home of its own, carrying every skill this agent was given: what the
        # server writes of its `config.toml` -- the trust of each workspace it opens a thread
        # in -- lands in the copy there, and goes with the server.
        home = self.homed()
        try:
            environ = self._environ()
            argv = self.spawned(list(knows[2]), home=home)
            with self._serving:
                server = None
                if not self.stopped:
                    server = _AppServer(
                        argv, environ if home is None else home.environ(environ), home
                    )
                    self._forget_stopped()
                    if self._reaping is None:
                        self._reaping = weakref.finalize(self, _stop_all, self._owned)
                    self._owned.append(server)
        except BaseException:
            if home is not None:
                home.drop()
            raise
        if server is None:
            if home is not None:
                home.drop()
            raise Failed(1, argv, "", "agent stopped while app server started")
        server.knows = knows
        server._held.append(weakref.ref(self))
        server.initialize(forgets=not self.config.memory)
        with self._serving:
            # Put down while it was introduced to -- by the agent stopping, or by a cut or the
            # watchdog taking every server down -- it is no server to hand a turn.
            stopped = self.stopped or server._gone or server._proc.poll() is not None
            if not stopped:
                if taking:
                    server.share()
                self._servers.append(server)
                self._ever = True
        if stopped:
            server.stop()
            raise Failed(1, argv, "", "app server stopped while it started")
        return server

    def natively(self, fence: Fence) -> Fence:
        """None of the fence, but where `sandbox.native` names Codex and it can hold it all.

        Codex's own sandbox holds the commands the agent runs and nothing else, as the module
        says, so it holds no part of a fence by the rules
        :meth:`~hmz.coganchor.agents.AgentBase.natively` sets -- unless the person at this
        machine named `codex` in `sandbox.native`, trading the rest for it (:meth:`holds`).
        Then each turn is sent what it can say of the fence (:func:`_held`), and nothing is
        put around Codex from outside.

        Args:
          fence: The fence this agent is held to.

        Returns:
          A fence that holds nothing from outside, where Codex's sandbox holds it; `fence`
          itself otherwise.
        """
        if self.holds(fence):
            return fence.without(filesystem=True, network=True)
        return fence

    def holds(self, fence: Fence) -> bool:
        """Whether Codex's own sandbox holds this agent's fence, rather than one from outside.

        Where `sandbox.native` names `codex`; the CLI runs here, with its work, since a
        sandbox Codex makes on this machine holds nothing of a command run on another; the
        fence carves nothing out of a grant, which `writableRoots` has no word for; and this
        Codex's sandbox starts here (:func:`_starts`); and the agent is asked nothing. An
        approval policy said in place of `never` -- `untrusted`, while a hook is hung on
        `PERMISSION_REQUEST` -- puts commands to this client, which grants them, and a command
        Codex was granted it runs outside its own sandbox, which then holds nothing. Otherwise
        the fence is held from outside, as though nothing had been named: never wider than
        the person asked for. Requirements that forbid `never` leave it held so, asking: what
        the agent then asks for is what would leave the sandbox, and is refused (:meth:`grants`).

        Args:
          fence: The fence.

        Returns:
          Whether it is held so.
        """
        from hmz.harnessdrivers.engine import natives

        return (
            "codex" in natives()
            and self.config.machine is None
            and not (fence.keep or fence.deny)
            and not fence.open
            and not self._asks()
            and _starts()
        )

    def _asks(self) -> bool:
        """Whether the config asks for an approval policy of its own in place of `never`.

        `untrusted`, while a hook is hung on `PERMISSION_REQUEST`. A config saying `never`
        says what the fence is told already, and is read as saying nothing.
        """
        return getattr(self.config, "approvals", "") not in ("", "never")

    def wants(self) -> dict[str, Any]:
        """What this agent's threads would be opened under, were nothing forbidden.

        What :func:`sandboxing` reads off the fence, with the approval policy the config says
        in place of `never` where it says one: the sandbox is the fence's, and whether the
        server asks before a command is something a flow may want a say in without the
        sandbox moving. Where Codex's own sandbox holds the fence (:meth:`holds`), that
        sandbox in place of full access (:data:`_HOLDING`).

        Returns:
          The settings.
        """
        config = self.config
        settings = sandboxing(config.fence, config.service_tier)
        if config.fence is not None and self.holds(config.fence):
            if settings.get("sandbox") == _FULL:
                settings |= _HOLDING
        elif self._asks() and "approvalPolicy" in settings:
            settings["approvalPolicy"] = str(getattr(config, "approvals", ""))
        return settings

    def outside(self, sandbox: str) -> bool:
        """Whether a fence around Codex, rather than its own sandbox, holds it at a sandbox.

        Never where Codex's own sandbox holds the fence (:meth:`holds`). At `read-only` and
        `workspace-write` where a turn leaves Codex's sandbox to the fence (:func:`_abroad`);
        at full access, which Codex holds nothing of, wherever the fence is put up at all --
        around Codex on this Linux or Mac, or drawn on the machine its turns land on.

        Args:
          sandbox: The sandbox.

        Returns:
          Whether it is held so.
        """
        fence = self.config.fence
        if fence is None or fence.open or self.holds(fence):
            return False
        if sandbox in _SANDBOXED:
            return _abroad(self.config, sandbox)
        if self.config.machine is None:
            return sys.platform in ("darwin", "linux")
        return bool(fence.drawn)

    def confines(self) -> bool:
        """Whether Codex's own sandbox is all that holds this agent's fence.

        Where it holds it natively (:meth:`holds`), and where the sandbox the agent wants is
        one no fence around Codex holds (:meth:`outside`) -- a `read-only` thread on another
        machine the fence is not drawn on. Then no wider sandbox will do, and nothing it asks
        to leave that sandbox for is granted (:meth:`grants`).
        """
        return self.config.fence is not None and not self.outside(
            str(self.wants().get("sandbox"))
        )

    def grants(self) -> bool:
        """Whether what this agent asks for is granted, unless a hook refuses it.

        Where it has a fence, which holds what is granted -- but not where Codex's own sandbox
        is the only thing holding it (:meth:`confines`) and Humanize asked only because the
        requirements forbid `never`: there a yes is a command run outside everything that
        holds the fence. A policy the config asks for is the flow's, whose hook decides.
        """
        return self.config.fence is not None and (self._asks() or not self.confines())

    def _native(self) -> bool:
        """Whether this agent's turns are taken by the target's own Codex, asked without starting.

        The anchor says so once the machine is up. Before that only an anchor named outright
        can, which is the one way a turn is placed natively; a machine this agent brings up
        itself is supervised from here.
        """
        from hmz.harnessdrivers.engine import AnchoredConfig

        if self._anchor is not None:
            return self._anchor.native
        machine = self.config.machine
        return isinstance(machine, AnchoredConfig) and machine.anchor.native

    def _argv(self, offering: tuple[str, ...]) -> list[str]:
        """The command that starts one more app server for this agent.

        Args:
          offering: The names of the flow's own callbacks this server is to be told about,
            read by the caller so that the deciding and the starting see one list.

        Returns:
          The command, before whatever the agent's provider and anchor wrap it in.
        """
        argv = ["codex", "app-server"]
        if getattr(self.config, "strict_config", False):
            # First, because it decides how every `-c` after it is read. Off unless the
            # flow asked, which is what a bare app server does: it is the person at this
            # machine's `config.toml` this would also refuse, and theirs is not ours to fail.
            argv += ["--strict-config"]
        if not self.goals_enabled:
            # Per server rather than in config, so this flow changes no other Codex
            # session belonging to the user.
            argv += ["--disable", "goals"]
        if not self.config.memory:
            # Per server too, by both its names, its threads none a memory is drawn from.
            for name in _MEMORIES:
                argv += ["--disable", name]
            argv += ["-c", f"{_DRAWN}=false"]
        fence = self.config.fence
        offline = fence is not None and not fence.online
        features = getattr(self.config, "features", ())
        for name, on in features:
            # The rest of Codex's own switches, beside the one goals is. `codex features
            # list` is where the names and the defaults come from, and nothing is said here
            # for a feature nobody named -- so an agent configured with none of them starts
            # a server at exactly the defaults that command prints.
            if not (offline and name in (_APPS, _SYSTEM_PROXY)):
                argv += ["--enable" if on else "--disable", name]
        if offline:
            # Off whatever the flow said of it, for the reason the web search is below.
            argv += ["--disable", _APPS]
            # And this, so that the proxy the fence hands it is the one it goes through --
            # where this machine's Codex is the one started: a native one is the target's,
            # whose features `codex features list` here does not say, and a name it does not
            # know would keep it from starting. Left out there, the fence still cuts what a
            # system proxy would reach.
            if not self._native() and _offered(_SYSTEM_PROXY):
                argv += ["--disable", _SYSTEM_PROXY]
        sandboxed = sandboxing(fence).get("sandbox")
        if (
            self.config.machine is None
            and _LANDLOCK not in dict(features)
            and (
                (fence is not None and not self.natively(fence).open)
                or (sandboxed in _SANDBOXED and _landlocked())
            )
        ):
            # Inside the fence, whatever it writes: a process Landlock holds may not mount
            # anything, and bubblewrap cannot build its sandbox without mounting, so there it
            # fails wherever it runs -- in the sandbox asked for, or in the one a Codex whose
            # requirements forbid full access steps a thread down to. Outside it, in a sandbox
            # Codex holds itself, where this machine lends bubblewrap no user namespace.
            # Either way a `read-only` thread would otherwise refuse every command it holds.
            # Not said where the flow named the feature either way, nor for a turn that lands
            # on another machine, whose sandbox is that machine's to start.
            argv += ["--enable", _LANDLOCK]
        if (
            self.config.machine is not None
            and not self._native()
            and _SHELL_SNAPSHOT not in dict(features)
        ):
            # Off where this Codex is supervised and its commands land on another machine,
            # which would be asked to read a capture kept in this one's home. A Codex that is
            # the target's own keeps its home there and captures there too.
            argv += ["--disable", _SHELL_SNAPSHOT]
        # Off where the fence cuts the network, whatever `web_search` says: the one tool the
        # fence cannot stop, left on beside a network it has cut, would be the network.
        searching = False if offline else self.config.web_search
        if searching is not None:
            # Said in both directions, and as the top-level `web_search` mode rather than
            # `tools.web_search`: on codex-cli 0.153.4 a bare Codex searches -- its default
            # mode is `cached` -- and a turn told `-c tools.web_search=false` was seen to
            # search all the same, where the same turn told `-c web_search="disabled"` said
            # it had no such tool. The web search is run by the model's own API rather than
            # by a process here, so no fence around the CLI can stop it: this is the only
            # thing that does. `live` is the other direction, being what an agent that may
            # search is asked to do. Neither where nobody said one: an agent no flow was
            # asked about starts a server told nothing about searching at all, which leaves
            # it wherever the person at this machine's `config.toml` leaves it.
            mode = "live" if searching else "disabled"
            argv += ["-c", f'web_search="{mode}"']
        # Which is what `--listen stdio://` already is on 0.153.4, so this changes nothing
        # about how the server behaves -- it is said because this client can speak over one
        # transport and no other, and a default is a thing a CLI is free to move. A day when
        # it moves is a day this line is the difference between a clear refusal of a flag and
        # an app server listening on a socket nothing here is reading.
        argv += ["--stdio"]
        for key, value in getattr(self.config, "overrides", ()):
            # The same `-c` Codex's own client takes, scoped to this server: a
            # window asked for here is this agent's, and the user's config.toml is
            # left exactly as it was.
            argv += ["-c", f"{key}={value}"]
        if offering:
            # The flow's own callbacks, as the one thing Codex takes a tool it was
            # not shipped with on. Scoped to this server for the reason the overrides
            # are: nothing of the user's `config.toml` is written, and no other Codex
            # they are running is told about a tool that belongs to this flow.
            held = self.toolbox.command()
            argv += [
                "-c",
                f"mcp_servers.humanize.command={json.dumps(held[0])}",
                "-c",
                f"mcp_servers.humanize.args={json.dumps(held[1:])}",
                # Codex hands a server only the variables it names, and the bridge finds its
                # turn by this one (`coganchor(1)`, `--callbacks`).
                "-c",
                'mcp_servers.humanize.env_vars=["HMZ_CALLBACK"]',
            ]
        # And no hook table, which is the one thing this same `-c` will not carry. Codex has
        # one -- `hooks.pre_tool_use` takes a matcher and a command, and a table given here is
        # a source it knows by name -- but a hook is not run until it has been trusted, and
        # trust is a hash written into `hooks.state` in the user's own `config.toml`. The two
        # ways past it are a review screen in the TUI, where nobody is sitting, and
        # `--dangerously-bypass-hook-trust`, which `codex exec` takes and `codex app-server`
        # -- the one transport every turn here is driven over -- does not. So the only route
        # left is writing that hash into their config.toml, which is the thing this layer
        # exists not to do. Codex keeps the gate it already has: `PERMISSION_REQUEST` comes
        # over this same app server, and a hook hung there refuses a tool and is waited on.
        #
        # Last checked against codex-cli 0.153.4, where `hooks` is a stable feature that is on,
        # `codex exec --help` lists `--dangerously-bypass-hook-trust` and `codex app-server
        # --help` does not -- so it is still the whole of the reason, and a reader with a newer
        # Codex in front of them has a version to compare against and two `--help` to run.
        return argv

    def stop(self) -> None:
        """Takes no further turn, and takes down the servers a turn under way is waiting on.

        The servers first, so that closing the sessions never waits on one, and again after,
        for one a session started while they closed. Said to be stopped before either, so
        that a turn whose server goes down under it reads as stopped rather than as failed.
        """
        self._stopped = True
        self._down()
        super().stop()
        self._down()

    def _down(self) -> None:
        """Takes down every server this agent owns, one let go of from dispatch included.

        A server an account or a list of callbacks has since moved the agent off may still be
        carrying a turn (:meth:`_knowing`), and a cut or the watchdog putting the transport
        down means that turn as much as one on a server dispatch would hand out now.

        Taken under the lock they are started under and stopped outside it: a session on
        another thread may be starting one while this runs, and a list read twice would either
        stop that one or leave it running with nothing holding it.
        """
        with self._serving:
            servers = list(self._owned)
            self._servers = []
        _stop_all(servers)
        with self._serving:
            self._forget_stopped()

    def _forget_stopped(self) -> None:
        """Lets go of the servers seen down, held with :attr:`_serving`.

        Pruned in place: the list is the one the finalizer holds.
        """
        self._owned[:] = [one for one in self._owned if not one._stopped]

    def new(self, cwd: str | os.PathLike[str] | None = None) -> CodexSession:
        """Opens a new Codex session, in the directory it is given or in this one."""
        return CodexSession(self, cwd)
