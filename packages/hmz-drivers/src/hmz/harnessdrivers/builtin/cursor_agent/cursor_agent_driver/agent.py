"""Cursor Agent: one run of `cursor-agent --print` per turn, read as the NDJSON it answers in.

Its command line says the whole of what an agent is configured with -- which model, how hard
it thinks, what it may reach for, which chat to carry on -- so a turn is one run of it rather
than a conversation held open on a server.

How hard it thinks is not a flag, and on a signed-in account it is not a bracket either.
Cursor writes the rung into the model's own id -- `gpt-5.2-low` is listed beside `gpt-5.2`,
`claude-opus-5-low` beside `claude-opus-5-high` -- and an account asked for the parameter its
`--help` still documents answers `Cannot use this model: gpt-5.2[effort=low]` and prints that
list back, on a bare name and on one already carrying a rung alike. Asking to be served
quickly is the same suffix, `composer-2.5-fast` being that model on the faster service, which
is why this backend can express a service tier at all. So the id a turn asks for is built out
of the name and checked against what this account said it runs, and a combination it does not
list is refused here rather than spent finding out there. A model named with a bracket already
is taken exactly as it was written: a flow that spelled out its own parameters meant them, and
which accounts still take them is not this driver's to decide.

Cursor became Grok Build on 2026-11-30, and the `cursor-agent` on a machine may now be Grok
Build's binary (:func:`grok_backed`): its installer from 2.0.9 on, and `cursor-agent update
--channel grok`, link `cursor-agent` into `~/.grok`. That one takes every flag Cursor's did, but
lists no id with a rung in it and is asked for the rung with `--effort` (grok 2.0.13 refuses one
a model has not got before the turn starts, naming the ones it has), and for the faster service
with the bracket it documents, `composer-2.5[fast=true]`. Its stream is the same but for three
things: every tool other than a read and a shell command is written under `function`, with
the tool's `name` and its `arguments` as a JSON string; its task tool is `spawn_subagent`; and a
run that does not finish writes no `result` line and says why on stderr alone. Its sign-in and
sessions are Grok Build's, under `~/.grok`.

What `--output-format stream-json` writes on stdout is a protocol rather than the agent
talking: one JSON object a line, tagged by `type`, opening on the `system` line that names the
chat and ending on the `result` that carries the answer. That last line says what the turn
cost as well, under `usage`, with the cache counted beside the input rather than inside it --
the same reckoning as everywhere else here. A turn whose model said nothing about tokens
writes no `usage` at all, and is counted for nothing rather than guessed at.

A fence is held from outside, all of it, and its own sandbox is left out of it. That sandbox
is `cursorsandbox`, a helper shipped beside the CLI, and three things keep it from holding a
fence. It is put around the shell commands a turn runs and nothing else: the CLI's own
process -- whose tools read and write files themselves -- and the MCP servers it starts are
outside it. It opens a user namespace before it does anything, Landlock included, so on a
machine that gives an unprivileged process none it does not start at all. And what it is
told is a file written under `~/.cursor` or the workspace's own `.cursor`, which is somebody
else's to write. So Cursor is fenced as every CLI with no sandbox is, from outside.

Except for the network, which cannot be cut around it at all, and so a fence that cuts it is
refused. Its web search and web fetch are not run here: the model asks for them and Cursor's
own servers run them, reached through the same `*.cursor.sh` hosts the model is at -- so a
proxy letting the model through lets them through too, and cannot tell one request from the
other. Nothing a driver owns switches them off. Its command line has no flag for it, and the
permission rules that could deny them are `~/.cursor/cli-config.json`, the person at this
machine's file. The one knob in the bundle that rejects them, `CURSOR_FORCED_SHELL_EGRESS`, is
an internal one for Cursor's cloud workers: it also forces every shell command into
`cursorsandbox`, which does not start where no user namespace can be opened, and it only
rejects what the server asks the client about first. A turn at a permission granting no
network would reach the web through Cursor all the same, so rather than run wider than it
was told, the agent is refused and the permission is to grant network=True.

In a chat every line is said as text, with no catalog of native input: a turn is one
`cursor-agent --print`, whose prompt is the words of the turn. Its `/` commands, `@` file picker
and `!` shell mode are its interactive interface's, and print mode has no flag for any of them
nor documents reading them out of the prompt, so none is reachable from a run.

The flow's own callbacks reach it as an MCP server in the `mcp.json` of the virtual home each
turn is started in: the user-level file, which Cursor reads under the directory
`CURSOR_CONFIG_DIR` names and which goes through none of the per-project approval a
workspace's own `.cursor/mcp.json` does. So Humanize's server is the one let through, and a
workspace's servers are approved or not exactly as they were -- `--approve-mcps`, which
approves every one of them at once, is the only flag Cursor has for it and is left to
:attr:`CursorAgentConfig.approve_mcps`.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.host import named_merger
from hmz.harnessdrivers.engine import (
    EVERYWHERE,
    SUBAGENTS,
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Event,
    Failed,
    Moment,
    Unrecoverable,
    Unserved,
    Usage,
    backends,
    merged,
    models,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from pydantic import BaseModel

    from hmz.coganchor.types import Model
    from hmz.coganchor.types import (
        ReflectiveToolProtocol as ReflectiveTool,
    )
    from hmz.harnessdrivers.engine import (
        Fence,
    )

#: What the CLI is installed as. Its installer writes two names and this is the one that can
#: only be this CLI: `agent` is a name anything on a machine could have taken.
_COMMAND = "cursor-agent"

#: What a fenced turn is run with, whatever its fence writes, and said to no other turn, in
#: Cursor's own vocabulary:
#: `--force` is Run Everything, which asks nothing, and `--sandbox disabled` leaves Cursor's
#: own sandbox out of it. Its command line has no flag that withholds the tools that write
#: files while keeping the shell -- what it takes away is all or nothing, `--mode plan` and
#: `--mode ask`, each of which takes the shell too and holds a grant by a mode rather than by
#: what may be reached for -- so every tool is given and the fence holds the grant, refusing
#: whatever is written where it does not write. Its sandbox is off because it holds no part of
#: that fence (see the module) and because, under an anchor, the command it wraps is run on
#: the target while the wrapper opens its user namespace here, which this machine may not lend
#: and which holds nothing of the target either way.
#:
#: A turn nobody fenced, one driven by hand, is not given this or any other flag, and runs in
#: the posture `cursor-agent` keeps for a turn nobody has said anything about: what it asks
#: before, what it runs itself, which sandbox it opens in.
#:
#: What a team's admin may forbid of this is kept on Cursor's servers, set in its dashboard and
#: fetched with the sign-in as a run starts: no file on this machine says it and no command of
#: the CLI prints it, so it is found out by the run itself, before the turn reaches a model.
#: `--sandbox` is the flag's to say whatever the team's settings are.
_UNASKED = ("--force", "--sandbox", "disabled")

#: What `cursor-agent` exits on, before it has reached a model, when its team's admin has
#: switched off what a turn here runs at -- 2026.11.22's words, with what each switched off.
#: Neither has another mode to fall back to. A print run without `--force` declines whatever
#: it would have asked about, and its Auto-review has a model approve each call, so a team without
#: Run Everything has no turn here that is both
#: unattended and granted; and every turn here is a print run.
_FORBIDDEN = {
    "has disabled the 'Run Everything' option": "Run Everything (`--force`)",
    "has disabled headless Cursor CLI usage": "headless use (`--print`)",
}

#: The tools it starts a fleet of its own with, by the names its stream calls them. A turn
#: that reaches for one of these is a turn with agents under it, which is worth showing as
#: what it is rather than as another tool call. `spawn_subagent` is what Grok Build's
#: `cursor-agent` calls its task tool, under the `function` key every tool but a read and a
#: shell command is written under.
_SUBAGENTS = ("task", "subagent", "explore", "agent", "spawn_subagent")

#: What Grok Build's `cursor-agent` takes after `--effort` for each rung of the ladder whose
#: word it spells differently: one model's `extra-high` is everybody's `xhigh` there.
_GROK_RUNGS = {"extra-high": "xhigh"}

#: The rungs Grok Build's `cursor-agent` offers a model, hardest first, which its
#: `--list-models` does not say per model: the union of what grok 2.0.13 answers an unknown
#: `--effort` with -- `use one of: low, medium, high, xhigh, max` -- across a signed-in
#: Cursor account's catalogue. A model with fewer, or none (`composer-2.5`, `auto-smart`),
#: refuses the rest before the turn reaches it, in a sentence the failure carries.
GROK_EFFORTS = ("max", "xhigh", "high", "medium", "low")

#: How many of the last lines a turn wrote on stderr are kept as why it failed.
_HEARD = 20

#: The file under its home it reads the user's own MCP servers out of, which the virtual home
#: holds a copy of and a turn offering callbacks adds Humanize's server to.
_SERVERS = "mcp.json"

#: How much of a tool call fits on a row of a transcript.
_ROOM = 120

#: What Cursor writes on the end of an id to mean that same model served quickly, which is the
#: only spelling its service tier has now that the bracket is refused: `composer-2.5-fast` is
#: `composer-2.5` on the faster service and `gpt-5-low-fast` is that rung on it. Not a rung,
#: which is why it is here and not on the ladder of its profile (:mod:`.cursor_agent_driver`).
_FAST = "fast"

#: What each kind of token is called on the `usage` Cursor states at the end of a turn. The
#: input it states is already the whole of what went in less what was read from and written to
#: the cache, so these are four separate figures which together are the traffic -- and the
#: traffic is what a rate here measures, a cache read crossing the wire like anything else.
_KINDS = {
    "input": "inputTokens",
    "output": "outputTokens",
    "cache_read": "cacheReadTokens",
    "cache_write": "cacheWriteTokens",
}


def _about(given: dict[str, Any]) -> str:
    """What a tool was called with, as the one line a row of a transcript has room for.

    Args:
      given: The tool call's arguments, as Cursor sent them.

    Returns:
      The first thing in it that is words -- the path, the command, the query -- or "".
    """
    return next(
        (
            str(value)
            for value in given.values()
            if isinstance(value, str) and value.strip()
        ),
        "",
    )


def _called(said: dict[str, Any]) -> tuple[str, str]:
    """One tool call, as what was reached for and what with.

    Cursor names the tool by the key of the one object under `tool_call` -- `readToolCall`,
    `shellToolCall` -- and puts what it was called with under `args` inside it. Grok Build's
    `cursor-agent` keeps those two keys and writes every other tool under `function`, the
    tool's own name in `name` and what it was called with as a JSON string in `arguments`.

    Args:
      said: The `tool_call` line, as read.

    Returns:
      The tool's name and the one line about what it was called with.
    """
    call = cast("dict[str, Any]", said.get("tool_call") or {})
    named = next(iter(call), "tool")
    inside = cast("dict[str, Any]", call.get(named) or {})
    if named == "function":
        return str(inside.get("name") or "tool"), _about(_arguments(inside))
    given = cast("dict[str, Any]", inside.get("args") or {})
    return named.removesuffix("ToolCall") or "tool", _about(given)


def _arguments(inside: dict[str, Any]) -> dict[str, Any]:
    """What a `function` call was called with, which Grok Build writes as a JSON string.

    Args:
      inside: The object under `function`.

    Returns:
      The arguments, or nothing where they are not a JSON object.
    """
    raw: object = inside.get("arguments") or {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return cast("dict[str, Any]", raw) if isinstance(raw, dict) else {}


def grok_backed(found: str | None = None) -> bool:
    """Whether the `cursor-agent` this machine runs is Grok Build's rather than Cursor's own.

    Cursor became Grok Build on 2026-11-30, and Grok Build's installer (2.0.9 on) and
    `cursor-agent update --channel grok` both leave `cursor-agent` a link into Grok Build's
    install -- under `~/.grok`, its binary called `agent-host`. That binary takes every flag
    Cursor's did, but is asked for a rung with `--effort` rather than in the id, lists models
    in its own shape, and names tools its own way. Told by where the command resolves to,
    which runs nothing.

    Args:
      found: The command to ask about, or None for the `cursor-agent` on PATH.

    Returns:
      True where it resolves into Grok Build's install, False otherwise -- a Cursor CLI, or
      no `cursor-agent` at all.
    """
    found = found if found is not None else shutil.which(_COMMAND)
    if not found:
        return False
    real = Path(os.path.realpath(found))
    return ".grok" in real.parts or real.name.startswith(("agent-host", "grok"))


def _carried(model: str) -> str:
    """Which of Cursor's rungs this model's own id already says it runs at.

    Cursor lists both forms of a model side by side -- `gpt-5.2` and `gpt-5.2-low` -- so a
    name that has already answered must not be answered over: `gpt-5.2-low-low` is not an id
    anybody has, and `gpt-5.2-low` asked for `high` is a flow contradicting itself, which is
    the model's own word to settle rather than the effort's.

    The ladder is read off the one place it is written down rather than spelled again here,
    which is the same place :mod:`.listing` reads it to tell a listed id's rung
    from its model.

    Args:
      model: The model the agent is configured with, as `cursor-agent --list-models`
        lists it.

    Returns:
      The rung its name carries, hardest first where a name could read as two, and "" for a
      name that carries none.
    """
    profile = backends.named(_COMMAND)
    efforts = profile.efforts if profile is not None else ()
    # A rung is a stretch of the name rather than the end of it: `gpt-5-low-fast` is the `low`
    # model asked for over the faster service, and `-fast` is not a rung.
    return next((rung for rung in efforts if f"-{rung}-" in f"-{model}-"), "")


def _listed(account: str) -> tuple[Model, ...]:
    """Every model one account was last offered, which a built id is checked against.

    Read where it is wanted rather than kept from the first time: a catalogue is a file
    somebody asks for again with `Refresh models` while a run is going, and a check holding the
    list from before that would go on refusing a model this account has had all along. One
    file read, beside a process being started.

    Args:
      account: The account, by the name its provider was made under, or "" for the CLI as
        whoever is at this machine already runs it.

    Returns:
      The models, in the order the account gave them, and nothing at all where nobody has asked
      this account yet or where what was kept cannot be read -- which is a list to fill
      rather than a turn to stop, Cursor itself being about to answer either way.
    """
    try:
        return tuple(models.offered(_COMMAND, account))
    except (OSError, ValueError):
        return ()


def _asked(account: str) -> tuple[bool, tuple[str, ...]]:
    """Which `cursor-agent` a turn is put to, and the ids a built one is checked against.

    Grok Build's where the command resolves into its install (:func:`grok_backed`), and
    where the catalogue this account last gave was Grok Build's too -- every model at the
    one ladder :mod:`.listing` offers its list at, which Cursor's own never gives, its
    `auto` having no rung at all. So a `cursor-agent` that is Grok Build's behind a wrapper
    of somebody's is still asked as one, once its models have been listed.

    Args:
      account: The account, as :func:`_listed` takes it.

    Returns:
      Whether it is Grok Build's, and the ids to check against -- none for Grok Build's,
      whose list names no id with a rung or a tier in it.
    """
    offered = _listed(account)
    if grok_backed() or (
        offered and all(one.efforts == GROK_EFFORTS for one in offered)
    ):
        return True, ()
    return False, tuple(one.name for one in offered)


def spelled(
    model: str,
    effort: str,
    *,
    fast: bool,
    listed: tuple[str, ...],
    grok: bool = False,
) -> str:
    """One model as this account is asked for it, the rung and the tier written into its id.

    Cursor spells both in the name. `cursor-agent --list-models` lists `gpt-5.2`,
    `gpt-5.2-low`, `gpt-5.2-high` and `gpt-5.2-xhigh` side by side, and `composer-2.5-fast`
    is that model on the faster service; the bracket its own `--help` documents is refused
    outright by a signed-in account, on a bare name and on one already carrying a rung
    alike. So what goes after `--model` is an id out of that list, made by writing on what
    the name has not already said -- and a model written with a bracket by whoever
    configured it is left exactly as it is, that being a flow which spelled out its own
    parameters and meant them.

    Which combinations exist is the account's to say and not this driver's to guess.
    `gpt-5.2-low` is listed and `gpt-5.2-medium` is not; `composer-2.5` and `auto` have no rung
    form at all and run at whatever Cursor gives them. So the id this builds is checked against
    the catalogue Humanize last took from this account, and one that account lists no such
    thing for is refused here -- naming what it does list for that model -- rather than spent
    on a turn that comes back `Cannot use this model`. Refused rather than quietly dropped:
    an effort a flow chose being silently no effort at all is the setting that lies.

    What the catalogue says nothing about is not refused. An account nobody has asked yet has
    an empty list and one asked before the vendor moved has a wrong one, and neither is a
    reason to withhold a rung somebody asked for: that id goes out as it was built and Cursor
    answers it with its own list, which is the `unlisted` failure Humanize already tells a
    person how to fix.

    Args:
      model: The model, as the agent was configured with it.
      effort: How hard it is to think, or "" to leave the model wherever its own id has it.
      fast: Whether to ask for the faster service.
      listed: Every id this account was last offered, and nothing at all where nobody has
        asked it yet.
      grok: Whether the `cursor-agent` asked is Grok Build's (:func:`grok_backed`), whose
        list names no id with a rung or a tier in it: the rung goes after `--effort`
        (:func:`effort_flag`) and the tier in the bracket it documents, `[fast=true]`, so
        the id is the model as it was configured and nothing is checked against the list.

    Returns:
      What to put after `--model`, which is the model itself where there was nothing to add.

    Raises:
      Unserved: If the account lists this model and not the id the rung or the tier makes of
        it -- an effort it has no variant for, a service it is not served on. It names all
        three, because the id is all three spelled together and no one of them is the one at
        fault: `sonnet-4.5` and `high` are each offered, and `sonnet-4.5-high` may not be.
    """
    if "[" in model:
        return model
    if grok:
        return (
            f"{model}[fast=true]" if fast and not model.endswith(f"-{_FAST}") else model
        )
    wanted = model
    if effort and not _carried(model):
        wanted = f"{wanted}-{effort}"
    if fast and not wanted.endswith(f"-{_FAST}"):
        wanted = f"{wanted}-{_FAST}"
    if wanted == model or wanted in listed or model not in listed:
        return wanted
    kin = [one for one in listed if one.startswith(f"{model}-")]
    runs = ", ".join(kin) if kin else "itself alone, at whatever Cursor gives it"
    raise Unserved(f"{_COMMAND} lists no {wanted}: this account runs {model} as {runs}")


def effort_flag(model: str, effort: str, *, grok: bool) -> tuple[str, ...]:
    """What a turn says its rung with, beside the id :func:`spelled` built.

    Args:
      model: The model, as the agent was configured with it.
      effort: How hard it is to think, or "".
      grok: Whether the `cursor-agent` asked is Grok Build's (:func:`grok_backed`).

    Returns:
      `--effort` and the rung for Grok Build's, where there is a rung the model's own name
      does not already carry and no bracket of the flow's own; nothing for Cursor's, whose
      rung is in the id.
    """
    if not grok or not effort or "[" in model or _carried(model):
        return ()
    return ("--effort", _GROK_RUNGS.get(effort, effort))


@named_merger("cursor-agent:servers")
def _served(
    home: Path,
    given: dict[str, Any],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """Puts the flow's callbacks among the user's MCP servers, in a virtual home's `mcp.json`.

    The home's `mcp.json` is a copy of the user's own (:attr:`~hmz.harnessdrivers.Profile.
    rewrites`), made only where the agent may read theirs, and theirs is never written. Their
    servers stay, bar one of the same name as Humanize's, which this one stands in for while the
    run lasts. A server here is the user's level, which Cursor runs with no per-project
    approval, so nothing of a workspace's own is approved by it.

    Args:
      home: The virtual home, whose copy is not there for a user with no file of their own or
        one the agent may not read.
      given: The servers to add, by name, as :meth:`~hmz.harnessdrivers.engine.Toolbox.config`
        says them under `mcpServers`.
      readable: What the agent may read, which this merge has no need to ask.
      writable: What it may write, which it has no need to ask either.

    Raises:
      Unrecoverable: If the user's `mcp.json` is there and is not a JSON object whose
        `mcpServers` is one. Refused rather than written over: Cursor reads a file it cannot
        parse as no servers at all, so a turn run against it would be run without theirs.
    """
    del readable, writable
    at = home / _SERVERS
    try:
        raw: object = json.loads(at.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raw = {}
    except (OSError, UnicodeError, ValueError) as unread:
        said = (
            f"{_COMMAND}: the user's {_SERVERS} cannot be read as JSON ({unread}), so the "
            "flow's own tools cannot be added to a copy of it"
        )
        raise Unrecoverable(1, [_COMMAND], "", said) from unread
    held = cast("dict[str, Any]", raw) if isinstance(raw, dict) else None
    theirs: object = {} if held is None else held.get("mcpServers") or {}
    if held is None or not isinstance(theirs, dict):
        said = f"{_COMMAND}: the user's {_SERVERS} is not a JSON object of mcpServers"
        raise Unrecoverable(1, [_COMMAND], "", said)
    held["mcpServers"] = cast("dict[str, Any]", theirs) | given
    # Unlinked first all the same, so that whatever is there, what is written is the home's.
    at.unlink(missing_ok=True)
    at.write_text(json.dumps(held, indent=2) + "\n", encoding="utf-8")


def _unasked(config: AgentConfig) -> None:
    """Refuses the flow's callbacks to an agent whose turns are not run asking nothing.

    A turn nobody fenced is given none of :data:`_UNASKED`, and a print run without `--force`
    declines whatever it would have asked about -- an MCP tool among them, unless the user's
    own permission rules happen to allow it. So the model would be shown the flow's tools and
    refused each call of them, which is a flow quietly not doing what it says.

    Args:
      config: What the agent is configured with.

    Raises:
      Unserved: If it is held to no fence.
    """
    if config.fence is None:
        raise Unserved(
            f"{_COMMAND}: a turn held to no permission is not run with --force, and a print "
            "run without it declines every MCP tool call it would have asked about, the "
            "flow's own tools among them; give this agent a permission to offer it tools"
        )


class CursorSession(CommandSessionBase):
    """A Cursor chat, resumed by the id its first turn reported.

    The id is minted by `cursor-agent` as the chat opens and stated on the first line it
    writes, so it is read back out of the turn that opened it and given to every turn after --
    which is what keeps the conversation one conversation rather than a new one per run.
    """

    #: What it writes on stdout is the turn as events rather than the agent talking.
    protocol: ClassVar[bool] = True

    #: The flow's callbacks reach it as an MCP server of the user level, in the virtual home
    #: every turn is started in (:func:`_served`).
    takes_tools: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has run no turn yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: What the agent has said so far in the turn now running, and what went wrong with it
        #: if anything did. Cursor states each complete message once, between tool calls.
        self._said: list[str] = []
        self._failed: str | None = None
        #: Whether the turn now running has written the `result` line it ends on, and what it
        #: has said on stderr. Grok Build's `cursor-agent` writes no `result` for a run that
        #: did not finish and says why on stderr alone, so a stream without one is a turn
        #: that failed for the reason stderr gives.
        self._ended = False
        self._complained: list[str] = []
        #: Which tool calls have been shown, a call being stated twice -- once as it starts
        #: and once as it comes back -- and a row per status being a transcript of statuses.
        self._shown: set[str] = set()
        #: What the turn now running has cost, as the whole of it and as the kinds it went
        #: on. Stated once, on the line the turn ends on: Cursor says nothing about tokens
        #: while a turn is still running, so the two are set there and nowhere else.
        self._spent = 0
        self._costing = Usage()
        #: Whether this turn asked for its words as they were written, and what has arrived
        #: that way since the last whole message. Cursor writes both when it was asked for
        #: pieces -- a line apiece and, at each tool call and at the end, the message those
        #: pieces came to -- so the whole message is the pieces again rather than more of the
        #: turn, and is dropped where it is exactly them.
        self._partial = False
        self._arriving = ""

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        """Builds the `cursor-agent --print` one turn is.

        Args:
          prompt: The input prompt for this turn.

        Returns:
          The command, and None because the prompt is inside it: Cursor takes it as an
          argument and reads nothing off a piped stdin.
        """
        self._said, self._failed, self._shown = [], None, set()
        self._spent, self._costing, self._arriving = 0, Usage(), ""
        self._ended, self._complained = False, []
        configured = self._agent.config
        self._partial = bool(getattr(configured, "partial_output", False))
        grok, listed = _asked(self._agent.node().name)
        model = spelled(
            configured.model,
            self.effort,
            fast=configured.service_tier == _FAST,
            listed=listed,
            grok=grok,
        )
        argv = [
            _COMMAND,
            "--print",
            "--output-format",
            "stream-json",
            "--model",
            model,
            *effort_flag(configured.model, self.effort, grok=grok),
            # The workspace it works in is a session's rather than a run's, and Cursor takes
            # it as a flag rather than reading the directory it was started in. Said as the
            # directory on the machine `cursor-agent` runs on: work on another machine is
            # worked on here in its copy, and the far path is one this machine may not have.
            "--workspace",
            self._workspace(),
            *(_UNASKED if configured.fence is not None else ()),
        ]
        if getattr(configured, "trust", True):
            # It asks before it trusts a workspace it has not seen, and there is nobody at a
            # headless turn to answer: a turn that waited on that would be a flow that stopped.
            argv.append("--trust")
        if self._partial:
            argv.append("--stream-partial-output")
        if getattr(configured, "approve_mcps", False):
            argv.append("--approve-mcps")
        for directory in getattr(configured, "add_dirs", ()):
            argv += ["--add-dir", str(directory)]
        if self._id is not None:
            # Written onto the flag: its own argument is optional -- `--resume` with nothing
            # after it means the latest chat -- so a value given separately would be read as
            # the prompt.
            argv.append(f"--resume={self._id}")
        # After `--`, so that a prompt opening with a dash is a prompt rather than a flag.
        return [*argv, "--", prompt], None

    def offers(self, tools: Iterable[ReflectiveTool] | None) -> None:
        """Says which of the flow's callbacks the agent may reach for, as every session does.

        Raises:
          Unserved: If the agent is held to no fence (:func:`_unasked`).
        """
        if tools:
            _unasked(self._agent.config)
        super().offers(tools)

    def _merges(self) -> tuple[tuple[str, str], ...]:
        """The flow's callbacks, for the `mcp.json` of the home this turn is started in.

        Asked every turn, each being a process of its own in a home built for it: so a tool
        offered or taken back between two turns is in front of the next one, and a turn with
        nothing offered adds nothing to the copy of the user's file.

        Raises:
          Unserved: If callbacks are offered and the agent has since been configured with no
            fence (:func:`_unasked`).
        """
        box = self._agent.toolbox
        if not box.offered():
            return ()
        _unasked(self._agent.config)
        return (merged(_served, box.config()["mcpServers"]),)

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Takes one turn, failing it for good where the team's admin forbade how it runs.

        Cursor says so as it starts, before the turn reaches a model, and tells the person to
        run it some other way -- which is Humanize's to decide rather than theirs, and which
        no other try of the same agent decides differently (:data:`_FORBIDDEN`).

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, or None to take what the agent says.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          Unrecoverable: If the team's admin switched off Run Everything for a fenced turn,
            or headless use for any.
          Failed: If the turn failed for anything else.
        """
        try:
            yield from super()._stream(prompt, schema=schema)
        except Failed as failed:
            said = f"{failed.stderr or ''}{failed.output or ''}"
            forbidden = [one for words, one in _FORBIDDEN.items() if words in said]
            if not forbidden:
                raise
            raise Unrecoverable(
                failed.returncode,
                failed.cmd,
                failed.output,
                f"{_COMMAND}: this Cursor team's admin has switched off "
                f"{' and '.join(forbidden)}, without which no turn of it runs unattended "
                "with what it asks for granted; ask the admin to switch it back on, or give "
                "this agent another harness",
            ) from failed

    def _reads(self, line: str, *, error: bool) -> Iterator[Event]:
        """Reads one line Cursor wrote, as the things it says the agent did.

        Args:
          line: The line, as written.
          error: Whether it came from stderr, which is its own warnings rather than the turn
            -- kept for a failed turn's diagnostic and shown nowhere.

        Yields:
          What it said, which is nothing for a line saying nothing worth showing.
        """
        if error:
            if line.strip():
                # The last few lines, which is where a run says why it stopped.
                self._complained = [*self._complained[-(_HEARD - 1) :], line.rstrip()]
            return
        try:
            loaded: object = json.loads(line)
        except json.JSONDecodeError:
            return  # not ours: it prints the odd plain line among the JSON
        if not isinstance(loaded, dict):
            return  # JSON, but not an event: nothing to read a kind off
        said = cast("dict[str, Any]", loaded)
        kind = str(said.get("type") or "")
        if kind == "system" and said.get("session_id"):
            # Noted, not taken: this is the first line out, said before anything can go
            # wrong, and a chat is only opened by a turn that lands in it. But the run's from
            # here, whose log this is from its first line whether or not the turn lands.
            if self._id is None:
                self._tells(str(said["session_id"]))
        elif kind == "assistant":
            message = cast("dict[str, Any]", said.get("message") or {})
            for raw in cast("list[Any]", message.get("content") or []):
                part = cast("dict[str, Any]", raw)
                if part.get("type") != "text":
                    continue
                words = str(part.get("text") or "")
                if self._partial and words == self._arriving:
                    # The pieces gathered up rather than more of the turn. Cursor states
                    # what it has streamed as a whole message at each tool call and at
                    # the end, so a turn asked for both would say everything twice.
                    self._arriving = ""
                    continue
                if self._partial:
                    # Every piece, the blank ones included: the paragraph breaks between
                    # two pieces are in the message they are gathered into, so a tally that
                    # left them out would never match it again and every message after the
                    # first blank would arrive twice.
                    self._arriving += words
                if not words.strip():
                    continue
                self._said.append(words)
                yield Event(kind="text", text=words)
        elif kind == "tool_call" and said.get("subtype") == "started":
            marked = str(said.get("call_id") or "")
            if marked in self._shown:
                return
            self._shown.add(marked)
            named, about = _called(said)
            if named.lower() in _SUBAGENTS:
                # A fleet of its own rather than another tool: what is under this turn is
                # agents, and whatever is watching draws them as agents.
                yield Event(
                    kind="subagent",
                    text=f"{named} {about}".strip()[:_ROOM],
                    whose=marked,
                )
                return
            yield Event(kind="tool", text=f"{named} {about}".strip()[:_ROOM])
        elif kind == "tool_call" and said.get("subtype") == "completed":
            named, about = _called(said)
            if named.lower() in _SUBAGENTS:
                yield Event(
                    kind="subagent-ends",
                    text=f"{named} {about}".strip()[:_ROOM],
                    whose=str(said.get("call_id") or ""),
                )
        elif kind == "result":
            self._ended = True
            self._counts(cast("dict[str, Any]", said.get("usage") or {}))
            if said.get("is_error") or said.get("subtype") not in (None, "success"):
                self._failed = str(said.get("result") or "") or json.dumps(said)
            elif said.get("result"):
                # What it answers with is the whole of the turn, stated again at the end. It
                # is what the messages already came to, so it stands in for them rather than
                # being added to them.
                self._said = [str(said["result"])]

    def _counts(self, usage: dict[str, Any]) -> None:
        """Takes what Cursor says the turn cost, off the line it ends on.

        Once, at the end, rather than as the turn goes: Cursor states the whole turn's
        spending on the `result` line and says nothing about tokens before it. So a rate read
        while this turn is still running is the rate of the turns before it, which is the
        backend's doing rather than this driver's to make up -- a figure invented between the
        lines that carry one would be worse than the one that is honestly late.

        Args:
          usage: The `usage` object, as read, which is empty for a turn whose model said
            nothing about what it spent.
        """
        counted = Usage(
            {
                kind: float(usage.get(named) or 0)
                for kind, named in _KINDS.items()
                if usage.get(named)
            }
        )
        if not counted.total:
            return
        self._spent += int(counted.total)
        self._costing = self._costing + counted
        self._spends(counted)

    def _result(self, transcript: str) -> Event:
        """The turn's answer, out of the lines it wrote.

        Args:
          transcript: The whole of stdout, already read line by line.

        Returns:
          The `result` the turn ends on.

        Raises:
          subprocess.CalledProcessError: If the turn failed. Cursor says so on the line it
            ends on as well as in its exit status, and a loop fed that as an answer would be
            running on it as the work of the turn.
        """
        said = "".join(self._said)
        if self._failed is not None:
            raise Failed(1, [_COMMAND], said, self._failed)
        if not transcript.strip():
            raise Failed(1, [_COMMAND], "", f"{_COMMAND} said nothing at all")
        if not self._ended:
            # A run that did not finish, which Grok Build's `cursor-agent` says only on
            # stderr: what it wrote there is the reason, and the answer so far is not one.
            why = "\n".join(self._complained) or f"{_COMMAND} ended without a result"
            raise Failed(1, [_COMMAND], said, why)
        return Event(
            kind="result",
            text=said.strip(),
            tokens={self._agent.config.model: self._spent} if self._spent > 0 else {},
            spent=self._costing,
        )

    def _read_session_id(self, transcript: str) -> str:
        """Reads back the chat Cursor opened, which the line it opens on names.

        Args:
          transcript: Everything the turn printed.

        Returns:
          The chat's id.

        Raises:
          ValueError: If nothing the turn wrote names one, which is a turn that landed
            somewhere nobody can find again.
        """
        for line in transcript.splitlines():
            try:
                said: object = json.loads(line)
            except ValueError:
                continue
            if isinstance(said, dict) and (
                named := cast("dict[str, Any]", said).get("session_id")
            ):
                return str(named)
        raise ValueError(f"{_COMMAND} named no chat")


