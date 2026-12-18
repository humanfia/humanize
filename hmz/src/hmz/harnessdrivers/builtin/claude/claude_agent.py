"""Claude Code: one ``claude --print`` held open, spoken to in JSON a line at a time.

The agent and the session of Humanize's own harness driver of Claude Code
(:mod:`hmz.harnessdrivers.builtin.claude.claude_driver`), written with the engine every harness
driver is written with (:mod:`hmz.harnessdrivers.engine`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers.engine import (
    DRAIN_SECONDS,
    EVERYWHERE,
    SUBAGENTS,
    WAITING,
    AgentBase,
    AgentConfig,
    Counting,
    Event,
    Failed,
    Gate,
    Moment,
    NativeCommand,
    Question,
    StreamSessionBase,
    Unrecoverable,
    Unserved,
    Usage,
    Watchdog,
    about,
    answers,
    arriving,
    backends,
    prices,
    run,
)

from . import claude_billing
from . import claude_records as records
from .background import Background
from .claude_settings import (
    MANAGED_MCP,
    POLICED,
    PROJECT,
    Unreadable,
    layered,
    managed,
    parsed,
    project_layers,
    ranked_managed,
    said,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from pydantic import BaseModel

    from hmz.harnessdrivers.engine import Fence

#: The tool Claude reaches for when it wants a person rather than a file. Its input is a list
#: of questions and its answer is that same input with the answers written into it, which is
#: what the permission prompt of an interactive Claude fills in.
_ASKS = "AskUserQuestion"

#: Noninteractive orchestration tools that can move work beyond the ordinary turn HMZ owns.
#: An agent whose goals are disabled remains able to use its ordinary permission-bound tools,
#: but cannot escape into a hidden goal, subagent, wakeup, or cron lifecycle.
#:
#: `Agent` is the name the subagent tool is registered under and `Task` is an alias of it, so
#: the name is the whole of what has to be said: a 2.1.272 given `--disallowedTools Agent`
#: reports neither spelling in the tool list of its `system/init`, which is the tool having
#: gone rather than one of its names. `Workflow` is the same escape arriving under a newer
#: one -- a script the model writes that Claude compiles and runs, forking agents of its own
#: in the background out of it -- so an agent refused the first is refused this too.
#:
#: Re-checked against 2.1.337 on 2026-12-10, which warns of a rule that names no tool it
#: has: the `system/init` of a turn run with all six in `--disallowedTools` lists none of
#: `Task`, `ScheduleWakeup`, `CronCreate`, `CronDelete`, `CronList` or `Workflow`, where a
#: turn without the rule lists every one, and says nothing on stderr.
_CONTINUATION_TOOLS = (
    "Agent",
    "ScheduleWakeup",
    "CronCreate",
    "CronDelete",
    "CronList",
    "Workflow",
)

#: The tools that reach the web, by the names Claude calls them. Both, because searching and
#: fetching are one question here: an agent told not to search the web that went on reading
#: whatever page it liked would be answering the same question the other way.
#:
#: Withheld where the answer is no and nowhere else. Silence is not a no: an agent nobody said
#: anything about is one Claude ships these two to, so a rule written for it would be Humanize
#: taking a tool away in the name of a question it was never asked.
#:
#: And withheld from an agent whose fence cuts the network, which is a no said another way --
#: and the one way a fence from outside cannot say it. `WebSearch` is a server tool: the
#: search is run by the model API, which is the one host such a fence still lets through, so
#: a 2.1.284 held offline by the wall alone searches the web and quotes what it found.
#: `WebFetch` fetches from Claude's own process and would be stopped at the proxy, but a tool
#: refused by rule is one the model is told it cannot use rather than one that fails on it.
_WEB_TOOLS = ("WebSearch", "WebFetch")

#: The tools Claude starts an agent of its own with. A turn that reaches for one of these has
#: agents under it rather than a tool running, which is worth saying as what it is: the id the
#: call was made under is what pairs the one that started with the result that ends it.
_FLEET = ("Task", "Agent")

#: The CLI normally backgrounds work. A flow opts in to waiting for it only
#: through an explicit false value in the account or inherited environment.
_BACKGROUND = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
_ENABLED = frozenset({"0", "false", "no", "off"})

#: One fixed limit across successive replies and tasks, from the first held
#: answer. A stop request can succeed without causing Claude to reply.
BACKGROUND_WAIT = 7800.0
BACKGROUND_CLEANUP = 15.0

#: Humanize falls back only where `agent.spec` says a turn may move to.
#: And a fresh session remembers nothing of the last: the `projects/` it shares with the run's
#: other sessions keeps transcripts to resume, not notes Claude would read into the next one.
_TURN_ENV = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_NO_MODEL_FALLBACK": "1",
}

_ALLOWED_TOOLS_MAX = 32

#: How long a directory spelled as a name may be before Claude cuts it short and tells it
#: apart from others cut the same way by a hash of the whole.
_PROJECT_MAX = 200


def _project(where: str) -> str:
    """A directory as Claude names the folder its conversations there are kept in.

    Every character that is not an ASCII letter or digit is a dash -- counted as Claude counts
    them, in UTF-16 code units, so a character outside the basic plane is two -- and a name
    longer than :data:`_PROJECT_MAX` is cut there and given the base-36 of a 32-bit string
    hash of the whole path. Read off Claude Code 2.1.282, where it is the one function that
    names a project directory.

    Args:
      where: The directory, absolute.

    Returns:
      The folder's name.
    """
    units = where.encode("utf-16-le")
    codes = [
        int.from_bytes(units[at : at + 2], "little") for at in range(0, len(units), 2)
    ]
    said = "".join(
        chr(code) if chr(code).isascii() and chr(code).isalnum() else "-"
        for code in codes
    )
    if len(said) <= _PROJECT_MAX:
        return said
    hashed = 0
    for code in codes:
        hashed = (hashed * 31 + code) & 0xFFFFFFFF
    if hashed >= 1 << 31:
        hashed -= 1 << 32
    return f"{said[:_PROJECT_MAX]}-{_base36(abs(hashed))}"


def _base36(number: int) -> str:
    """A non-negative number written in base 36, as JavaScript's `toString(36)` writes it."""
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    said = ""
    while True:
        number, digit = divmod(number, 36)
        said = digits[digit] + said
        if not number:
            return said


_ALLOWED_TOOL_RULE_MAX_CHARS = 4096

#: Reasons that leave an answer unfinished even when a broken intermediary labels the result
#: `success`. Claude normally keeps its own agent loop going for these rather than returning
#: them as the result of the whole turn.
_UNFINISHED = frozenset(
    {
        "max_tokens",
        "model_context_window_exceeded",
        "pause_turn",
        "tool_deferred",
        "tool_use",
    }
)

#: The names Claude Code takes for a model besides its id, which it resolves to one: a model it
#: is told by one of these is running under another name than it was told, and rightly.
#: `[1m]` after any of them, or after an id, is the same model with a longer context window.
_ALIASES = frozenset(
    {"default", "best", "opus", "sonnet", "haiku", "fable", "opusplan"}
)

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


def _anthropic(model: str) -> bool:
    """Whether a model is one of Anthropic's: an alias of Claude Code's or a Claude id.

    No model at all is Claude Code's own default, which is one too.

    Args:
      model: The model, as Claude Code is told it.

    Returns:
      Whether it is Anthropic's.
    """
    asked = model.lower().removesuffix("[1m]").rsplit("/", 1)[-1]
    return not asked or asked in _ALIASES or _CLAUDE_ID.search(asked) is not None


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
#: `default` and says so in its `system/init`. So :data:`_DECLINED` is where a fenced agent
#: runs there, with every request it still makes answered yes (see
#: :meth:`ClaudeCodeSession._declined`) -- told it from the start where this machine's managed
#: settings say so (:func:`managed`), and moved to it where only the `system/init` does, a
#: user's own settings saying it; and :data:`_ASKING` is where it runs while a hook is
#: hung on `PERMISSION_REQUEST`, which a mode that asks nothing would never reach.
_BYPASS = "bypassPermissions"

#: The built-in tools Claude writes files with, withheld from an agent whose fence writes
#: nothing: taken off the tools it is shipped with rather than refused as it reaches for them,
#: so the model never plans around a tool it cannot use. Its shell stays -- a command it runs
#: is how it reads, searches and runs the tests -- and a write the shell attempts is the
#: fence's to refuse, as every write of every process the CLI starts is.
#:
#: Said as `--tools default` with these three in `--disallowedTools`, because `--tools` names a
#: set and cannot take one away from another, and the default set is not one list: a 2.1.316
#: ships `Glob`, `Grep` and `WebFetch` on some accounts and not on others, and tools of the
#: account's own on some (`Artifact` and its kin). Spelling the default out would hand an
#: agent tools its account does not ship and take away ones it does. A tool named in
#: `--disallowedTools` is gone from the tool list of the `system/init` -- withheld, not
#: refused on the call -- which is what `--tools` naming the rest would have said.
_WRITING_TOOLS = ("Edit", "Write", "NotebookEdit")

#: Where a fenced agent runs on an account whose managed settings forbid `bypassPermissions`,
#: or as root, where Claude refuses it: the most permissive of Claude's modes that is neither
#: that nor `auto`, whose requests a model answers. What it still asks about is answered yes,
#: and the same tools are withheld.
_DECLINED = "acceptEdits"

#: Where a fenced agent runs while a hook is hung on `PERMISSION_REQUEST`: the mode that asks
#: before every tool that would change something, so that the hook is asked and may say no to
#: what `bypassPermissions` would have let through. Every account allows it.
_ASKING = "manual"

#: What Claude says, and exits on, when told `bypassPermissions` as root outside a sandbox it
#: was told of: 2.1.285 word for word.
_ROOT = "cannot be used with root/sudo privileges"

#: The managed setting that forbids `bypassPermissions`.
_BYPASS_OFF = "permissions.disableBypassPermissionsMode"

#: What the one hook registered over the stream is called back under.
_GATE = "hmz-gate"

#: Why a gate is refused to a turn run by the Claude of the machine its work is on, and what to
#: do instead: that Claude runs under the settings of the account there, which nothing here reads.
_ANCHORED = (
    "a PreToolUse hook cannot gate this turn: its Claude Code runs on another machine, under "
    "settings Humanize cannot check there. Run this role in a LocalEnv or a local/PATH "
    "environment, or remove the PreToolUse hook"
)

#: The managed settings that drop a hook table from the command line.
_UNHOOKED = (
    "allowManagedHooksOnly",
    "disableAllHooks",
    "strictPluginOnlyCustomization",
)


#: Claude Code's commands that only its own interactive interface serves: a dialog, a picker,
#: a terminal it sets up, an account it signs in to. Print mode lists some of them among its
#: slash commands all the same, so they are taken out of what is passed and refused instead,
#: saying why.
_INTERACTIVE = (
    "config",
    "mcp",
    "agents",
    "login",
    "logout",
    "permissions",
    "doctor",
    "ide",
    "terminal-setup",
    "vim",
    "theme",
    "statusline",
    "hooks",
)

#: Why one of :data:`_INTERACTIVE` is refused.
_INTERACTIVE_ABOUT = "served only by Claude Code's own interactive interface"

#: The commands hmz serves by calling Claude Code's own operation rather than by passing the
#: line, so that the agent the chat records moves with the conversation.
_CALLED = {
    "model": "change the model this conversation runs on",
    "effort": "change how hard this conversation thinks",
}

#: The names frontends keep for hmz: Claude Code has a `/clear` of its
#: own, and a chat's is a new chat rather than Claude's.
_RESERVED = frozenset(
    {
        "clear",
        "resume",
        "exit",
        "quit",
        "btw",
        "flow",
        "epics",
        "settings",
        "chat",
        "prefer",
    }
)

#: A native line that is one of :data:`_CALLED`, with what it was given: the rest of the one
#: line, so that a prompt of more lines than that is no call and is passed as it was.
_CALLING = re.compile(r"/(model|effort)(?:[ \t]+(\S[^\n]*?))?[ \t]*")

#: What a try going on in a failed try's conversation is told in place of the ask, which that
#: conversation holds already.
_PICKING_UP = (
    "Your last reply was cut off by a failure between you and this session. Carry on with "
    "the request above from where you left off."
)

#: The failures a try is taken again in the conversation it left work in, rather than
#: started over: the connection's, the service's or the account's, which the conversation had
#: no part in. A request the API refused -- a conversation too long to go on with, a part of
#: it the API will not take -- would be refused again in it.
_RESUMES = frozenset({"dropped", "killed", "throttled", "spent"})


class _Refused(Unrecoverable):
    """A try refused before anything of it was sent: its process is billed as no cap holds."""


@dataclass(slots=True)
class _Reaching:
    """A tool call the model is still writing the arguments of.

    Attributes:
      marked: Claude's own id for the call, which is what pairs an agent this one started
        with the result that ends it.
      named: What the tool is called, which Claude says in the first fragment of all.
      arriving: What of its arguments has come in.
      said: Whether the row has gone out, so that the fragments after it do not send it again.
    """

    marked: str
    named: str
    arriving: str = ""
    said: bool = False


def _answer_to(line: str, named: str) -> dict[str, Any] | None:
    """Claude's answer to the control request sent as `named`, where this line is it.

    Args:
      line: A line Claude wrote.
      named: The `request_id` the request was sent under.

    Returns:
      The `response` it carries -- `subtype` `success` or `error`, and what was said with
      it -- or None for any other line.
    """
    try:
        said: Any = json.loads(line)
    except json.JSONDecodeError:
        return None  # not ours: Claude prints the odd plain line among the JSON
    if not isinstance(said, dict):
        return None
    held = cast("dict[str, Any]", said)
    answered: Any = held.get("response")
    if held.get("type") != "control_response" or not isinstance(answered, dict):
        return None
    response = cast("dict[str, Any]", answered)
    return response if response.get("request_id") == named else None


#: What Claude says, in words, of a response that reached the model's output-token maximum.
_CEILING = re.compile(r"exceeded the \d+ output token maximum")


def _ceiling(said: dict[str, Any]) -> bool:
    """Whether a Claude result ended its turn at the model's maximum of output tokens.

    Claude continues a response cut off there by itself, and gives up once those continuations
    run into the same wall, ending the turn with `is_error`. That is a cap on what one turn may
    write, enforced by the provider rather than by us, and taking it again starts the model
    thinking from the very point it ran out at. Read off the machine's signs where the result
    carries them, and off the sentence Claude ends it with where it does not.
    """
    if not said.get("is_error"):
        return False
    if (
        said.get("stop_reason") == "max_tokens"
        or said.get("error") == "max_output_tokens"
    ):
        return True
    errors = cast("list[Any]", said.get("errors") or [])
    return any(_CEILING.search(str(it)) for it in (said.get("result"), *errors))


def _result_failure(said: dict[str, Any]) -> str | None:
    """Explains why a Claude result did not finish its turn, or says that it did.

    A turn held to a shape ends the one way that otherwise reads as unfinished: the last
    thing the model did was call `StructuredOutput`, so the result says `stop_reason:
    tool_use` -- and says the object beside it, which is the answer. So a result carrying
    one is a turn that finished, however it stopped.
    """
    reason: str | None = None
    shaped = said.get("structured_output") is not None
    if said.get("is_error"):
        reason = "the turn failed"
    elif (subtype := said.get("subtype")) not in (None, "success"):
        reason = f"Claude ended the turn with {subtype}"
    elif (terminal := said.get("terminal_reason")) not in (None, "completed"):
        reason = f"Claude ended the turn with {terminal}"
    elif not shaped and (stopped := said.get("stop_reason")) in _UNFINISHED:
        reason = f"Claude stopped with {stopped} before completing the turn"
    if reason is None:
        return None

    if result := said.get("result"):
        return str(result)
    errors = cast("list[Any]", said.get("errors") or [])
    if errors:
        return "; ".join(str(error) for error in errors)
    return reason


