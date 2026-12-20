"""What a Claude Code process says on its stream, read as the engine's events.

The layer of a Claude Code session (:class:`~.claude_agent.ClaudeCodeSession`) above its
accounting (:mod:`.claude_accounting`): each line Claude writes, the calls it makes and the
questions it asks, what policy refused it, and the hold on background work it left running.
"""

from __future__ import annotations

import json
import re
import uuid
from abc import abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from hmz.harnessdrivers.engine import (
    BACKGROUND_CLEANUP as _DEFAULT_BACKGROUND_CLEANUP,
)
from hmz.harnessdrivers.engine import (
    BACKGROUND_WAIT as _DEFAULT_BACKGROUND_WAIT,
)
from hmz.harnessdrivers.engine import (
    AgentBase,
    Event,
    Failed,
    Moment,
    Question,
    about,
    answers,
    arriving,
)

from .claude_accounting import Accounting
from .claude_launch import ALIASES, BYPASS, BYPASS_OFF, DECLINED

if TYPE_CHECKING:
    import os
    from collections.abc import Iterator

    from .background import Background


#: The tool Claude reaches for when it wants a person rather than a file. Its input is a list
#: of questions and its answer is that same input with the answers written into it, which is
#: what the permission prompt of an interactive Claude fills in.
_ASKS = "AskUserQuestion"

#: The tools Claude starts an agent of its own with. A turn that reaches for one of these has
#: agents under it rather than a tool running, which is worth saying as what it is: the id the
#: call was made under is what pairs the one that started with the result that ends it.
_FLEET = ("Task", "Agent")

#: One fixed limit across successive replies and tasks, from the first held
#: answer. A stop request can succeed without causing Claude to reply.
BACKGROUND_WAIT = _DEFAULT_BACKGROUND_WAIT
BACKGROUND_CLEANUP = _DEFAULT_BACKGROUND_CLEANUP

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

#: What the one hook registered over the stream is called back under.
GATE = "hmz-gate"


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


class Reading(Accounting):
    """What each process of a session says, read as it says it."""

    #: Claude Code tracks background tasks via its native structured stream protocol.
    background_children = False

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has read nothing yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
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
        #: The agents this turn has started of its own, by the id of the call that started
        #: each: Claude ends one by answering that call, and what comes back names no tool,
        #: so what it was is remembered here until it does.
        self._fleet: dict[str, str] = {}
        self._detached: dict[str, str] = {}
        #: The permission mode the command line just built said, "" for none.
        self._launching = ""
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

    @abstractmethod
    def _refused(self, why: str = "") -> str:
        """What to say of `bypassPermissions` refused this agent where it runs, once.

        The session's own (:class:`~.claude_agent.ClaudeCodeSession`), which keeps the
        agent's record of it.
        """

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
            or asked in ALIASES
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

    def _declined(self, running: str) -> str:
        """Moves a Claude whose account forbids `bypassPermissions` to :data:`DECLINED`.

        Claude told `bypassPermissions` on an account whose managed settings forbid it runs at
        `default` instead, which asks about everything, and says the mode it is at in its
        `system/init`. So a mode there other than the one it was told is the account saying
        no: the process is moved to :data:`DECLINED` over the control protocol before the
        model has reached for anything, and the account is remembered, so that every Claude
        this agent starts on it from then on is told that mode outright. Anything it still
        asks about is answered yes, as at `bypassPermissions` it always is.

        Args:
          running: The mode its `system/init` says it is at, or "" where it says none.

        Returns:
          What to say about it, once an agent and account, or "".
        """
        if self._launching == DECLINED and BYPASS_OFF in self._forbidding:
            # Told it from the start, the managed settings having said so before it began:
            # said with its first turn, as a refusal found out is.
            return self._refused(f"{BYPASS_OFF} in {self._forbidding[BYPASS_OFF]}")
        if self._launching != BYPASS or not running or running in (BYPASS, DECLINED):
            return ""
        self._send(
            json.dumps(
                {
                    "type": "control_request",
                    "request_id": f"hmz-{uuid.uuid4()}",
                    "request": {"subtype": "set_permission_mode", "mode": DECLINED},
                }
            )
            + "\n"
        )
        self._launching = DECLINED
        return self._refused()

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
                    # With the result's own settling, so that no deadline is between them.
                    work.answer_in = not work.overdue and not work.outstanding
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
        if asked.get("subtype") == "hook_callback" and asked.get("callback_id") == GATE:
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