@dataclass(frozen=True, kw_only=True)
class CursorAgentConfig(AgentConfig):
    """What Cursor Agent is configured with: the common settings, and four of its own.

    The model is written as Cursor writes it -- an id out of this account's own catalogue,
    which `cursor-agent --list-models` prints -- at the rung its name carries or at the bare
    name whose rung the common `effort` then writes on. One spelled with a bracket of its own is
    passed exactly as it stands and the effort beside it left alone, which is the only way
    left to reach a parameter this account may still take.

    Three of the four below sit where `cursor-agent` itself leaves them, so an agent nobody
    has said anything about runs the turn its own command line would have run. `trust` is the
    one that does not, and it is the one an unattended turn cannot afford to leave alone:
    pointed at a directory it has not worked in before, Cursor stops and asks whether it may,
    and there is nobody at a headless turn to answer. So it is answered here by default and
    left sayable all the same -- somebody *is* watching some flows.

    Attributes:
      trust: Whether to tell Cursor this workspace is trusted rather than let it ask. True,
        which is what keeps an unattended turn from stopping at a question nobody will
        answer; False hands the question back, and a turn nobody answers it for is a turn
        that waits.
      partial_output: Whether the agent's words arrive as it writes them rather than a
        message at a time. Off, as Cursor has it. On, it writes both -- a line per piece
        and, at each tool call and at the end, the message those pieces came to -- and the
        gathered message is dropped as it arrives, a turn said twice being no transcript of
        anything.
      approve_mcps: Whether every MCP server this workspace names is approved without being
        asked about. Off, as Cursor has it: which servers a turn may reach is the person at
        this machine's to decide, and a flow that means to decide it instead says so. The
        flow's own callbacks need none of it, being a server of the user level rather than
        the workspace's.
      add_dirs: Workspace roots beside the one the session was opened at, for a turn whose
        work is in more than one place. Empty, as Cursor has it.
    """

    trust: bool = True
    partial_output: bool = False
    approve_mcps: bool = False
    add_dirs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        super().__post_init__()
        if any(not str(one).strip() for one in self.add_dirs):
            raise ValueError("add_dirs must each name a directory")