@dataclass(frozen=True, kw_only=True)
class ClaudeCodeAgentConfig(AgentConfig):
    """The common settings, plus what this CLI takes that Humanize has no word for.

    Everything else on Claude's command line is left at what `claude` itself does when it is
    passed nothing, so an agent nobody has configured takes its turn as the bare CLI would
    take it. A few of those omissions are chosen rather than merely unwritten, and are worth
    saying so that nobody adds them back as an obvious improvement. `--fallback-model` would
    have the CLI answer quietly on another model when the one asked for is overloaded, and
    Humanize already falls back by naming the whole place a turn moves to -- both at once is
    a turn that ran somewhere `agent.spec` does not say. `--max-budget-usd` counts dollars
    over the process, and this driver ends the process and resumes the conversation whenever
    the effort, the hook table or the offered callbacks move, so a cap spelled that way would
    start again in the middle of a session; what a turn may spend is :class:`Budget`, which is
    measured over the turn. `--no-session-persistence` would take away the resume and the fork
    this backend is written down as having, `--disable-slash-commands` would take away
    `/goal`, which is what :meth:`ClaudeCodeSession._pursue` runs on, and
    `--strict-mcp-config` would take the MCP servers of the person at this machine away for
    the length of a flow, which is not a flow's to do.

    Attributes:
      allowed_tools: Exact `--allowedTools` rules, in Claude's own spelling, for a bounded
        unattended flow. Empty for an agent held to nothing beyond what its fence says, which
        is the turn the CLI takes when it is passed no such flag.
      partial_messages: Whether a turn says what it is reaching for while the arguments are
        still being written, which is `--include-partial-messages`. On, and the one thing
        this driver asks of the CLI that the CLI does not do by itself: without it a tool call
        is announced only once the whole of what it was called with has arrived, and for a
        `Write` that is the file -- a minute of silence on a large edit, which reads from
        outside as a turn that has hung. Off is the flow's to choose, and the turn then says
        each reach once and whole, the way every backend with no such flag says it.
        `narrate` is the name a flow asks for it under before it is handed an agent.
      asks: Whether a fenced agent asks before every tool that would change something, for
        Humanize to answer: yes, unless a hook hung on `PERMISSION_REQUEST` says no. Off, it
        runs at Claude's `bypassPermissions`, which asks nothing, so such a hook would have
        nothing to refuse. None, the default, is on while such a hook is hung on the agent; a
        flow says which, since it hangs one on every agent it drives. Nothing for an agent
        with no fence, which Humanize tells nothing.
    """

    allowed_tools: tuple[str, ...] = ()
    partial_messages: bool = True
    asks: bool | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if (
            len(self.allowed_tools) > _ALLOWED_TOOLS_MAX
            or self.allowed_tools != tuple(sorted(set(self.allowed_tools)))
            or any(
                not rule or len(rule) > _ALLOWED_TOOL_RULE_MAX_CHARS or "," in rule
                for rule in self.allowed_tools
            )
        ):
            raise ValueError("allowed_tools must be unique sorted Claude tool rules")


class ClaudeCodeSession(StreamSessionBase):
    """A Claude Code conversation, addressed by an id chosen up front.

    Pinning beats ``--continue``, which resumes whichever session in this directory is newest:
    a second agent working alongside would steal the resume.

    The process stands for the life of the session rather than the length of a turn, which is
    what streaming input buys: the turns of one conversation are lines written to a Claude that
    is already there, and so is anything said to it while a turn is running.
    """

    #: `--json-schema` is Claude's own: it validates the answer against the schema before it
    #: hands it back, so a turn asked for a shape answers in it or does not answer.
    shapes: ClassVar[bool] = True

    #: `--mcp-config` takes a server on the command line, so a flow's own callbacks reach
    #: this turn without anything of the person at this machine's being written.
    takes_tools: ClassVar[bool] = True

    #: The process stands for the life of the session, so a word typed at a turn already
    #: running reaches it: `interject` writes it on the stream Claude is reading, and the
    #: `command_lifecycle` `started` that comes back under its own uuid is the agent having
    #: heard rather than the pipe having taken it.
    steers: ClassVar[bool] = True

    #: `--include-partial-messages`, which this CLI takes and the rest here have no flag for:
    #: a tool call is said the moment the model reaches for it rather than once the whole of
    #: what it was called with has been written. What is said here is that it can be asked
    #: for; whether a given agent asks is `ClaudeCodeAgentConfig.partial_messages`, on unless
    #: a flow says otherwise. A fact about driving this CLI rather than one about the CLI
    #: itself -- it is this driver that asks for the fragments and :meth:`_streaming` that
    #: reads them -- which is why it is declared here rather than in `hmz.coganchor.backends`.
    narrates: ClassVar[bool] = True

    #: Claude keeps a conversation under the directory it was held in, and `--resume` looks
    #: for it under the directory it is run in. A fork opened elsewhere is carried there first,
    #: by :meth:`_carry`.
    forks_elsewhere: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has spent nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: What each model has cost so far, by kind, as Claude counts it: a running total for
        #: the conversation, so what a turn cost is the rise across it. A process that resumes
        #: the conversation goes on from the total it was left at (:meth:`_restarted`).
        self._counted: dict[str, Counter[str]] = {}
        #: The conversation the process starting now resumes, or forks, by id: whose totals it
        #: starts from (:meth:`_restarted`). None for one it opens.
        self._resumed: str | None = None
        #: Whether the process starting now goes on in a failed try's conversation, where the
        #: ask is in already: told to go on rather than asked again (:meth:`_write`).
        self._picking_up = False
        #: What each request has been counted at live since the last totals, by the request
        #: -- Claude's id for its message -- and the model each report of it named ("" for
        #: none) (:meth:`_tells_totals`); and what each of those messages last said it had
        #: cost.
        self._reported: dict[tuple[str, str], Counter[str]] = {}
        self._seen: dict[str, Counter[str]] = {}
        #: The messages whose start the stream showed, those it then showed closing -- their
        #: usage final -- and those already settled by a total, since the last turn ended.
        self._opened: set[str] = set()
        self._closed: set[str] = set()
        self._done: set[str] = set()
        #: The latest messages of subagents still running that the last totals could not be
        #: told to hold or not, kept in those books for the next totals and charged at nothing
        #: meanwhile (:meth:`_tells_totals`).
        self._pending: set[str] = set()
        #: The model each of those messages is counted at, the first a report of it named: one
        #: message is one model's for the whole of it, however its later reports spell it
        #: (:meth:`_identified`).
        self._served_by: dict[str, str] = {}
        #: How each of those messages was served, its speed and its service tier, each the
        #: first a report of it said and "" until one does (:func:`serving`): one request is
        #: served one way, and the reports of it that say nothing have not moved it back.
        self._served_at: dict[str, tuple[str, str]] = {}
        #: The message each agent on the stream is writing now, and the model writing it, by
        #: the call it was started under ("" for this one's own), since what closes one names
        #: neither.
        self._messages: dict[str, tuple[str, str]] = {}
        #: What the process now up was started to think at, so that a flow moving the effort
        #: mid-session is answered by starting one that thinks at the new one.
        self._at: str | None = None
        #: And the model, for the same reason: `--model` is read when Claude starts, and a
        #: model the conversation was moved to over the control protocol is the process's
        #: model from then on without starting another.
        self._modeled: str | None = None
        #: What the last `system/init` listed as its slash commands and as its skills, which
        #: is what this conversation passes to Claude as written (:meth:`natives`). Kept
        #: across processes: the next one says it again, and until it does this is the best
        #: answer there is.
        self._commands: tuple[str, ...] = ()
        self._skilled: frozenset[str] = frozenset()
        #: The id Claude says this session has, taken only once a turn has landed in it.
        self._named: str | None = None
        #: The conversation a try at this session's opening turn opened, by the ask it was a
        #: try at: should it fail once the model has answered there, the next try at the same
        #: ask goes on in it (:meth:`_holding`) rather than starting the work over.
        self._tried_in: tuple[int, str] | None = None
        #: The conversation the process starting now was told to go on in for that, until
        #: Claude says it has: one it never does could not be resumed, and is let go of.
        self._resuming: str | None = None
        #: Whether an answer is owed and not yet given: from the turn's prompt, or a word put
        #: in that Claude has taken, to the `result` that closes it. A word Claude says it
        #: has taken while one is open -- read with what a tool returned, or merged into a
        #: prompt it had not started on -- is answered in that one; a word it takes after a
        #: `result` opens an answer of its own. Read off the order of those three, rather
        #: than off the `system init` an answer may or may not open with.
        self._answering = False
        #: The uuid the turn's own prompt was sent under, whether Claude names what it takes
        #: up at all (`command_lifecycle`), and whether the answer being read now is one of
        #: ours (True), a turn Claude started by itself (False) or nobody's yet (None).
        #: Claude starts turns of its own -- a wakeup, a task finishing, something it queued
        #: -- and what one of those says and ends on is no prompt's answer.
        self._ticket = ""
        self._lifecycle = False
        self._ours: bool | None = None
        #: Whether the turn's prompt was taken into a turn Claude started by itself, whose
        #: `result` is then the only answer it gets and is not its own.
        self._merged = False
        #: Whether it has been said that Claude is running another model than it was told.
        self._substituted = False
        #: The other choices of model the process up was told to make (:meth:`_aliased`),
        #: what the last command line built tells the next one, and the models of
        #: Anthropic's this session has been told answered in the agent's place.
        self._aliasing: dict[str, str] | None = None
        self._aliases_told: dict[str, str] = {}
        self._asked_of: frozenset[str] = frozenset()
        self._strayed: set[str] = set()
        #: The agents this turn has started of its own, by the id of the call that started
        #: each: Claude ends one by answering that call, and what comes back names no tool,
        #: so what it was is remembered here until it does.
        self._fleet: dict[str, str] = {}
        self._detached: dict[str, str] = {}
        #: Which of the flow's own callbacks the process now up was told about, by the names
        #: it was told them under, so that a session whose offer changes between two turns is
        #: answered by starting one that was told what this turn is offering.
        self._offering: tuple[str, ...] | None = None
        #: What the command line just built said they were, read once while it was built and
        #: kept for the process it starts. Read once rather than twice: an offer landing from
        #: a sibling session between the two reads would be written down as a name the process
        #: was told about when the process was told nothing at all, and never asked again.
        self._telling: tuple[str, ...] = ()
        #: Whether the process now up was given a hook table of its own, and whether the
        #: command line just built gave one -- the same pair, for the same reason: a hook hung
        #: or taken down between two turns is a process started under the wrong answer.
        self._gated: bool | None = None
        self._gating = False
        #: The permission mode the command line just built said, "" for none.
        self._launching = ""
        #: What this machine's managed settings forbid, read as the command line was built
        #: (:func:`managed`), against where each is said.
        self._forbidding: dict[str, str] = {}
        #: Whether the command line just built serves `PreToolUse` over the stream rather than
        #: by a table, and whether the process now up was started so.
        self._serving = False
        #: Whether the command line just built asks for fast mode, and whether the process now
        #: up was asked for it: a request of that process no report of which said how fast it
        #: was is not known to have been served at the standard tier (:meth:`_tells_totals`).
        self._hurrying = False
        self._hurried = False
        self._served = False
        #: What of the config the process now up was built with, out of the settings only a
        #: command line can carry, or None while nothing is up. `reconfigure` says that every
        #: turn from then on runs at the new one, and these are read when Claude starts.
        self._built: tuple[tuple[str, ...], bool, bool, bool | None, bool] | None = None
        #: The tool calls whose arguments are still arriving, by the block of the message each
        #: is being written into. The index is Claude's own numbering of the blocks of one
        #: message, under the call the message belongs to: an agent this one started writes
        #: its messages on this same stream and numbers its own blocks from zero.
        self._reaching: dict[tuple[str, int], _Reaching] = {}
        #: The calls this turn has already said, by Claude's own id for each, so that the
        #: whole of one arriving a moment later as part of a message is not a second row.
        self._announced: set[str] = set()
        #: What the agent itself has said in words this turn, an agent it started aside: the
        #: answer of a turn Claude cut short, whose result carries none.
        self._worded: list[str] = []
        self._switch = "1"
        self._background: Background | None = None
        #: How the process now up is billed, and what that was read from as it launched
        #: (:class:`~.claude_billing.Held`); and the effective environment of the process
        #: being started, which its command line holds under a strict cost cap.
        self._held: claude_billing.Held | None = None
        self._surrounding = claude_billing.UNREAD
        #: What the managed sources of the process up said as it ended, read from its own
        #: copy of the server's managed settings in its virtual home before that home went.
        self._last_seen: str | None = None
        #: Whether the process about to start was classified for itself (:meth:`_classifies`)
        #: rather than started again behind a command built for the one before it.
        self._fresh = False

    def _holding(self) -> list[str]:
        """Which conversation this process is to be holding: this one, or a fork of another.

        Three ways in, and the flag says which. A session with an id resumes it. A fork has
        no id of its own yet and the id of the one it was cut from: `--fork-session` is
        `--resume` told to mint a new id rather than reuse the one it was handed, so Claude
        loads the parent's turns and calls what follows a session of its own -- which it says
        on the first line it writes, and which this session then takes for good. Anything
        else is a conversation that does not exist yet, and is named up front.

        Returns:
          The flags, to go on the command line as they are.
        """
        if self._id is not None:
            self._resumed = self._id
            return ["--resume", self._id]
        if (worked := self._resumable()) is not None:
            # Another try at an opening turn the model had already worked on: that work is in
            # the conversation the failed try opened, which this one goes on in -- a turn of
            # hours lost to a dropped connection is not to be started over. Named before it
            # starts, so that a turn cut off while it does lands in it rather than nowhere.
            self._tells(worked)
            self._resumed = worked
            return ["--resume", worked]
        self._resumed = self._forked_from
        if self._forked_from is not None:
            return ["--resume", self._forked_from, "--fork-session"]
        # A fresh id per attempt: an opening turn that failed may still have left Claude
        # holding the id it was given, and retrying under that one would collide forever.
        # Taken as the try's own as it starts, whether or not Claude gets to say so.
        fresh = str(uuid.uuid4())
        self._tried_in = (self._nth_ask, fresh)
        return ["--session-id", fresh]

    def _resumable(self) -> str | None:
        """The conversation a failed try at the ask now being tried left work in, if any.

        Only the ask's own: an ask that failed every try leaves the session unopened, and the
        next starts a conversation of its own, as it always has. Only one the model answered
        in, as Claude wrote it down -- a try the model never answered left nothing worth going
        on with, and a conversation Claude never wrote down is one `--resume` cannot find.
        And only where Claude runs on this machine, which is where what it wrote down can be
        read: a home on another machine is the next process's own, and need not hold it.

        Returns:
          Its id, or None for none.
        """
        if (
            self._tried_in is None
            or self._tried_in[0] != self._nth_ask
            or self._faulted not in _RESUMES
        ):
            return None
        named = self._tried_in[1]
        if self._resuming == named:
            # The last try was told to go on in it and Claude never said it had: what it
            # wrote down holds no conversation to go on with. Started over, as before.
            self._tried_in = self._resuming = None
            return None
        written = self._written(named)
        # A fork's file starts with its parent's lines, whose answers are not the fork's.
        parent = None if self._forked_from is None else self._written(self._forked_from)
        try:
            besides = frozenset(
                str(one.get("uuid"))
                for one in (() if parent is None else records.lines(parent))
            )
        except OSError:
            besides = frozenset[str]()  # none that can be read
        if written is None or not records.answered(written, besides):
            return None
        self._resuming = named
        return named

    def _written(self, named: str) -> Path | None:
        """The file Claude wrote a conversation down in, where it can be read from here.

        Only where Claude runs on this machine: a home on another one is that process's own.

        Args:
          named: The conversation's id.

        Returns:
          Its file, or None for none to read.
        """
        import glob

        from hmz.harnessdrivers.engine import runs_elsewhere as elsewhere

        anchor = self._agent.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            return None
        kept = self._agent.kept()
        if kept is None:
            return None
        # Under the directory this session works in first: an earlier fork carried elsewhere
        # left a copy of it there, as it stood then, which is not where it stands now. And
        # then anywhere, the id matched as it is rather than as a pattern.
        projects, name = kept / "projects", f"{named}.jsonl"
        return next(
            (
                found
                for spelled in self._spelled(self.cwd)
                if (found := projects / _project(spelled) / name).is_file()
            ),
            None,
        ) or next(projects.glob(f"*/{glob.escape(name)}"), None)

    def _spelled(self, where: str) -> tuple[str, ...]:
        """The directory Claude is run in for work in `where`, as either spelling of it."""
        at = os.path.abspath(where)  # noqa: PTH100
        if (anchor := self._agent.anchor) is not None:
            at = self._mirrored(anchor, at)
        return tuple(dict.fromkeys((at, os.path.realpath(at))))

    def _environment(self) -> dict[str, str]:
        """What the turn runs with, plus :data:`_TURN_ENV`, which nothing else outranks."""
        return {**super()._environment(), **_TURN_ENV}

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
                    cwd=None if self._agent.anchor is not None else self._workspace(),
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

        And only for a `claude` started here, whose environment is this process's: a native
        placement starts it in the target's environment, and a harness on another machine in
        that machine's, either of which may choose models of its own that settings said here
        would outrank.

        Returns:
          The variables to set, or nothing.
        """
        from hmz.harnessdrivers.engine import runs_elsewhere as elsewhere

        anchor = self._agent.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            return {}
        around = self._surroundings()
        if not around.get("ANTHROPIC_BASE_URL") or any(
            _on(around.get(one)) for one in _CLOUDS
        ):
            return {}
        model = self._runs_on(around)
        if _anthropic(model):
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

    def _command(self) -> list[str]:
        """Builds the ``claude --print`` that reads turns from stdin and says events on stdout.

        Opens the session while it is unopened and resumes it once it has an id, which is what
        an anchored session needs: its process ends with each turn, so the next one has a
        conversation to rejoin. An unanchored session opens once and stays open.
        """
        # A process up whose sign-in or managed settings moved since it launched is not the
        # one that was classified (:meth:`_drifts`): it ends here, and this try starts afresh.
        starting = self._proc is None or self._proc.poll() is not None
        if not starting and self._held is not None and self._drifts(self._held):
            self._shut()
            starting = True
        # Read before anything is started, so that a launch the account's managed settings
        # make impossible is refused here rather than started and failed -- and not again
        # for a process already up, which was started under what was read then.
        if starting:
            self._held = None
            self._last_seen = None
            self._surrounding = self._around()
            self._forbidding = self._policy()
            self._refuses()
            self._switch = self._background_switch()
            if self._switch != "1":
                if isinstance(self._agent, ClaudeCodeAgent):
                    self._agent.check_background(self._check_version)
                else:
                    self._check_version()
        # Kept for the process it starts, as the offer below is: what its `system/init` says
        # it is running at is read against what it was told (:meth:`_declined`).
        self._launching = self._mode()
        argv = [
            "claude",
            "--print",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            # Also gives us the runId of a task completion delivered mid-reply.
            *(["--replay-user-messages"] if self._switch != "1" else []),
            *(
                # A message arrives whole when the block it is a part of has finished, and a
                # tool call's block is not finished until the whole of what it was called
                # with has been written -- which for a `Write` is the file. Without this the
                # turn says nothing from the moment the model reaches for something to the
                # moment it has finished saying what it reached with, which is a minute of
                # silence on a large edit and reads as a turn that has hung. With it the
                # reach is announced as it happens, and :meth:`_streaming` is what reads it.
                # The one thing this line asks for that the CLI would not do by itself, which
                # is why it is the config's to take back.
                ["--include-partial-messages"]
                if getattr(self._agent.config, "partial_messages", True)
                else []
            ),
            *self._holding(),
            *(
                # The mode the fence means, where there is a fence (:data:`_BYPASS`), said
                # the way the effort below is. An agent with no fence at all is one Humanize
                # says nothing to Claude about, which leaves it at whatever mode `claude
                # --print` would have run at on this account. The flag carrying "" would not
                # be that -- it would be a mode named badly -- and Claude has no mode of its
                # own meaning "whatever you were going to do", so the two words go onto the
                # line together or neither of them does.
                ["--permission-mode", self._launching] if self._launching else []
            ),
            *(
                # A fence that writes nothing holds its agent by the tools it is given: its
                # file-writing ones taken off the default set (:data:`_WRITING_TOOLS`, where
                # the `--disallowedTools` half of it is said), its shell kept.
                ["--tools", "default"] if self._grant() is False else []
            ),
            *(
                # A fenced agent runs where nothing is asked, so nobody is at a prompt to
                # answer for it -- and what is still asked, Humanize answers: whatever Claude
                # asks at `bypassPermissions` regardless (a question for its user, which an
                # `ASK_USER` hook is hung for), everything the account's own mode asks where
                # it forbids that one, and everything while a hook is hung on
                # `PERMISSION_REQUEST`. An agent with no fence is not that agent: what it
                # stops to ask about is between it and the account it runs on, and taking
                # the deciding for one would be Humanize answering a question nobody put to
                # it.
                #
                # `stdio` routes every request to us: each one is read as a
                # `control_request` and answered -- `allow`, unless a `PERMISSION_REQUEST`
                # hook says no, with the account's own hard `deny` list still the CLI's to
                # enforce.
                #
                # Not in `claude --help` any more. What 2.1.272 documents is
                # `--permission-prompts <host|none>`, "who answers permission prompts with
                # --print", defaulting to `host` -- "the SDK host or --permission-prompt-tool"
                # -- which reads as though the routing were already the default and this the
                # legacy spelling of it. Tried, it is not: a 2.1.272 run at `--permission-mode
                # manual` without this flag sends no `control_request` at all, with or without
                # `--permission-prompts host` said outright. It denies the tool by itself and
                # names it in the result's `permission_denials`, and the turn ends having
                # asked for something and changed nothing. The host it means is one that
                # announced itself over the control protocol, and a reader of the stream is
                # not that. So the flag stays: without it a fenced agent would decide
                # nothing, a flow's `PERMISSION_REQUEST` hooks would see none of what they
                # are hung for, and a question for its user would be declined before any
                # `ASK_USER` hook heard it.
                ["--permission-prompt-tool", "stdio"]
                if self._grant() is not None
                else []
            ),
            "--settings",
            told := json.dumps(self._settings(), separators=(",", ":")),
            "--model",
            self._agent.config.model,
            # The rung, where there is one. An agent at no rung is one Humanize says nothing
            # to Claude about, which leaves the model at whatever effort the account gives it
            # -- a flag carrying nothing would be read as a rung named badly, and 2.1.x warns
            # about an effort it does not know and then runs at its default anyway, which is
            # the same turn with a line of noise in front of it.
            *(["--effort", self.effort] if self.effort else []),
        ]
        if self._shaping is not None:
            # Claude validates the answer against this itself, so a turn that lands has
            # answered in the shape: what comes back is the object, and nothing else.
            argv += ["--json-schema", json.dumps(self._shaping.model_json_schema())]
        # A tool call is a tool call, and `--disallowedTools` is that call written as a rule.
        # Three things are said with it and the flag takes one list, so they are one list: an
        # agent whose goals were switched off is refused the tools that would carry work past
        # the turn Humanize is holding -- a subagent of its own, a wakeup, anything on the
        # scheduler -- one told not to search the web is refused the two that reach it, and
        # one whose fence writes nothing the three it writes files with. Everything else it
        # may reach for is what its fence lets it reach.
        denied: list[str] = []
        if self._grant() is False:
            denied += _WRITING_TOOLS
        if not self._agent.goals_enabled:
            denied += _CONTINUATION_TOOLS
        # `is False` rather than falsy, because the answer has three states and the third is
        # nobody having been asked: a rule written for that one would take the two tools away
        # in the name of a question this flow never put. A fence that cuts the network is
        # asked, whatever `web_search` says.
        if self._offline():
            denied += _WEB_TOOLS
        # One comma-joined word per flag rather than the rules as words of their own, which
        # is the one spelling every 2.1.x reads the same -- 2.1.333 tightened how it takes a
        # list split over several. Re-checked against 2.1.337.
        if denied:
            argv += ["--disallowedTools", ",".join(denied)]
        allowed_tools = getattr(self._agent.config, "allowed_tools", ())
        if allowed_tools:
            argv += ["--allowedTools", ",".join(allowed_tools)]
        # Read once and kept, so that what the process is recorded as having been told is
        # what this line actually tells it.
        self._telling = self._agent.toolbox.names()
        if self._telling:
            # The flow's own callbacks, as the one thing Claude takes a tool it was not
            # shipped with on: a server on the command line rather than a line written into
            # anybody's settings file. Added to whatever the person at this machine has
            # configured rather than replacing it -- `--strict-mcp-config` would take their
            # own servers away for the length of this flow, which is not this flow's to do.
            argv += [
                "--mcp-config",
                json.dumps(self._agent.toolbox.config(), separators=(",", ":")),
            ]
        # How the process about to start is billed, read before anything of it is sent; the
        # one up is told to this try where the spawn is decided (:meth:`_start`).
        if starting:
            self._classifies(told)
        return argv

    def _start(self, argv: list[str]) -> subprocess.Popen[str]:
        """Starts the process if it is not up, the one decision of whether one starts.

        The process up, still up, goes on taking turns under the classification its launch
        was read for, told to this try. One that went away since the command was built for it
        is not the one any command was built for: the command is built again, and the launch
        it is for classified afresh, before it starts.
        """
        proc = self._proc
        if proc is not None and proc.poll() is None:
            if self._held is not None:
                self._bills(self._held.billed)
            return proc
        if not self._fresh:
            argv = self._command()
        return super()._start(argv)

    def _settings(self) -> dict[str, Any]:
        """What this process is to run under, as the settings named on its own command line.

        A JSON literal rather than a path, and never a file: `--settings` is how Claude Code
        is told something for the length of one run, and what is said here is this flow's for
        the length of this one. Nothing of the user's own settings is written or replaced --
        what they have configured goes on being theirs, and what is here is added to it in the
        way Claude adds a command line to a file. Which is why nothing is said that this turn
        is not asking for: a key written here is the same key in their own settings answered
        over, so the hook table is here when something is hung on that moment and `fastMode`
        when the tier asked for is `fast`, and neither is here to say no on the turns that
        want neither.

        `disableAllHooks` goes with the table, said false, and never without it. A gate holds
        only if it holds for the whole of the run, and that one setting answers for every hook
        at once: so a turn that is gated says its table stays in force, and a turn with no
        table to serve says nothing of it and leaves whatever answers it alone. Which would
        answer the user's own `true` over too, and switch their own hooks back on with the
        table: so a gated turn on an account whose own settings say it is refused instead,
        which is the one thing read here of theirs.

        The hook table is the part that matters. Every other moment of a turn is read off the
        stream this session is already reading, and read there a `PreToolUse` arrives after
        Claude has announced the tool and is about to run it: a flow refusing one would be
        describing what already happened. Claude's own table is the one place it stops and
        waits to be told, so that is where Humanize puts the moment -- pointed at
        `coganchor internal hook`, which the turn's cog carries back to the hooks hung on this
        agent.

        Said only where something is actually hung on that moment. A table is a program Claude
        starts and then waits for before every tool it runs, one call after another -- so a
        table written for hooks that are not there is a relay spawned per file read and a
        quarter of a second added to each, for nothing. A hook hung or taken down between two
        turns is answered the way a moved effort is, by ending this process and resuming the
        conversation in one started under the new answer; one hung while a turn is running is
        read off that turn's own stream instead, watching the tool rather than gating it,
        which is what `Hooks.gated` says and what every backend without a table does anyway.

        A turn anchored to another machine is refused one: run in a mirror of that machine
        (:meth:`Gate.tabled`), or by that machine's own Claude, which runs under the settings of
        the account there, which nothing here reads.

        Returns:
          The settings, as the mapping the flag takes.

        Raises:
          Unserved: For a gated turn anchored to another machine, and for a turn a table would
            gate on an account whose own settings switch every hook off.
        """
        settings: dict[str, Any] = {}
        # Every other choice of model, made the agent's where it is not Anthropic's: in the
        # settings rather than the environment, since the settings Claude keeps for the
        # person outrank its environment and this line outranks them. Kept as told, so that
        # what the process is compared against later is what it was started with.
        self._aliases_told = self._aliased()
        if self._aliases_told:
            settings["env"] = dict(self._aliases_told)
        # Under a strict cost cap, every input of the process's classification said at what
        # it resolved to as it launched (:func:`~.claude_billing.pins`): the command line
        # outranks the layers a session's own tools can write, so what the process was
        # classified as holds for its life however those change while it runs.
        if self.strictly_capped and self._surrounding.read:
            pinned = claude_billing.pins(self._surrounding)
            settings["env"] = pinned.pop("env") | settings.get("env", {})
            settings.update(pinned)
        # Said where the tier asked for is `fast`, and left out otherwise. `--settings` is
        # layered over the settings the person at this machine keeps, so a key written here is
        # an answer of theirs overruled: `"fastMode": false` on every ordinary turn is their
        # own `fastMode` decided for them by a flow that was never asking about it. What the
        # CLI does with the key unsaid is its own business -- a 2.1.272 in print mode reports
        # `fast_mode_disabled_reason: sdk_opt_in_required` and runs at the ordinary tier --
        # and that is the answer to leave standing.
        self._hurrying = self._agent.config.service_tier == "fast"
        if self._hurrying:
            settings["fastMode"] = True
        # Read once and kept, so that what the process is recorded as having been told is what
        # this line actually tells it: a hook hung by a sibling session between two reads
        # would otherwise be written down as a table the process never got.
        self._gating = self._hooking()
        if self._gating:
            # Refused before the table or the stream is chosen: a turn run in a mirror holds
            # neither.
            Gate.tabled(self._agent.anchor)
        # Seconds, which is the unit Claude Code reads this number in. Nothing at all for a
        # gate that could not be served, which is a turn whose `PreToolUse` is read off the
        # stream again rather than one pointed at a socket nothing is listening on.
        # Where the managed settings drop a table from the command line, the moment is served
        # as a hook the SDK registers over the stream instead, which they leave running
        # (:meth:`_restarted`).
        self._serving = self._gating and any(
            key in self._forbidding for key in _UNHOOKED
        )
        if (
            self._gating
            and not self._serving
            and (table := self._agent.hooks.gate().table(WAITING))
        ):
            # Only where Claude runs here: the flag below answers over the settings of the
            # account Claude runs as, and those of one on another machine go unread.
            if self._agent.anchor is not None:
                raise Unserved(_ANCHORED)
            # Read off the account's own file, the one its virtual home is given a copy of,
            # before anything starts.
            theirs = self._home() / "settings.json"
            if POLICED["disableAllHooks"](said(theirs).get("disableAllHooks")):
                raise Unserved(
                    f"Claude Code hooks are disabled by disableAllHooks in {theirs}. This "
                    "flow requires a PreToolUse gate. Humanize will not re-enable your hooks "
                    "automatically. Review that setting before retrying, or use a flow that "
                    "does not require this gate."
                )
            # A call the table's command gives no answer to -- it fails, or Claude stops
            # waiting for it -- refused by a Claude that honours the setting. Said on each
            # command, where a settings table takes it; the table itself is shared with other
            # CLIs, which are told nothing of it.
            for entries in table.values():
                for entry in entries:
                    for command in entry["hooks"]:
                        command["onFailure"] = "block"
            settings["hooks"] = table
            # With the table and only with it: the table in force for the whole of the run.
            settings["disableAllHooks"] = False
        return settings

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

    def _write(self, text: str, ticket: str = "") -> str:
        """Renders one thing to say as the user message Claude reads it as.

        A word put into a turn carries a `uuid`, which is what Claude names it by in the
        `command_lifecycle` lines it answers with -- so a turn told three things says which
        of them it has taken in, one at a time. Without one it says nothing at all, and a
        word put in would only ever be as good as the write that sent it.

        Args:
          text: What to say.
          ticket: The uuid to name it by, or "" for a turn's own prompt: the turn beginning
            is what says that one landed.

        Returns:
          The line, newline included.
        """
        said: dict[str, Any] = {
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": text}],
            },
        }
        if ticket:
            said["uuid"] = ticket
        else:
            # A turn's own prompt, which is an answer owed from here: named too, so that its
            # answer is told apart from that of a turn Claude starts by itself.
            self._ticket = said["uuid"] = str(uuid.uuid4())
            self._answering = True
            if self._picking_up:
                # In a failed try's conversation, which holds the ask and what the model did
                # about it: asked again, a step it took would be taken twice.
                self._picking_up = False
                said["message"]["content"][0]["text"] = _PICKING_UP
            if self._switch != "1":
                self._background = Background(self._detached)
        return json.dumps(said) + "\n"

    def _salvaged(self) -> None:
        """Counts what a process that failed saved it had spent beyond what was heard.

        Claude writes a conversation's totals down as its process ends, and a process whose
        output was lost on the way -- a connection or a pipe gone -- may have spent more than
        it said. Counted in the turn it was spent in, once: the next process goes on from
        those totals (:meth:`_restarted`), and counting them there would charge them to
        whichever turn starts it. The conversation is the session's own once it is open;
        before that, the one this ask's try was told to open or go on in, or a fork's once
        Claude has named it (:attr:`_tried_in`).

        Not a `result`, though: the process may live on -- a prompt Claude took into a turn of
        its own is tried again in it -- with totals newer than the ones written down. So the
        count never goes back (:meth:`_rises`), and nothing beyond it is nothing to charge, or
        to hold a budget against. What it holds beyond what was counted is charged as a
        result's totals are (:meth:`_tells_totals`); where it cannot be read, what was spent
        beyond what was heard is not known.
        """
        tried = self._tried_in
        named = self._id or (
            tried[1] if tried is not None and tried[0] == self._nth_ask else None
        )
        if named is None:
            return  # no conversation was ever named, so no request was made
        written = self._written(named)
        restored = None if written is None else records.restored(written)
        if restored is None:
            # What it spent beyond what was heard is not known.
            self._attempting().inexact()
            return
        self._tells_totals(self._rises(restored, stale=True), stale=True)

    def _restarted(self) -> None:
        """Forgets what the last process had spent, unless the new one goes on counting it.

        Claude 2.1.345 restores what a conversation had cost as it resumes it -- the last
        `cost-state` it wrote down (:func:`~.claude_records.restored`) -- and states its
        totals from there: a process resuming or forking a conversation starts where those
        stood, whatever was
        charged before, or the whole of the conversation so far would be counted a second
        time. One that opens a conversation starts from nothing, a reset known. Where what it
        restores cannot be read, where it starts from is not known, and neither is what its
        totals then add (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`).
        """
        # A process started again behind a command built for the one before it -- that one
        # ended as the try was being made -- was not classified for itself: it goes on under
        # the same classification, which its own `system/init` has yet to confirm.
        if not self._fresh and self._held is not None:
            self._held = self._held.anew()
        self._fresh = False
        carried: dict[str, Counter[str]] = {}
        if self._resumed is not None:
            written = self._written(self._resumed)
            restored = None if written is None else records.restored(written)
            if restored is not None:
                # Exactly what Claude restores: a fork its parent's, a process killed before
                # it could say what it had spent nothing of that.
                carried = restored
            else:
                # Not readable here -- a process on another machine, say, or a file that will
                # not be read. The last `result`'s totals are the likeliest start, but not a
                # known one.
                self._attempting().inexact()
                if self._resumed == self._id:
                    carried = {
                        model: Counter(total) for model, total in self._counted.items()
                    }
        self._counted = {}
        for model, total in carried.items():
            self._counted.setdefault(self._canonical(model), Counter()).update(total)
        self._reported, self._seen = {}, {}
        self._served_by, self._served_at = {}, {}
        self._opened, self._closed, self._done = set(), set(), set()
        self._pending = set()
        self._messages.clear()
        self._picking_up = (
            self._resuming is not None and self._resumed == self._resuming
        )
        # And whatever was under the turn the last process was taking: it went with it.
        self._fleet = {}
        self._detached.clear()
        self._reaching, self._announced, self._worded = {}, set(), []
        self._answering = False
        self._ticket, self._lifecycle, self._ours, self._merged = "", False, None, False
        self._at = self.effort
        self._modeled = self._agent.config.model
        self._aliasing = self._aliases_told
        # The models its requests are asked of, where its choices of model were pointed: the
        # one it runs on and every one a choice points at (:meth:`_asked`).
        self._asked_of = (
            frozenset(
                records.bare(one)
                for one in (
                    self._runs_on(self._surroundings()),
                    *(
                        model
                        for name, model in self._aliasing.items()
                        if name != "CLAUDE_CODE_SUBAGENT_MODEL_FORCE"
                    ),
                )
                if one
            )
            if self._aliasing
            else frozenset[str]()
        )
        self._offering = self._telling
        self._gated = self._gating
        self._built = self._configured()
        self._served = self._serving
        self._hurried = self._hurrying
        if self._served:
            # Before the turn's prompt: Claude reads its stdin in order, so the hook is
            # registered by the time the model can reach for a tool. Told to block on
            # failure, so that a Claude that honours the setting refuses a call whose
            # callback fails or goes unanswered past its timeout.
            self._send(
                json.dumps(
                    {
                        "type": "control_request",
                        "request_id": f"hmz-{uuid.uuid4()}",
                        "request": {
                            "subtype": "initialize",
                            "hooks": {
                                Moment.PRE_TOOL_USE.value: [
                                    {
                                        "matcher": None,
                                        "hookCallbackIds": [_GATE],
                                        "timeout": WAITING,
                                        "onFailure": "block",
                                    }
                                ]
                            },
                        },
                    }
                )
                + "\n"
            )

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
        """What the fence lets a Claude started now write, read off the fence itself.

        Returns:
          None for an agent with no fence, which is told nothing; else whether its fence
          writes anywhere (:attr:`Fence.writes`). The config's own fence, not the one widened
          for the account: what is widened is the CLI's own state, which every fence grants.
        """
        fence = self._agent.config.fence
        return None if fence is None else fence.writes

    def _offline(self) -> bool:
        """Whether a Claude started now is to be refused the web.

        Returns:
          True where the flow said no to web search, or its fence cuts the network: see
          :data:`_WEB_TOOLS`. The config's own fence, not the one widened for the account,
          since what is widened is paths and the model's hosts and never the network itself.
        """
        config = self._agent.config
        return config.web_search is False or (
            config.fence is not None and not config.fence.online
        )

    def _stale(self) -> bool:
        """Whether the process up was started for something this turn is no longer.

        `--effort` is an argument of the process, so a flow that moves it mid-session is
        answered by ending this one and resuming the conversation in a process started at the
        new one -- exactly as asking for a shape is. So is `--mcp-config`: Claude reads what
        an MCP server has when it starts it and holds that list for the life of the process,
        so a flow that changes which callbacks it offers between two turns is answered the
        same way. What is compared is the list the process was actually told, not whether it
        was told anything: a tool swapped for another is one the model has never heard of and
        one it can still reach for and be told is not there.

        And so is the hook table: `--settings` is read when Claude starts, so a hook hung
        after it started is one the CLI would never stop to ask about, and one taken down is a
        relay still being spawned before every tool for nobody. The first turn after either
        runs in a process told which it is. So is fast mode, which the same settings ask for:
        a service tier moved by `reconfigure` is the tier the next turn's process is asked.

        And so are the settings of the config that only a command line carries -- the native
        allow rules, the web tools withheld for a flow's `web_search` or its fence, and
        whether the reach is said as it happens. `reconfigure` is the
        one thing that changes a frozen config, and what it says is that every turn from then
        on runs at the new one; a process built under the old one would go on running at it
        until something else happened to end it. The model is one of those: an agent set up
        on another one runs on it from its next turn, unless the process was already moved
        to it over the control protocol (:meth:`_remodel`) -- and then only while the
        families Claude names models by stay where they were (:meth:`_aliased`), since those
        are read once, from its environment, as it starts.
        """
        if self._proc is not None and self._switch != self._background_switch():
            return True
        if self._held is not None and self._held.pinned != self.strictly_capped:
            return True  # its command line holds its billing under a strict cap, or does not
        if self._at is not None and self._at != self.effort:
            return True
        if self._modeled is not None and self._modeled != self._agent.config.model:
            return True
        if self._aliasing is not None and self._aliasing != self._aliased():
            return True
        if self._gated is not None and self._gated != self._hooking():
            return True
        if self._built is not None and self._built != self._configured():
            return True
        if self._built is not None and self._hurried != (
            self._agent.config.service_tier == "fast"
        ):
            return True  # asked for fast mode, or not, as it started: `--settings` is read then
        return (
            self._offering is not None and self._offering != self._agent.toolbox.names()
        )

    def _spent(self, said: dict[str, Any]) -> dict[str, Counter[str]]:
        """What the turn just ending cost, model by model and kind by kind.

        Claude reports each model's usage as a running total for the session, so what this
        turn cost is the rise since the last one. Every kind of token counts: what a rate is
        measuring is the traffic, and a cache read crosses the wire like anything else. Each
        model under the name the totals give it: they are what the turn is charged at, and a
        name its messages were counted at that no total gives -- a guess, another spelling --
        is netted against them (:class:`~hmz.coganchor.agents.metering.Attempt`). A result
        saying it spent something and stating no model's totals is settled at nothing, and not
        exactly (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`).

        Args:
          said: The `result` event, as read.

        Returns:
          What each model spent since the previous turn, its one-hour cache writes beside the
          kinds, models that did not move omitted.
        """
        used = cast("dict[str, Any]", said.get("modelUsage") or {})
        stated = cast("dict[str, Any]", said.get("usage") or {})
        if not used and any(
            int(stated.get(kind) or 0) for kind in records.AS_IT_GOES.values()
        ):
            self._attempting().inexact()
        return self._rises(records.totals(used))

    def _rises(
        self, totals: Mapping[str, Counter[str]], *, stale: bool = False
    ) -> dict[str, Counter[str]]:
        """What each model's total rose by since what was settled, which then stands settled.

        One baseline per model and kind, across every result, held or not, and every
        conversation written down: totals said again add nothing, and the baseline is never
        set back -- totals written down a while ago (`stale`) are no lower count. A result's
        totals below it are a counter that went back, from where nothing knows
        (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`). A gateway's name for the
        turn's own model is that model (:meth:`_canonical`).

        Args:
          totals: What each model has cost the conversation, by kind, as Claude states it.
          stale: Whether they were written down, and so may be older than what was settled.

        Returns:
          What each model rose by, models that did not rise omitted.
        """
        merged: dict[str, Counter[str]] = {}
        for model, total in totals.items():
            merged.setdefault(self._canonical(model), Counter()).update(total)
        risen: dict[str, Counter[str]] = {}
        for model, total in merged.items():
            before = self._counted.get(model) or Counter()
            if not stale and any(total[kind] < n for kind, n in before.items()):
                self._attempting().inexact()
            if rose := total - before:
                risen[model] = rose
            self._counted[model] = before | total
        return risen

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

    def _live(self, said: dict[str, Any]) -> None:
        """Takes what one request to the model came to, as its answer arrives.

        Claude says what each of them cost on the message it produced, which is where a rate
        read while the turn is still running comes from -- the `result` at the end of the turn
        is minutes away, and a rate that only moved there would stand still for all of them.
        What the result then states is the whole of the turn, so only the shortfall is added.

        Args:
          said: The `assistant` event, as read.
        """
        message: dict[str, Any] = said.get("message") or {}
        named = str(message.get("id") or "")
        under = str(said.get("parent_tool_use_id") or "")
        started, model = self._messages.get(under, ("", ""))
        self._rose(
            named,
            message.get("usage") or {},
            str(message.get("model") or "") or (model if started == named else ""),
            under=under,
        )

    def _rose(
        self, named: str, usage: dict[str, Any], model: str, *, under: str = ""
    ) -> None:
        """Counts what one message now says it has cost, beyond what it said before.

        Claude says the same message several times -- once for the thinking in it, once for
        the words, once for each call -- and states the whole of what that request cost each
        time, so what one of these adds is the rise on the message it names, not the figure
        on it. Its output only as it stood when the message began, which is a handful of
        tokens: what it came to is on the `message_delta` that closes it, read here too.

        A message is one request, so it is also where a prompt past the model's long-context
        line is seen: its tokens are counted again beside the kinds, under the tier's names,
        and rise the way the kinds do. A request that goes on past a further line leaves the
        nearer line's surcharge charged beside the further one's, and one charged naming no
        model is charged at the attempt's own: neither is then exact
        (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`).

        Args:
          named: Claude's id for the message.
          usage: What it says the message has cost, as Anthropic spells each kind.
          model: The model that wrote it, or "" for one this message has not named, which is
            counted naming none until a report of it names one (:meth:`_identified`).
          under: The call an agent it started is running under, "" for the agent itself.
        """
        model = self._identified(
            named, self._asked(self._canonical(records.bare(model)))
        )
        counted: Counter[str] = Counter(
            {
                kind: int(usage.get(spelled) or 0)
                for kind, spelled in records.AS_IT_GOES.items()
                if usage.get(spelled)
            }
        )
        # The one-hour part of the writes, which the `message_delta` closing a message leaves
        # out while repeating their total: the most any copy of the message said is kept, so
        # one that is silent about it has not moved those writes back to five minutes.
        written: object = usage.get("cache_creation")
        if isinstance(written, dict) and (
            hour := int(
                cast("dict[str, Any]", written).get("ephemeral_1h_input_tokens") or 0
            )
        ):
            counted[records.HOUR] = hour
        before = self._seen.get(named) or Counter()
        whole = before | counted  # the request, as the most any copy of it has said
        said = records.serving(usage)
        was = self._served_at.get(named, ("", ""))
        if any(old and new and old != new for old, new in zip(was, said, strict=True)):
            self._attempting().inexact()  # two reports of it disagree about how it was served
        served = (was[0] or said[0], was[1] or said[1])
        self._served_at[named] = served
        counted.update(
            self._tiered(
                {kind: whole[kind] for kind in records.AS_IT_GOES},
                model,
                hour=whole[records.HOUR],
                tier=records.tier_of(served),
            )
        )
        rises = {
            kind: tokens
            for kind in set(counted) | set(before)
            if (tokens := counted[kind] - before[kind]) > 0
        }
        if any(counted[kind] < n for kind, n in before.items() if ">" in kind):
            # Past a further line than it was charged at, or past one at a tier a later report
            # of it was the first to say.
            self._attempting().inexact()
        risen = records.usage(rises)
        # A request the first time its message is told of, and the same request after: what
        # the rest add is what it came to, not another turn of the model in the average.
        asked = named not in self._seen
        # The most each kind has been said to be, since a `message_delta` names some kinds and
        # not others: one it left out has not gone back to nothing.
        self._seen[named] = before | counted
        work = self._background
        if under and work is not None:
            work.latest[under] = (named, model)
        # Whatever rose, the one-hour part of the writes alone included, which a later copy
        # of the message may be the first to say.
        if rises:
            if not model:
                self._attempting().inexact()  # charged at a model nobody named
            self._reported.setdefault((named, model), Counter()).update(rises)
            self._spends(risen, turn=asked, model=model)

    def _tiered(
        self,
        request: Mapping[str, float],
        model: str,
        *,
        hour: float = 0.0,
        tier: str = "",
    ) -> dict[str, float]:
        """Which of one request's tokens are past a long-context line or at a dearer tier.

        Off the list the agent's run prices by, whose lines are the ones it counts
        (`hmz.coganchor.prices.Listing.tiered`) -- or, for an agent no run drives, the list as
        it is kept. `tier` is the service tier the request was served at, "" for the standard.
        """
        listing = self._agent.prices
        return (prices.tiered if listing is None else listing.tiered)(
            request, model, hour=hour, tier=tier, place=self._placed
        )

    @property
    def _placed(self) -> str:
        """Where the process up is priced as served from (:attr:`~.claude_billing.Billed.place`).

        A subscription's included use, at 1x, only once an init confirmed it: until then what
        it spends is priced at the geography its environment asks, as a process not known is.
        """
        held = self._held
        if held is None:
            return ""
        if (
            held.billed.basis is claude_billing.Basis.SUBSCRIPTION
            and not held.billed.confirmed
        ):
            return claude_billing.unresolved("", held.env).place
        return held.billed.place

    def _classifies(self, told: str) -> None:
        """Reads how the process about to start is billed, and tells the try under way.

        What `claude auth status` says through the launch the process will have, its command
        line's settings among it, with its effective environment (:func:`~.claude_billing.
        classify`); kept, with what its managed sources say of it, to compare every later read
        with (:meth:`_drifts`). Managed sources that moved while this was read leave the
        process unresolved: what was read of them is not what it starts under.

        Args:
          told: The settings its command line says.

        Raises:
          Unrecoverable: For a try a strict cost cap holds that the run's strictness cannot
            hold the process's spending to, before anything of it is sent (:meth:`_bills`).
        """
        status = self._authed(told)
        around = self._surrounding
        billed = claude_billing.classify(status, around, pinned=self.strictly_capped)
        invalid = ""
        if around.read and self._launched_under() != around.stamp:
            invalid = "its managed settings changed while how it is billed was read"
            billed = claude_billing.invalidated(billed, invalid, around)
        self._bills(billed)
        self._held = claude_billing.Held(
            around, told, status, around.stamp, billed, self.strictly_capped, invalid
        )
        self._fresh = True

    def _bills(self, billed: claude_billing.Billed) -> None:
        """Tells the try under way how its process is billed, refusing it where a cap cannot hold.

        Refused before the try is told anything: a try told it is accounted or not known would
        answer for what it spent with a cost not known, when it spent nothing at all.

        Raises:
          Unrecoverable: Where a strict cost cap holds the try and the run's strictness cannot
            take what the process spends, before anything of the try is sent.
        """
        counting = billed.counting
        if self.strictly_capped and not self._agent.strictness.holds(counting):
            held = (
                '; it is accounted, which strict_cost_caps = "accounted" admits'
                if counting is Counting.ACCOUNTED
                else ""
            )
            said = f"claude: what this turn spends cannot be counted exactly: {billed.why}{held}"
            raise _Refused(1, ["claude"], "", said)
        # Told for good only once an init confirmed it: until a process says its init, what
        # an init says can still resolve how it is billed (a gateway, whatever signs it in),
        # and a try is told at that init (:meth:`_confirms`).
        if billed.confirmed:
            billed.charges(self._attempting())

    def _confirms(self, init: Mapping[str, Any]) -> None:
        """Reads how the process is billed again with what its `system/init` says.

        Said before the process's first request, so the try under way is told before it
        spends: a gateway only the init reveals is accounted from there, which a strict cap
        that takes only what is exact stops (:class:`~hmz.runtime.flowing.viewing.Uncounted`).
        """
        if self._held is not None:
            self._held = self._held.confirmed(init)
            self._held.billed.charges(self._attempting())

    def _spends(self, usage: Usage, **said: Any) -> None:
        """Charges a request as every session does, but not known where no init came first.

        A process says its `system/init` before its first request: a request reported by one
        that has not said it is spending under a classification nothing confirmed.
        """
        if self._held is not None and not self._held.billed.confirmed:
            (said.get("to") or self._attempting()).inexact()
        super()._spends(usage, **said)

    def _settles(self) -> None:
        """Reads the process's sign-in and managed settings again as a try of it ends.

        Each try launched here, however it ends. A difference from what the process launched
        under leaves the try not known where the process had begun to speak, and ends the
        process, so that the next try starts one classified afresh. A launch classified for a
        process that never started ran nothing and has nothing to read again: its
        classification goes, and the next try classifies its own.
        """
        if self._fresh:
            self._held, self._fresh = None, False
            return
        held = self._held
        if held is None or not self._drifts(held):
            return
        if held.billed.confirmed:
            self._attempting().inexact()
        self._shut()
        self._held = None

    def _drifts(self, held: claude_billing.Held) -> bool:
        """Whether what the command line cannot hold moved since the process launched.

        Its managed sources, which outrank the command line, and the credentials Claude
        stores itself: what `claude auth status` says through the same launch and settings.
        """
        return held.drifted(self._authed(held.told), self._stamped())

    def _stamped(self) -> str:
        """What the managed sources of the process up say of its classification, now.

        Read where the process reads them: its own copy of the server's settings, in its
        virtual home, once it has one. Nothing for a process whose layers nothing here reads.
        """
        if not self._surrounding.read:
            return ""
        if self._housed is None and self._last_seen is not None:
            return self._last_seen
        cache = (
            None if self._housed is None else self._housed.at / "remote-settings.json"
        )
        try:
            return claude_billing.stamp(ranked_managed(self._home(), cache))
        except Unreadable as failed:
            return f"unreadable: {failed}"  # never what a launch read

    def _launched_under(self) -> str:
        """What the account's managed sources say of the classification now, read afresh.

        The ones a process about to start reads: the account's own copy of the server's
        settings, which its virtual home is about to be given.
        """
        try:
            return claude_billing.stamp(ranked_managed(self._home()))
        except Unreadable as failed:
            return f"unreadable: {failed}"  # never what a launch read

    def _shut(self) -> None:
        """Ends the process up as every session does, what its managed sources said kept.

        Read before its virtual home goes with it, so that a try reading them again as it ends
        (:meth:`_settles`) reads what the process ran under, not a home no longer there.
        """
        if self._housed is not None and self._held is not None:
            self._last_seen = self._stamped()
        super()._shut()

    def _authed(self, told: str) -> dict[str, Any]:
        """What `claude auth status --json` says, run as this session's process is run.

        Through the same launch: its account's environment, its virtual home, the machine and
        the directory it runs in, and the settings its command line says. Nothing for an
        answer that is not one, which classifies nothing.

        Args:
          told: The settings the process's command line says.
        """
        argv = ["claude", "--settings", told, "auth", "status", "--json"]
        try:
            launch, environ, home = self._spawning(argv)
            try:
                done = run(
                    launch,
                    env=environ,
                    cwd=None if self._agent.anchor is not None else self._workspace(),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                    stdin=subprocess.DEVNULL,
                )
            finally:
                if home is not None:
                    home.drop()
            said: object = json.loads(done.stdout) if done.returncode == 0 else None
        except Exception:  # noqa: BLE001 -- a probe failing any way is the one fact
            # Building its launch (its home, its callbacks), running it, or reading what it
            # said: however the probe fails, it said nothing a classification can rest on.
            return {}
        if not isinstance(said, dict):
            return {}
        answer = cast("dict[str, Any]", said)
        # Signed out, by its own account: whatever else it says is not how it is billed.
        return {} if answer.get("loggedIn") is False else answer

    def _around(self) -> claude_billing.Environment:
        """The effective environment of a process about to start, as Claude Code resolves it.

        Nothing read for a `claude` started on another machine, or in a target's own
        environment, whose layers nothing here reads.
        """
        from hmz.harnessdrivers.engine import runs_elsewhere as elsewhere

        anchor = self._agent.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            return claude_billing.UNREAD
        try:
            managed_layers, ranked = layered(
                self._home(), self._project(), {"env": self._aliased()}
            )
        except Unreadable as failed:
            return claude_billing.unreadable(str(failed))
        return claude_billing.environment(managed_layers, ranked, self._environ())

    def _project(self) -> list[Mapping[str, Any]]:
        """The project's settings layers, as the Claude about to start reads them.

        Off this machine's disk; or, for a Claude that runs here on work of another machine,
        off that one, which is what this machine's mirror of it shows the CLI, fetched
        there rather than whatever the mirror holds before it fetches.

        Raises:
          Unreadable: For a file that is there and cannot be read, or a machine that cannot
            be reached or answers that it cannot.
        """
        from hmz.harnessdrivers.engine import fetched

        anchor = self._agent.anchor
        if anchor is None:
            return project_layers(Path(self._workspace()))
        layers: list[Mapping[str, Any]] = []
        for name in PROJECT:
            there = str(Path(self.cwd) / ".claude" / name)
            try:
                held = fetched(anchor, there)
            except (ValueError, OSError) as failed:
                raise Unreadable(there) from failed
            layers.append({} if held is None else parsed(held, there))
        return layers

    def _asked(self, model: str) -> str:
        """The model a request was asked of, where a report of its message names `model`.

        Behind an endpoint serving another vendor's model, where the process's choices of
        model were pointed at the agent's (:meth:`_aliased`), what a message says wrote it is
        whatever the endpoint calls the model that answered, which is no evidence of which
        was asked (:meth:`_strays`): where every choice points at one model, the request was
        asked of that one, as Claude's totals name it -- counted there as it comes; where
        they point at several, of none a message can tell, until the totals say. Anywhere
        else the message's name is the model's.

        Args:
          model: The model the report names, without the long-context mark, or "".

        Returns:
          The model to count it at, or "" for none.
        """
        if model and self._asked_of:
            return next(iter(self._asked_of)) if len(self._asked_of) == 1 else ""
        return model

    def _identified(self, named: str, model: str) -> str:
        """The model one message is counted at: the first its reports name, once and for all.

        One no report of which has named a model yet is counted naming none -- no model's
        long-context line read for it either -- until one does: what Claude's totals say of
        the answer is what says whose it was (:meth:`_settle`).

        Args:
          named: Claude's id for the message.
          model: The model this report names, without the long-context mark, or "".

        Returns:
          The model to count it at, or "" for none yet.
        """
        if known := self._served_by.get(named):
            return known
        if model:
            self._served_by[named] = model
        return model

    def _settle(
        self,
        risen: dict[str, Counter[str]],
        *,
        writing: dict[str, str] | None = None,
    ) -> tuple[dict[str, int], Usage, dict[str, Counter[str]]]:
        """Charges what the turn's totals say each model spent (:meth:`_tells_totals`).

        Args:
          risen: What the turn cost, model by model, as the `result` states it (:meth:`_spent`).
          writing: The latest message of each subagent still running, and the model each was
            counted at, for a result that leaves them running -- held open, or failing while
            they write; None for one that leaves nothing running.

        Returns:
          What each model spent in tokens, models that spent none omitted; what all of them
          were charged by kind, the one-hour writes and the long-context surcharges beside it;
          and what each model was charged so, as the attempt was told it.
        """
        models = self._tells_totals(risen, writing=writing or {})
        if writing is None:
            self._seen, self._served_by, self._served_at = {}, {}, {}
            self._opened, self._closed, self._done = set(), set(), set()
            self._pending = set()
        tokens = {
            model: total
            for model, said in risen.items()
            if (total := sum(said[kind] for kind in records.KINDS)) > 0
        }
        return tokens, records.usage(sum(models.values(), Counter[str]())), models

    def _tells_totals(
        self,
        risen: dict[str, Counter[str]],
        *,
        writing: Mapping[str, str] | None = None,
        stale: bool = False,
    ) -> dict[str, Counter[str]]:
        """Tells the attempt what Claude's totals say was spent, and whether that is exact.

        Each model is charged what its total rose by (:meth:`_rises`), with the one-hour part of
        its writes and the long-context and service-tier surcharges of the requests settled at
        it beside: the totals count every request that finished, and so they supersede what was
        counted of those requests live (`whole`). What a subagent still running is still
        writing -- a message the stream showed starting and not closing -- no total has yet:
        held back, and counted on as it was reported. A model whose total says it searched the
        web spent what no token counts and no price list here prices: not exact.

        Exact only where the requests the stream showed are the whole of what the totals hold:
        each request settled has an id, final usage a `message_delta` said, and one model whose
        total rose that its name can be (:func:`~.claude_records.candidates`); and at each
        model, the requests settled there add up, kind by kind, to exactly what its total rose
        by, and to the
        one-hour writes it states. Each request's surcharge and one-hour writes are then its
        own, and the charge is what was spent. Nothing is apportioned: anything else is not
        exact (:meth:`~hmz.coganchor.agents.metering.Attempt.inexact`), and neither is a
        request held back at a name the totals have not given that more than one model could
        have (:func:`~.claude_records.alike`); a latest message of a subagent still running
        that the stream neither showed closing nor still being written, charged at nothing;
        nor, against totals written down when a process ended (`stale`), a request it was
        still writing, charged at
        nothing beyond them, or one they do not hold, kept as it was reported, since they may
        be older than it.

        Args:
          risen: What each model spent since the last totals, models that spent none omitted.
          writing: The latest message of each subagent still running, and the model each was
            counted at, for totals that leave them running; empty for none.
          stale: Whether the totals were written down by a process that ended.

        Returns:
          What each model was charged by kind, with its one-hour writes and surcharges.
        """
        requests: dict[str, Counter[str]] = {}
        named: dict[str, str] = {}
        for (request, model), counted in self._reported.items():
            requests.setdefault(request, Counter()).update(counted)
            if model or request not in named:
                named[request] = model
        # Totals of a process that never said its `system/init`: spent under a classification
        # nothing confirmed, whatever they come to -- nothing among it.
        exact = stale or self._held is None or self._held.billed.confirmed
        going: set[str] = set()
        # Latest messages of subagents still running that the stream neither showed closing
        # nor showed being written: charged at nothing here, which is all that is known of
        # them, and counted on at the next totals, which say whether they hold them.
        pending: set[str] = set()
        for request in writing or {}:
            if request not in requests or request in self._closed:
                continue
            if request in self._opened:
                going.add(request)  # started and not closed: still being written
            else:
                pending.add(request)
                exact = False
        if stale:
            # What a process that ended was still writing: whether the totals it wrote down
            # hold it is not known, so it is charged at nothing beyond them.
            unclosed = {
                one
                for one in requests
                if one in self._opened and one not in self._closed
            }
            exact = exact and not unclosed
            pending |= unclosed
        mine: dict[str, list[str]] = {}
        for request in requests:
            if request in going or request in pending:
                continue
            if request in self._done:
                exact = False  # spans a settlement already made
                continue
            if not request or request not in self._closed:
                exact = False  # no id tells it apart, or what it came to was never said
            candidates = records.candidates(named[request], risen)
            if len(candidates) == 1:
                mine.setdefault(candidates[0], []).append(request)
                continue
            exact = False
            if stale and not candidates:
                going.add(request)  # perhaps spent after the totals were written down
        said: dict[str, Counter[str]] = {}
        for model, rise in risen.items():
            heard: Counter[str] = Counter()
            tiers: Counter[str] = Counter()
            for request in mine.get(model, []):
                whole = Counter(
                    {
                        kind: n
                        for kind, n in (self._seen.get(request) or Counter()).items()
                        if ">" not in kind
                    }
                )
                heard.update(whole)
                tiers.update(
                    self._tiered(
                        {kind: whole[kind] for kind in records.AS_IT_GOES},
                        model,
                        hour=whole[records.HOUR],
                        tier=records.tier_of(self._served_at.get(request, ("", ""))),
                    )
                )
                if self._hurried and not self._served_at.get(request, ("", ""))[0]:
                    exact = False  # asked to be fast, and nothing said how fast it was
            if any(heard[kind] != rise[kind] for kind in records.AS_IT_GOES) or (
                rise[records.HOUR] and heard[records.HOUR] != rise[records.HOUR]
            ):
                exact = False  # the requests settled here are not all its total holds
            if rise[records.SEARCHED]:
                exact = False  # it searched the web, which no price here prices
            # The one-hour writes, as the totals say them or else as the requests did, and never
            # more than the writes the totals settle.
            hour = min(rise[records.HOUR] or heard[records.HOUR], rise["cache_write"])
            # No surcharge on more of a kind than the totals settle: where they hold less than
            # its requests said, the charge is not exact above, and a surcharge on what they
            # dropped would charge for what was never spent.
            said[model] = Counter(
                {kind: rise[kind] for kind in records.AS_IT_GOES}
            ) + Counter(
                {
                    mark: min(n, rise[kind] if kind in records.AS_IT_GOES else hour)
                    for mark, n in tiers.items()
                    for kind in (mark.partition(">")[0],)
                }
            )
            if hour:
                said[model][records.HOUR] = hour
            # Served from where its process is priced: every kind of what the totals settle,
            # whether or not the stream showed a request of it, as :meth:`_tiered` marks one
            # -- which multiplies all the model comes to, its one-hour writes among it.
            if place := self._placed:
                for kind in records.AS_IT_GOES:
                    if said[model][kind] > 0:
                        said[model][f"{kind}>@{place}"] = said[model][kind]
        kept: dict[str, Counter[str]] = {}
        for (request, model), counted in self._reported.items():
            if request in going:
                kept.setdefault(model, Counter()).update(counted)
                if model not in self._counted and model == records.undated(model):
                    exact = False  # held back at a name more than one model could have
        attempt = self._attempting()
        if not exact:
            attempt.inexact()
        attempt.states(
            {model: records.usage(spent) for model, spent in said.items()},
            Usage(),
            {model: records.usage(counted) for model, counted in kept.items()},
            whole=True,
        )
        # What crossed the wire beyond what was counted live of the requests these totals
        # settle: what is pending is netted once the totals that settle it are read.
        whole = sum(risen.values(), Counter[str]())
        settled = sum(
            (
                counted
                for part, counted in self._reported.items()
                if part[0] not in going and part[0] not in pending
            ),
            Counter[str](),
        )
        owed = {
            kind: tokens
            for kind in set(whole) - {records.SEARCHED}
            if ">" not in kind and (tokens := whole[kind] - settled[kind]) > 0
        }
        self._done |= {
            one for one in requests if one not in going and one not in pending
        }
        self._pending = pending
        self._reported = {
            part: Counter(counted)
            for part, counted in self._reported.items()
            if part[0] in going or part[0] in pending
        }
        if owed:
            # Not a turn of the model: the requests it is settling up for have each been
            # counted already, and counting this as one more would put a turn in the average
            # that never happened.
            self._metered(records.usage(owed), turn=False)
        return said

    def _charge(
        self, said: dict[str, Any], *, holding: bool = False
    ) -> tuple[dict[str, int], Usage, dict[str, Usage]]:
        """Meter each reply now. Report the sum once on the turn's last answer.

        Returns:
          What the answer cost in tokens by model, by kind, and by model and kind -- a result
          held open adding to the answer it is held for.
        """
        work = self._background
        risen = self._spent(said)
        writing = (
            dict(work.latest.values())
            if work is not None and work.outstanding
            else None
        )
        tokens, cost, models = self._settle(risen, writing=writing)
        if work is not None:
            work.tokens.update(tokens)
            work.usage = work.usage + cost
            for model, spent in models.items():
                work.models.setdefault(model, Counter()).update(spent)
            if not holding:
                tokens, work.tokens = work.tokens, Counter()
                cost, work.usage = work.usage, Usage()
                models, work.models = work.models, {}
        return (
            tokens,
            cost,
            {model: records.usage(spent) for model, spent in models.items()},
        )

    def _running(self, running: str) -> str:
        """What to say where Claude is running another model than the one it was told.

        Claude Code takes a `--model` it does not know without a word and runs its own default
        in its place -- a turn that succeeds, on a model nobody chose, at that model's price.
        What it says it is running as it starts is the one place that shows.

        Args:
          running: The model its `system/init` says it is running.

        Returns:
          The warning, once a session, or "" where the model is the one it was told: the id
          itself, that id dated, an alias of Claude's own, or one an account set up and keeps
          under its own name.
        """
        asked = self._agent.config.model.removesuffix("[1m]")
        if (
            self._substituted
            or not asked
            or not running
            or asked in _ALIASES
            or re.fullmatch(re.escape(asked) + r"(-\d{8})?(\[1m\])?", running)
        ):
            return ""
        from hmz.harnessdrivers.engine import models

        try:
            held = {
                one.name for one in models.offered("claude", self._agent.node().name)
            }
        except (OSError, ValueError):
            held = set[str]()
        if asked in held:
            return ""
        self._substituted = True
        return (
            f"Claude Code does not know the model {asked!r} and is running {running}, "
            "its own default, in its place"
        )

    def _strays(self, spent: dict[str, int]) -> list[str]:
        """What to say where a model of Anthropic's spent part of a turn pointed away from them.

        What :meth:`_aliased` is there to prevent, said where it happens anyway -- a choice of
        model this Claude Code makes that nothing here knew to point. Read off what the turn
        spent by model, which is what Claude asked for and from whom: what a message says
        wrote it is whatever the endpoint calls the model, and Claude Code says nothing on
        its stream of a subagent that answers without reaching for a tool.

        Args:
          spent: Tokens spent this turn, per model, as :meth:`_spent` counts them.

        Returns:
          A warning for each such model, once a session.
        """
        if not self._aliasing:
            return []
        said: list[str] = []
        # A model a choice was pointed at is no stray: the account's own, for its subagents.
        chosen = set(self._aliasing.values())
        for model in spent:
            if (
                model in self._strayed
                or model in chosen
                or not _anthropic(model)
                or not model
            ):
                continue
            self._strayed.add(model)
            said.append(
                f"{model} answered part of this turn, which runs on "
                f"{self._runs_on(self._surroundings())}"
            )
        return said

    def _mode(self) -> str:
        """The permission mode a Claude started now is told, or "" for none.

        None for an agent with no fence. A fenced one runs at :data:`_BYPASS`, whatever its
        fence writes, except :data:`_ASKING` while the config asks for every request to be put
        to Humanize, and :data:`_DECLINED` where this machine's managed settings forbid
        `bypassPermissions` or the account was already found to.

        Returns:
          The mode, in Claude's own spelling.
        """
        if self._grant() is None:
            return ""
        if self._asks():
            return _ASKING
        if _BYPASS_OFF in self._forbidding or (
            isinstance(self._agent, ClaudeCodeAgent) and self._agent.declines()
        ):
            return _DECLINED
        return _BYPASS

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
        for an anchored session, whose Claude runs under another machine's settings -- what
        that one refuses is still found out as it refuses it.

        Returns:
          Each setting forbidding something, against the file that says so.
        """
        if self._agent.anchor is not None:
            return {}
        return managed(self._home())

    def _home(self) -> Path:
        """Claude's own home for the account, which the virtual home a Claude starts in copies.

        By Claude's own rule (:meth:`~hmz.harnessdrivers.Profile.directory`), read off the
        environment a Claude started now is composed with before its home is moved: an account
        may give it a `HOME` of its own, and that is where its home is.

        Returns:
          Where the account's `CLAUDE_CONFIG_DIR` moves it, else `.claude` under its `HOME`:
          the account's own, never the copy a process is given (:mod:`hmz.coganchor.homes`).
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

    def _declined(self, running: str) -> str:
        """Moves a Claude whose account forbids `bypassPermissions` to :data:`_DECLINED`.

        Claude told `bypassPermissions` on an account whose managed settings forbid it runs at
        `default` instead, which asks about everything, and says the mode it is at in its
        `system/init`. So a mode there other than the one it was told is the account saying
        no: the process is moved to :data:`_DECLINED` over the control protocol before the
        model has reached for anything, and the account is remembered, so that every Claude
        this agent starts on it from then on is told that mode outright. Anything it still
        asks about is answered yes, as at `bypassPermissions` it always is.

        Args:
          running: The mode its `system/init` says it is at, or "" where it says none.

        Returns:
          What to say about it, once an agent and account, or "".
        """
        if self._launching == _DECLINED and _BYPASS_OFF in self._forbidding:
            # Told it from the start, the managed settings having said so before it began:
            # said with its first turn, as a refusal found out is.
            return self._refused(f"{_BYPASS_OFF} in {self._forbidding[_BYPASS_OFF]}")
        if self._launching != _BYPASS or not running or running in (_BYPASS, _DECLINED):
            return ""
        self._send(
            json.dumps(
                {
                    "type": "control_request",
                    "request_id": f"hmz-{uuid.uuid4()}",
                    "request": {"subtype": "set_permission_mode", "mode": _DECLINED},
                }
            )
            + "\n"
        )
        self._launching = _DECLINED
        return self._refused()

    def _refused(self, why: str = "") -> str:
        """Remembers that `bypassPermissions` is refused this agent where it runs.

        Args:
          why: The managed setting that refuses it, and where, where one was read.

        Returns:
          What to say about it, the first time for the agent and account, and "" after.
        """
        if not isinstance(self._agent, ClaudeCodeAgent) or not self._agent.declined():
            return ""
        return (
            "claude: this account will not run an agent at bypassPermissions"
            + (f" ({why})" if why else "")
            + f", so it runs at {_DECLINED}, where what it asks for is granted"
        )

    def _listed(self, said: dict[str, Any]) -> None:
        """Keeps what a `system/init` lists as this conversation's slash commands and skills.

        Args:
          said: The `system/init`, as read. An init that lists neither -- a Claude older
            than the lists -- leaves what is known as it was.
        """
        if "slash_commands" not in said and "skills" not in said:
            return
        commands: list[Any] = said.get("slash_commands") or []
        skills: list[Any] = said.get("skills") or []
        self._commands = tuple(
            dict.fromkeys(one for one in [*commands, *skills] if isinstance(one, str))
        )
        self._skilled = frozenset(one for one in skills if isinstance(one, str))

    def natives(self) -> list[NativeCommand]:
        """What a chat may type to this conversation as at Claude Code's own prompt.

        Every command and skill its `system/init` lists, passed as typed: print mode expands a
        `/name` at the start of a user message as the interactive prompt does, and so it does
        an `@path`, reading the file into the turn itself. Less the names hmz keeps for its
        frontends and the commands only the interactive interface serves, which are listed as
        refused instead; and `/model` and `/effort`, which are called, so that the agent the
        chat records is the one the conversation runs as. `!` is the chat's own to emulate.

        Until a conversation has said its `system/init` -- before its first turn -- which
        commands it has is not known, and none is listed as passed: a chat then passes a `/`
        line naming no entry as text, which print mode expands as it
        would have anyway, rather than refusing a `/compact` it merely has not heard of yet. What is
        called and what is refused does not hang on what a conversation says, and is listed
        from the start: a `/model` typed as a chat's first line is called, not said.

        Returns:
          The catalog of `claude`.
        """
        fixed = [
            NativeCommand(
                "!",
                "",
                "run a shell command; its output goes into the next turn",
                "emulate",
            ),
            NativeCommand("@", "", "a file, read into the message", "pass"),
        ]
        kept = {*_RESERVED, *_INTERACTIVE, *_CALLED}
        listed = [
            NativeCommand(
                "/",
                name,
                "a skill" if name in self._skilled else "a Claude Code command",
                "pass",
            )
            for name in self._commands
            # A name opening on `_` is one Claude keeps for itself, not one it offers.
            if name not in kept and not name.startswith("_")
        ]
        return [
            *listed,
            *(NativeCommand("/", name, said, "call") for name, said in _CALLED.items()),
            *(
                NativeCommand("/", name, _INTERACTIVE_ABOUT, "refuse")
                for name in _INTERACTIVE
            ),
            *fixed,
        ]

    def _calls(self, prompt: str) -> str | None:
        """Serves a native `/model` or `/effort`, without the model being asked anything.

        Args:
          prompt: The turn's prompt.

        Returns:
          What to answer the turn with, or None where it is no such line, or not a native
          turn: a flow's prompt is text, whatever it starts with.
        """
        if (
            not self.native_turn
            or (called := _CALLING.fullmatch(prompt.strip())) is None
        ):
            return None
        named, given = called.group(1), called.group(2) or ""
        return self._remodel(given) if named == "model" else self._rethink(given)

    def _remodel(self, model: str) -> str:
        """Moves the conversation to another model, as Claude Code's own `/model` does.

        The agent is set up as running on it, so that the chat records the agent the
        conversation is and the next process this session starts -- a restart, an anchored
        turn -- is started on it. Where a process is up on the agent's account, it is moved
        too, over the control protocol's `set_model`, which it answers at once and which
        checks the name against what the account offers: a model it does not know is refused
        here, and the agent is put back. That holds for a process the next turn starts again
        anyway, its families to be pointed anew (:meth:`_aliased`), so that a second `/model`
        is checked as the first was. Where none is up, the next turn's `--model` says it, and a name
        Claude does not know is said then (:meth:`_running`).

        Args:
          model: The model, as Claude Code takes it: an alias or an id; "" to be told which.

        Returns:
          What to answer the turn with, a refusal included.
        """
        was = self._agent.config
        if not model:
            return f"Model: {was.model}"
        # Asked of the agent as it was, before it is anything else: a process up on its
        # account checks the name, whether or not the next turn goes on speaking to it.
        warm = self._up()
        try:
            self._agent.reconfigure(replace(was, model=model))
        except ValueError as refused:
            return str(refused)
        if not warm:
            # Cold: the next turn starts at the new model, and what it stands for there is
            # said when it does.
            return f"Set model to {model}"
        try:
            answered = self._control({"subtype": "set_model", "model": model})
        except BaseException:
            self._agent.reconfigure(was)
            raise
        if answered.get("subtype") != "success":
            self._agent.reconfigure(was)
            return str(answered.get("error") or f"Claude Code would not run {model!r}")
        self._modeled = model
        if self._stale():
            # The next turn starts another process anyway -- one whose families are pointed
            # for this model (:meth:`_aliased`) -- and what this one makes of the name is not
            # what that one will: it is said when that one starts.
            return f"Set model to {model}"
        said: dict[str, Any] = answered.get("response") or {}
        running = str(said.get("model") or "")
        return f"Set model to {model}" + (
            f" ({running})" if running and running != model else ""
        )

    def _rethink(self, effort: str) -> str:
        """Moves the conversation to another effort, as Claude Code's own `/effort` does.

        Claude has no control request for it, and `--effort` is read when it starts, so the
        agent is set up at the new rung and the next turn resumes the conversation in a
        process started at it (:meth:`_stale`). A rung the agent or this conversation was
        told by a flow goes: what the person said last is what it thinks at.

        Args:
          effort: The rung, in Claude's own words, or `auto` for none; "" to be told which.

        Returns:
          What to answer the turn with, a rung Claude has no word for included.
        """
        if not effort:
            return f"Effort: {self.effort or 'auto'}"
        try:
            self._agent.reconfigure(replace(self._agent.config, effort=effort))
        except ValueError as refused:
            return str(refused)
        self._agent.effort = self.effort = ""
        return f"Set effort to {effort}"

    def _up(self) -> bool:
        """Whether a process is up on this agent's account and home, the next turn's or not.

        Returns:
          False where none is, for an anchored session, whose process ends with each turn,
          and where the one up was started under another account or in another home.
        """
        proc = self._proc
        return (
            proc is not None
            and proc.poll() is None
            and self._agent.anchor is None
            and not self.elsewhere()
            and not self._relodged()
        )

    def _control(self, request: dict[str, Any]) -> dict[str, Any]:
        """Asks the process up something over the control protocol, and waits for its answer.

        Between turns, where nobody else is reading what it says: anything else it says while
        the answer is awaited -- the end of a turn of its own -- is read as a turn would read
        it, so that what that cost is still this session's.

        Args:
          request: The request, `subtype` and all.

        Returns:
          Claude's `response`: `subtype` `success` or `error`, and what it said with it.

        Raises:
          Failed: If Claude exits rather than answering.
        """
        proc = self._proc
        assert proc is not None  # noqa: S101
        assert proc.stdout is not None  # noqa: S101
        # What it says besides its answer -- the end of a turn of its own -- is charged to this
        # try under how the process is billed, read again before and after: told what an init
        # confirmed, and not known where it moved, the process then ended.
        moved = self._held_around()
        try:
            named = f"hmz-{uuid.uuid4()}"
            self._send(
                json.dumps(
                    {"type": "control_request", "request_id": named, "request": request}
                )
                + "\n"
            )
            with Watchdog(self, riding=lambda: self._proc) as watch:
                for line in proc.stdout:
                    watch.saw()
                    answered = _answer_to(line, named)
                    if answered is not None:
                        return answered
                    for _ in self._read(line):
                        pass  # nothing of a turn of ours: there is none
            status = proc.wait()
            if self._draining is not None:
                self._draining.join(timeout=DRAIN_SECONDS)
            complained = "".join(self._complaints)
            self._shut()
            raise Failed(status or 1, ["claude"], "", complained)
        finally:
            # However the ask ended: billing that moved, before it or since, leaves what was
            # drained not known and the process ended, even where the second read matches.
            if self._held_around(after=True) or moved:
                self._attempting().inexact()
                self._shut()
                self._held = None

    def _held_around(self, *, after: bool = False) -> bool:
        """Reads how the process up is billed around a control request, telling the try.

        Read again (:meth:`_drifts`): before the ask, a classification an init confirmed is
        told to the try, and one no init confirmed leaves it not known; either read finding
        the billing moved leaves it not known (:meth:`_control`, which ends the process).

        Args:
          after: Whether this is the read as the ask ends.

        Returns:
          Whether its billing moved.
        """
        held = self._held
        if held is None:
            return False
        if (self.strictly_capped and not held.pinned) or self._drifts(held):
            # Unpinned under a cap that came on since it launched, or its billing moved: what it
            # drains from here is not the classification's, priced as a process not known is.
            why = "its billing moved since it launched"
            self._held = replace(
                held,
                billed=replace(
                    claude_billing.invalidated(held.billed, why, held.env),
                    confirmed=held.billed.confirmed,
                ),
                invalid=why,
            )
            self._attempting().inexact()
            return True
        if not after:
            if held.billed.confirmed:
                held.billed.charges(self._attempting())
            else:
                self._attempting().inexact()
        return False

    def _hold(self, work: Background) -> None:
        """Arm the deadline just once. Only idle waiting gets watchdog credit."""
        with work.guard:
            if work.timer is None:
                work.timer = self._timer(
                    BACKGROUND_WAIT, lambda: self._due(work), across_rounds=True
                )
                work.timer.start()
            if work.waiting and self._watching is not None:
                work.quiet.close()
                work.quiet.enter_context(self._watching.held())

    def _due(self, work: Background) -> None:
        """Ask all remaining tasks to stop, even when the watchdog is off."""
        with work.guard:
            if self._background is not work or self._cutting():
                return
            if self._watching is not None:
                work.quiet.enter_context(self._watching.held())
            work.cleanup = self._timer(BACKGROUND_CLEANUP, lambda: self._overdue(work))
            work.cleanup.start()
            lines = work.stops()
        # A blocked stdin must never keep the cleanup timer from breaking the read.
        if lines:
            self._send(lines)

    def _overdue(self, work: Background) -> None:
        """Break the blocked read on this attempt only. Never retry a timed-out prompt."""
        with work.guard:
            if self._background is not work or self._cutting():
                return
            work.overdue = True
            super()._cuts()

    def close(self) -> None:
        """Do not retry the prompt when closing the session breaks a held read."""
        if (
            self._background is not None
            and self._background.timer is not None
            and not self._cutting()
            and not self._agent.stopped
        ):
            self.interrupt(why="the session was closed")
        super().close()

    def _attempt(self, prompt: str, schema: type[BaseModel] | None) -> Iterator[Event]:
        """Tie the hold to this stream, including all exits through cuts and failures."""
        try:
            yield from super()._stream(prompt, schema=schema)
        except (subprocess.CalledProcessError, OSError, ValueError) as error:
            work = self._background
            if not (work and work.timer) or self._wedged:
                raise
            if not self._cut:
                # Retrying the original prompt after Claude has already answered
                # could repeat its side effects and launch the same tasks twice.
                if isinstance(error, Failed) and not isinstance(error, Unrecoverable):
                    raise Unrecoverable(
                        error.returncode,
                        error.cmd,
                        error.output,
                        error.stderr,
                        fault=error.fault,
                        fix=error.fix,
                    ) from error
                raise
            # The reader normally reconstructs a cut answer from streamed text.
            # It cannot see the replies Claude has already charged to this turn.
            models = {model: Counter(spent) for model, spent in work.models.items()}
            heard: dict[str, Counter[str]] = {}
            for (request, model), counted in self._reported.items():
                if request not in self._pending:
                    heard.setdefault(model, Counter()).update(counted)
            for model, fed in heard.items():
                if model:
                    models.setdefault(model, Counter()).update(fed)
            yield Event(
                kind="result",
                text="\n".join(self._sofar).strip(),
                tokens=work.tokens
                + Counter(
                    {
                        model: int(records.usage(fed).total)
                        for model, fed in heard.items()
                    }
                ),
                spent=work.usage + records.usage(sum(heard.values(), Counter[str]())),
                models={model: records.usage(spent) for model, spent in models.items()},
            )
        finally:
            if work := self._background:
                with work.guard:
                    self._background = None
                    if work.timer is not None:
                        work.timer.cancel()
                    if work.cleanup is not None:
                        work.cleanup.cancel()
                work.quiet.close()
                if work.outstanding:
                    # A ceiling, failure or abandoned stream must not let this
                    # process answer a different turn with its late notifications.
                    self._shut()
                if work.cleanup is not None and work.timer is not None:
                    # No late stop requests on a reused stream. EOF during
                    # cleanup is a failed wait, even before the grace runs out.
                    work.timer.join()
                    if (work.overdue or work.outstanding) and not self._cutting():
                        raise Unrecoverable(
                            1, ["claude"], "", work.timeout(BACKGROUND_WAIT)
                        )

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Takes one turn, again at :data:`_DECLINED` where Claude refused `bypassPermissions`.

        Claude will not start at `bypassPermissions` as root outside a sandbox it was told of
        (`IS_SANDBOX=1`): it says so on stderr and exits before it has read the turn -- and
        root is a container's usual user, where the CLI runs in one. That is the mode
        disallowed as surely as an account's managed settings disallow it, so the turn is
        taken again at :data:`_DECLINED`, as every later one of the agent is on that account.

        Args:
          prompt: The input prompt for this turn.
          schema: The shape to answer in, or None to take what the agent says.

        Yields:
          What the agent said, in the order it said it.

        Raises:
          Failed: If the turn failed for anything else, or after it had begun.
        """
        if (called := self._calls(prompt)) is not None:
            # A person's `/model` or `/effort`, which Claude's own prompt answers without
            # asking the model anything: the turn is the confirmation, and costs nothing.
            yield Event(kind="result", text=called)
            return
        began = False
        try:
            for event in self._launched(prompt, schema):
                began = True
                yield event
        except Unrecoverable:
            raise
        except Failed as failed:
            if self._draining is not None:
                self._draining.join(timeout=DRAIN_SECONDS)
            said = f"{failed.stderr or ''}{''.join(self._complaints)}"
            if began or self._launching != _BYPASS or _ROOT not in said:
                raise
            self._shut()
            if refused := self._refused():
                yield Event(kind="notice", text=refused)
            if not isinstance(self._agent, ClaudeCodeAgent):
                raise
            yield from self._launched(prompt, schema)

    def _launched(self, prompt: str, schema: type[BaseModel] | None) -> Iterator[Event]:
        """One process taking the turn, what it saved counted if it fails, and its billing read.

        A try refused before anything of it was sent spent nothing and saved nothing. Every
        other try, however it ends, has its process's billing read again as it does
        (:meth:`_settles`).
        """
        refused = False
        try:
            yield from self._attempt(prompt, schema)
        except _Refused:
            refused = True
            raise
        except Failed:
            self._salvaged()
            raise
        finally:
            if not refused:
                self._settles()

    def _read(self, line: str) -> Iterator[Event]:
        """Reads one event Claude wrote, as the things it says the agent did.

        A message carries a list of parts, and thinking, speaking and reaching for a tool can
        all be in the same one -- so every part is read, not the first that says anything.
        What was thought and what was said are read there, whole: Claude closes each part with
        a message of its own, so the utterance is already the utterance rather than fragments
        of one. Only the reach for a tool is read out of the fragments, by `_streaming`, and
        only because the fragments of that one are the whole of what is being waited for.

        Args:
          line: The line, as written.

        Yields:
          What it said, which is nothing for a line saying nothing worth showing: a tool's
          result coming back, a fragment of words still being written, or something a later
          Claude has added -- the `keep_alive` lines 2.1.333 writes while a turn waits on
          the API among them.
        """
        try:
            said: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            return  # not ours: Claude prints the odd plain line among the JSON
        work = self._background
        if work is not None:
            if said.get("type") == "system":
                with work.guard:
                    ended = work.system(said)
                    if work.cleanup is None and (
                        not work.waiting
                        or said.get("subtype") == "init"
                        or said.get("status") == "requesting"
                    ):
                        work.quiet.close()
                    # A reply can start more work during the bounded cleanup.
                    lines = work.stops() if work.cleanup is not None else ""
                if lines:
                    self._send(lines)
                for launched in ended:
                    if agent := self._fleet.pop(launched, ""):
                        yield Event(kind="subagent-ends", text=agent, whose=launched)
            elif said.get("type") == "user" and said.get("isReplay"):
                work.delivered(said)
                # An echo may precede its command_lifecycle. It neither starts
                # an autonomous turn nor delivers a second tool result.
                return
        if said.get("type") in ("stream_event", "assistant", "user") and (
            self._ours is False or (self._lifecycle and self._ours is None)
        ):
            # A turn Claude started by itself: an answer of ours begins only once Claude says
            # it has taken our prompt up. What it says is not ours to show; what it costs is
            # still this session's, as it goes.
            self._ours = False
            if said.get("type") == "assistant":
                self._live(said)
            elif said.get("type") == "stream_event":
                event: dict[str, Any] = said.get("event") or {}
                if event.get("type") in ("message_start", "message_delta"):
                    for _ in self._streaming(
                        event, str(said.get("parent_tool_use_id") or "")
                    ):
                        pass  # those two say what a message cost, and nothing to show
            return
        if said.get("type") == "stream_event":
            yield from self._streaming(
                cast("dict[str, Any]", said.get("event") or {}),
                str(said.get("parent_tool_use_id") or ""),
            )
        elif (
            said.get("type") == "system" and said.get("subtype") == "task_notification"
        ):
            # A task of an earlier turn has ended. Read into whatever turn is open, and
            # otherwise the start of one of Claude's own.
            if self._lifecycle and self._ours is None:
                self._ours = False
        elif said.get("type") == "control_request":
            # Claude waits on the answer, so one left unanswered is a turn that never ends.
            self._answer(said)
        elif said.get("type") == "command_lifecycle":
            # What Claude answers a word put into a turn with, under the uuid it was sent
            # with: `queued` the moment it has been read off stdin, `started` once it is in
            # front of the model, `completed` when its answer is done. Only `started` is the
            # agent having heard -- the other two are the pipe and the answer.
            self._lifecycle = True
            named = str(said.get("command_uuid") or "")
            if said.get("state") == "started" and named and named == self._ticket:
                if self._ours is False:
                    # Taken into a turn Claude is running by itself, whose `result` then
                    # answers it: an answer that is not the prompt's own.
                    self._merged = True
                else:
                    self._ours = True
            elif said.get("state") == "started":
                words = self.took(named)
                if words is None and named and self._ours is None:
                    # Taken up under a name hmz never gave: a turn Claude queued for itself.
                    self._ours = False
                elif words is not None and self._ours is False:
                    # A word put in, taken into a turn of Claude's own and answered there,
                    # by a `result` that is no answer of ours: none is owed for it.
                    with self._writing:
                        self._owed -= 1
                    yield Event(kind="took", text=words)
                elif words is not None:
                    self._ours = True
                    if self._answering:
                        # Taken into the answer under way, which the `result` ending it is
                        # the answer to as well: no answer of its own is coming.
                        with self._writing:
                            self._folded += 1
                    else:
                        # Taken after the last answer closed: the next is this one's.
                        self._answering = True
                    yield Event(kind="took", text=words)
        elif said.get("type") == "system" and said.get("session_id"):
            # Noted, not taken: this is the first line out, said before anything can go
            # wrong, and a session is only opened by a turn that lands in it. But the run's
            # from here, whose log this is from its first line whether or not the turn lands.
            self._named = str(said["session_id"])
            self._resuming = None  # whatever it was told to go on in, it has
            if self._id is None:
                self._tells(self._named)
                if self._named != self._forked_from:
                    # Never the conversation a fork was cut from: going on in that would be
                    # writing the fork's turn into its parent.
                    self._tried_in = (self._nth_ask, self._named)
            if said.get("subtype") == "init":
                self._listed(said)
                self._confirms(said)
            if said.get("subtype") == "init" and (
                instead := self._running(str(said.get("model") or ""))
            ):
                yield Event(kind="notice", text=instead)
            if said.get("subtype") == "init" and (
                instead := self._declined(str(said.get("permissionMode") or ""))
            ):
                yield Event(kind="notice", text=instead)
        elif said.get("type") == "result":
            if self._lifecycle and not self._ours:
                # The end of a turn Claude started by itself: what it cost is this session's,
                # and what it said is nobody's answer.
                self._settle(self._spent(said))
                self._ours, merged, self._merged = None, self._merged, False
                if merged:
                    # The prompt it took in is owed an answer that is not coming, and a turn
                    # sent again is one Claude is not busy with.
                    self._answering = False
                    with self._writing:
                        self._owed, self._folded = 0, 0
                    raise Failed(
                        1,
                        ["claude"],
                        "",
                        "claude took the prompt into a turn of its own",
                        fault="contended",
                    )
                return
            if work is not None:
                with work.guard:
                    ours = work.answered(said)
                    failed = ours and (_ceiling(said) or _result_failure(said))
                    lines = work.stops() if failed else ""
                if work.outstanding and not failed:
                    # Keep the original answer open. A word taken during the
                    # wait is folded into this same answer by command_lifecycle.
                    self._charge(said, holding=True)
                    self._worded.clear()
                    self._ours = True
                    self._hold(work)
                    return
                if work.outstanding:
                    if lines:
                        self._send(lines)
                    with self._writing:
                        self._owed, self._folded = 1, 0
            self._ours = None
            self._answering = False
            worded, self._worded = "\n".join(self._worded).strip(), []
            # A turn cut short rather than a turn failed: it lands, as any other does, on
            # what the agent had said by then.
            cut = "the model's maximum of output tokens" if _ceiling(said) else ""
            if not cut and (failure := _result_failure(said)):
                # Claude has emitted `subtype: success` with `is_error: true`, so neither
                # field is sufficient alone. The remaining reasons also guard a malformed
                # success result that arrives while Claude is still asking to use a tool.
                tokens, risen, models = self._charge(said)
                yield Event(
                    kind="failed",
                    text=failure,
                    tokens=tokens,
                    spent=risen,
                    models=models,
                )
                return
            if self._named is not None:
                self._adopt(self._named)  # a turn has landed, so the session is open
            tokens, risen, models = self._charge(said)
            for stray in self._strays(tokens):
                yield Event(kind="notice", text=stray)
            # The turn is over, so what it reached for is nothing the next one has to know
            # about: a session takes thousands of turns, and these would grow with all of them.
            self._reaching, self._announced = {}, set()
            answer = str(said.get("result") or "")
            if (
                work is not None
                and self._shaping is not None
                and said.get("structured_output") is not None
            ):
                answer = json.dumps(said["structured_output"])
            yield Event(
                kind="result",
                text=worded if cut else answer,
                tokens=tokens,
                spent=risen,
                cut=cut,
                models=models,
            )
        elif said.get("type") == "assistant":
            self._live(said)
            for part in said.get("message", {}).get("content", []):
                if part.get("type") == "text" and part.get("text", "").strip():
                    if not said.get("parent_tool_use_id"):
                        self._worded.append(part["text"])
                    yield Event(kind="text", text=part["text"])
                elif (
                    part.get("type") == "thinking" and part.get("thinking", "").strip()
                ):
                    yield Event(kind="reasoning", text=part["thinking"])
                elif part.get("type") == "tool_use":
                    marked = str(part.get("id") or "")
                    if work is not None and not said.get("parent_tool_use_id"):
                        work.called(marked, str(part.get("name") or ""))
                    if marked and marked in self._announced:
                        # Said as the model reached for it, rather than here where the whole
                        # of what it reached with has finally arrived. Saying it again would
                        # be two rows for one call.
                        continue
                    called: dict[str, Any] = part.get("input") or {}
                    yield from self._called(
                        marked, str(part.get("name") or "tool"), about(called)
                    )
        elif said.get("type") == "user":
            # A tool answering, which is the only thing said back to Claude on this stream
            # that is worth reading: one of them is an agent of its own having finished.
            content: object = said.get("message", {}).get("content", [])
            # Plain text where Claude says something back in the user's place, as after a
            # `/compact`: no tool answers there.
            parts = cast("list[Any]", content) if isinstance(content, list) else []
            for each in parts:
                if not isinstance(each, dict):
                    continue
                part = cast("dict[str, Any]", each)
                if part.get("type") != "tool_result":
                    continue
                marked = str(part.get("tool_use_id") or "")
                if work is not None and not part.get("is_error"):
                    with work.guard:
                        if work.launched(marked, said):
                            # A receipt for an agent that runs on, whatever it is writing.
                            continue
                if work is not None:
                    # An agent run in the foreground has written its last message.
                    work.latest.pop(marked, None)
                if was := self._fleet.pop(marked, ""):
                    yield Event(kind="subagent-ends", text=was, whose=marked)

    def _streaming(self, event: dict[str, Any], under: str) -> Iterator[Event]:
        """Reads one piece of a message Claude is still writing.

        `--include-partial-messages` is on for one thing, and this is it. A tool call is
        announced here the moment the model reaches for it; in the message that carries the
        call it is announced only once the arguments have all arrived, and for a `Write` those
        arguments are the file. Between the two the turn says nothing whatever, which is a
        minute of silence on a large edit and reads from outside as an agent that has hung.

        Nothing else is read from here but what each message came to, which nothing else says.
        What was thought and what was said arrive whole on the message Claude closes each part
        with, and that is the utterance rather than the fragments of one -- a row per fragment
        is a paragraph broken into fifty answers.

        Args:
          event: What the line carried, which is Anthropic's own streaming event.
          under: The tool call this message is being written under -- "" for the agent's own
            and the id of the call for an agent it started. Both are written on this one
            stream, and each numbers the blocks of its own messages from zero.

        Yields:
          The call, as soon as there is enough of its arguments to say what it is about.
        """
        at = (under, int(cast("int", event.get("index") or 0)))
        match event.get("type"):
            case "content_block_start":
                block = cast("dict[str, Any]", event.get("content_block") or {})
                if block.get("type") == "tool_use":
                    self._reaching[at] = _Reaching(
                        marked=str(block.get("id") or ""),
                        named=str(block.get("name") or "tool"),
                    )
            case "content_block_delta":
                delta = cast("dict[str, Any]", event.get("delta") or {})
                reaching = self._reaching.get(at)
                if (
                    reaching is None
                    or reaching.said
                    or delta.get("type") != "input_json_delta"
                ):
                    return
                reaching.arriving += str(delta.get("partial_json") or "")
                if words := arriving(reaching.arriving):
                    reaching.said = True
                    yield from self._called(reaching.marked, reaching.named, words)
            case "content_block_stop":
                reaching = self._reaching.pop(at, None)
                if (
                    reaching is None
                    or reaching.said
                    or reaching.marked in self._announced
                ):
                    # Said as the model reached for it, or said by the message that carries
                    # the call whole -- which lands a moment before this on a Claude that is
                    # keeping up. Either way this is the second time round.
                    return
                # Nothing among the arguments said anything early enough to say it with, and
                # no message has carried the call. They have all arrived now, so they are read
                # the way that message would have read them: one call reads as one row
                # whichever of the two got there first.
                reaching.said = True
                try:
                    whole = json.loads(reaching.arriving or "{}")
                except json.JSONDecodeError:
                    whole = {}
                yield from self._called(
                    reaching.marked,
                    reaching.named,
                    about(cast("dict[str, Any]", whole))
                    if isinstance(whole, dict)
                    else "",
                )
            case "message_start":
                message = cast("dict[str, Any]", event.get("message") or {})
                named, model = (
                    str(message.get("id") or ""),
                    str(message.get("model") or ""),
                )
                self._messages[under] = (named, model)
                self._opened.add(named)
                # Its prompt, which is spent as the request is made: a process that dies before
                # the message closes has still spent it.
                if usage := cast("dict[str, Any]", message.get("usage") or {}):
                    self._rose(named, usage, model, under=under)
            case "message_delta":
                # What the message came to, which the messages carrying its parts never say:
                # each states the output as it stood when the message began. Read as it
                # lands, a turn writing a hundred thousand tokens is a turn the budget and
                # the rate see writing them, rather than a few hundred and then the rest at
                # the end -- past a cap that was meant to stop it on the way.
                # Its usage final only where the delta says what the output came to.
                named, model = self._messages.get(under, ("", ""))
                usage = cast("dict[str, Any]", event.get("usage") or {})
                self._rose(named, usage, model, under=under)
                if "output_tokens" in usage:
                    self._closed.add(named)
            case _:  # the fragments of words
                pass

    def _called(self, marked: str, named: str, about_it: str) -> Iterator[Event]:
        """One tool call, as the row a transcript has room for.

        Args:
          marked: Claude's own id for the call, which is what pairs an agent this one started
            with the result that ends it.
          named: What the tool is called.
          about_it: What it was called on, as far as anybody knows it yet.

        Yields:
          The call: `Read src/x.py`, `Bash git status`. As a `subagent` where what it starts
          is an agent of its own, since a fleet under a turn is agents rather than tool calls.
        """
        if marked:
            self._announced.add(marked)
        said_as = f"{named} {about_it}".strip()[:120]
        if named in _FLEET:
            self._fleet[marked] = said_as
            yield Event(kind="subagent", text=said_as, whose=marked)
            return
        yield Event(kind="tool", text=said_as)

    def _answer(self, said: dict[str, Any]) -> None:
        """Answers something Claude asked of us over the same stream the turn is read from.

        Two kinds arrive here. The tool Claude uses to ask a person a question is put to the
        person. Everything else is a permission -- and while a fenced agent runs at `manual`
        and asks before every tool that would change something, every one of those asks lands
        here, which is Humanize taking the deciding rather than skipping it. A flow
        watches its agent rather than gating it, so those are allowed with the input they came
        with, unless something hung on `PermissionRequest` says otherwise -- a moment a refusal
        actually stops the agent at, because it is one the backend waits on. It is the second
        of the two here: Claude runs its own hook table first, which is where `PreToolUse` is
        served from and where a refusal means this is never asked at all.
        What the account itself will not allow at all -- the hard `deny` list an organisation
        ships -- the CLI refuses before it ever asks, so a yes here is a yes to what the
        account leaves decidable and nothing more. A question nobody is there to answer is
        refused, which Claude reads as the tool having been declined and carries on from,
        rather than waiting on a reply that is not coming.

        An agent whose fence writes nothing is no exception: what it may change is the fence's
        to hold, and a write it is granted here the fence still refuses.

        Args:
          said: The `control_request`, as read.
        """
        asked: dict[str, Any] = said.get("request") or {}
        if (
            asked.get("subtype") == "hook_callback"
            and asked.get("callback_id") == _GATE
        ):
            # `PreToolUse`, served over the stream where the managed settings drop a table:
            # answered as the relay a table runs answers it, by the same function.
            self._reply(
                said,
                json.loads(answers(json.dumps(asked.get("input")), self._agent.hooks)),
            )
            return
        called: dict[str, Any] = asked.get("input") or {}
        given: dict[str, str] = {}
        tool = str(asked.get("tool_name") or "")
        if tool != _ASKS:
            asking = self._fire(
                Moment.PERMISSION_REQUEST,
                tool=tool,
                about=about(called),
                called=called,
            )
            if asking.refused:
                self._reply(
                    said,
                    {
                        "behavior": "deny",
                        "message": asking.because or f"{tool} was refused",
                    },
                )
                return
        else:
            for raw in cast("list[Any]", called.get("questions") or []):
                question = cast("dict[str, Any]", raw)
                wanted = str(question.get("question") or question.get("header") or "")
                offers: list[Any] = question.get("options") or []
                offered = tuple(
                    str(cast("dict[str, Any]", option)["label"])
                    for option in offers
                    if isinstance(option, dict)
                    and cast("dict[str, Any]", option).get("label")
                )
                answer = self._agent.asked(Question(text=wanted, options=offered))
                if answer is None:
                    self._reply(said, {"behavior": "deny", "message": "nobody to ask"})
                    return
                given[wanted] = answer
        self._reply(
            said,
            {
                "behavior": "allow",
                "updatedInput": {**called, "answers": given} if given else called,
            },
        )

    def _reply(self, said: dict[str, Any], answer: dict[str, Any]) -> None:
        """Writes one answer back to Claude, against the request it answers.

        Args:
          said: The `control_request` being answered.
          answer: What to answer it with.
        """
        self._send(
            json.dumps(
                {
                    "type": "control_response",
                    "response": {
                        "subtype": "success",
                        "request_id": said.get("request_id"),
                        "response": answer,
                    },
                }
            )
            + "\n"
        )

    def _carry(self, cwd: str) -> None:
        """Copies this conversation to where a Claude run in another directory looks for it.

        Claude keeps a conversation as `projects/<the directory, spelled as a name>/<id>.jsonl`
        under its home, and `--resume <id> --fork-session` reads it from under the directory
        it is run in -- which, for an agent whose turns land on another machine and whose
        Claude runs here, is this machine's mirror of the directory the fork works in. So a
        fork opened elsewhere is given a copy there to be cut from; the copy is this
        conversation as it stands, which is what the fork carries on from. Each is written
        whole before it is moved into place, so that a fork reading one as another writes it
        finds it whole.

        A conversation recalled from a copy of where it was kept stands as that copy has it:
        its own transcript there -- the longest, where it has more than one, another being one
        an earlier fork left in a directory of its own, as the conversation stood then -- as
        brought in, and not a transcript this agent kept in `cwd` before.

        Args:
          cwd: The directory the fork is to work in.

        Raises:
          NotImplementedError: For an agent whose Claude runs on another machine -- that
            machine's own, or one under a harness put elsewhere -- which keeps its
            conversations there rather than here.
          RuntimeError: If this conversation cannot be found where Claude keeps it.
          ValueError: If `cwd` is outside the workspace the agent's turns land in.
        """
        import filecmp
        import glob

        from hmz import atomic
        from hmz.harnessdrivers.engine import runs_elsewhere as elsewhere

        anchor = self._agent.anchor
        if anchor is not None and (anchor.native or elsewhere(anchor)):
            raise NotImplementedError(
                "claude cannot carry a conversation into another directory on another machine"
            )

        # Where this agent's sessions are, which is its run's directory for them rather than
        # Claude's home wherever a turn keeps them there.
        kept = self._agent.kept()
        assert kept is not None  # noqa: S101 -- Claude's home is always known
        projects = kept / "projects"
        name = f"{self.id}.jsonl"
        literal = glob.escape(name)
        found: Path | None
        if (recalled := self._recalled_from) is not None:
            copies = list(recalled.glob(f"projects/*/{literal}"))
            longest = max(copies, key=lambda one: one.stat().st_size, default=None)
            found = None if longest is None else projects / longest.parent.name / name
        else:
            found = self._written(self.id)
        if found is None or not found.is_file():
            raise RuntimeError(f"claude: no conversation {self.id} under {projects}")
        for spelled in self._spelled(cwd):
            there = projects / _project(spelled)
            there.mkdir(parents=True, exist_ok=True)
            copy = there / name
            if copy == found or (
                copy.is_file() and filecmp.cmp(found, copy, shallow=False)
            ):
                continue
            with found.open("rb") as reading:
                atomic.writes(copy, reading)

    def _tells_answer(self, end: Event) -> None:
        """Says nothing: each answer was told the attempt as it settled (:meth:`_settle`)."""

    def _pursue(self, objective: str) -> str:
        """Runs the turn as Claude Code's own ``/goal``, which print mode expands like any other.

        Claude keeps the session going itself, by refusing to stop while the objective is
        unmet, so the turn is over only once it has been reached or given up on.
        """
        return self._goal_turn(f"/goal {objective}")


class ClaudeCodeAgent(AgentBase):
    """Claude Code, driven over its streaming JSON protocol so a turn can be talked to."""

    service_tiers = ("default", "fast")

    #: Every moment a turn passes through, and three more: Claude asks before it uses a tool,
    #: over the same stream the turn is read from, and waits for the answer -- so this is the
    #: one backend here where a hook can say no to something and have the agent hear it -- and
    #: it says on the same stream when it starts an agent of its own and when that one is done.
    moments: ClassVar[frozenset[Moment]] = (
        EVERYWHERE | SUBAGENTS | {Moment.PERMISSION_REQUEST}
    )

    #: Claude keeps itself going toward an objective, which is what `pursue` reaches for.
    pursues: ClassVar[bool] = True

    #: What it counts, read off the same table its driver reads a usage with, so that
    #: what a run is told this backend reports is what its driver actually parses.
    counts: ClassVar[frozenset[str]] = frozenset(records.KINDS)

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent that has found out nothing about its accounts yet.

        Args:
          config: The model and effort every session of this agent runs at.
          name: What to call this agent, defaulting to one nothing else answers to.
        """
        super().__init__(config, name=name)
        #: The accounts found to forbid `bypassPermissions`, by name: one refusal is the whole
        #: cost of finding out, rather than one per process started.
        self._declining: set[str] = set()
        self._versions: set[str] = set()
        self._probing = threading.Lock()
        self._noting = threading.Lock()

    @property
    def attributes(self) -> bool:
        """True: every model Claude ran is reported with what it spent.

        Each message names the model that wrote it as it lands, and the totals each turn ends
        on (`modelUsage`) name every model the process ran -- its subagents' and its own side
        requests' included -- with what each of them spent, which is what each is charged
        at. A result without those totals would say nothing of the side requests no message
        shows; Claude Code's results carry them.
        """
        return True

    def check_background(self, probe: Callable[[], None]) -> None:
        """Check only the first opted-in launch on each account of this agent."""
        account = self.node().name
        with self._probing:
            if account not in self._versions:
                probe()
                self._versions.add(account)

    def declines(self) -> bool:
        """Whether the account this agent is on now is known to forbid `bypassPermissions`."""
        with self._noting:
            return self.node().name in self._declining

    def declined(self) -> bool:
        """Notes that the account this agent is on now forbids `bypassPermissions`.

        Returns:
          Whether this is the first anybody has heard of it, and so something to say.
        """
        account = self.node().name
        with self._noting:
            if account in self._declining:
                return False
            self._declining.add(account)
            return True

    def natively(self, fence: Fence) -> Fence:
        """None of it: Claude is fenced from outside, on every machine.

        Claude Code has a sandbox of its own -- `sandbox` in its settings, with paths to read
        and write and domains to reach, and `failIfUnavailable` to refuse to start without it
        -- and it does not hold what a fence has to. It is put around the commands the Bash
        tool runs and nothing else: Claude's own process, the MCP servers it starts, and the
        hooks and status line a user's settings name all run outside it, reaching every path
        and host the user can. Its file tools are held by permission rules instead, which are
        a check in the process a tool runs in and not a wall. A fence is the CLI and
        everything it starts, so the sandbox enforces no part of one.

        Nor can it be turned on beneath the fence from outside for good measure. On Linux it
        is bubblewrap, which builds its view of the filesystem by mounting, and a process
        Landlock holds may not mount. Nor can it start at all on a host that gives no
        unprivileged process a user namespace, or that lacks the `socat` it relays the
        network through -- which a 2.1.284 told `failIfUnavailable` answers by not starting.

        What Claude is told is the web tools taken away where the fence cuts the network (see
        :data:`_WEB_TOOLS`), which the wall cannot do for it, and its file-writing tools where
        the fence writes nothing (see :data:`_WRITING_TOOLS`), so that it does not reach for
        what the wall would refuse.

        Args:
          fence: The fence this agent is held to.

        Returns:
          `fence`, unchanged.
        """
        return fence

    def new(self, cwd: str | os.PathLike[str] | None = None) -> ClaudeCodeSession:
        """Opens a new Claude Code session, in the directory it is given or in this one."""
        return ClaudeCodeSession(self, cwd)