class CursorAgent(AgentBase):
    """Cursor Agent, driven through its own command line, one run per turn."""

    #: Some of its models are listed twice, once as themselves and once with `-fast` on the
    #: end -- `composer-2.5-fast` -- which is the same thing every other backend here calls a
    #: service tier. `fast` is the one this can state exactly, and only for a model the
    #: account lists that way; the other writes nothing at all, and is Cursor's own answer
    #: rather than a promise that the faster service was not used.
    service_tiers = ("default", "fast")

    #: What the `usage` on its last line counts: the input, the output, and the cache read
    #: and written to -- four figures, the input already net of the other two.
    counts: ClassVar[frozenset[str]] = frozenset(_KINDS)

    #: Every moment a turn passes through, and the two about a fleet: its stream says when a
    #: turn starts an agent of its own and when that one has come back.
    moments: ClassVar[frozenset[Moment]] = EVERYWHERE | SUBAGENTS

    def _serves(self, config: AgentConfig) -> None:
        """Refuses a config this backend has no way of expressing, this account's list too.

        The three the base class refuses are about the CLI -- a rung nothing here has a word
        for, a tier it cannot send, a search it cannot switch off. This one is about the
        account, because on Cursor the rung is not something sent at all: it is part of the
        id, and which ids exist is the account's answer rather than the CLI's. `gpt-5.2` runs
        at `low`, `high` and `xhigh` and there is no `gpt-5.2-medium` to run; `composer-2.5`
        and `auto` have no rung form at all.

        Said here, where every other config this backend cannot express is said, so that a
        flow naming one is stopped before it spends a turn finding out -- and said again as
        the turn is built, since the rung is the one setting a flow may move after the agent
        was made, and a check only at construction is one that stops looking.

        Args:
          config: What the agent is to run at.

        Raises:
          Unserved: For the three the base class refuses, and for a model this account is
            offered that it is not offered at this rung or on this service.
        """
        super()._serves(config)
        self._check_model(config.model, config.effort)

    def _fixed_effort(self) -> str:
        return _carried(self.config.model)

    def _check_model(self, model: str, effort: str) -> None:
        grok, listed = _asked(self.config.provider)
        spelled(
            model,
            effort,
            fast=self.config.service_tier == _FAST,
            listed=listed,
            grok=grok,
        )

    def refuses(self, fence: Fence) -> str:
        """Every fence that cuts the network, wherever Cursor would run.

        Asked of the fence as it was written rather than of what it comes to once Cursor's own
        hosts are let through, because those hosts are exactly where its web tools run: see
        the module. A fence with no network is one this CLI would reach the web around.

        Args:
          fence: The fence this agent would be held to.

        Returns:
          Why, where the fence cuts the network; "" otherwise.
        """
        if fence.online:
            return ""
        return (
            f"{_COMMAND}: this permission cuts the network, and {_COMMAND}'s web search "
            "and web fetch run on Cursor's own servers, through the same hosts as its "
            "model, where nothing here can tell them apart or switch them off; grant "
            f"it network=True to use {_COMMAND}"
        )

    def natively(self, fence: Fence) -> Fence:
        """The whole fence, to be held from outside, with where Cursor keeps its sign-in.

        Nothing is enforced natively, for the reasons the module says. What is added is the
        one place a turn writes that the fence does not already grant: on Linux the sign-in
        is not under `~/.cursor` but in `auth.json` under the directory every program keeps
        its configuration in, and a token refreshed mid-turn is written back there. A home
        the fence only lets be read would fail that write, and the turn with it.

        Args:
          fence: The fence this agent is held to.

        Returns:
          `fence`, with that directory to write.
        """
        configs = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")  # noqa: PTH111
        return fence.granting(write=[os.path.join(configs, "cursor")])  # noqa: PTH118

    def new(self, cwd: str | os.PathLike[str] | None = None) -> CursorSession:
        """Opens a new Cursor chat, in the directory it is given or in this one."""
        return CursorSession(self, cwd)
