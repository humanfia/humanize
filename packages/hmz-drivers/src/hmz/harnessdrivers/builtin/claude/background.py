"""Track the background work of one Claude Code prompt, including its follow-up replies.

The live list is session-wide. A tool call of this turn establishes ownership, a
notification says that one run ended, and an origin tells us which reply answered it.
A request alone says nothing about which messages Claude took out of its queue.
"""

from __future__ import annotations

import contextlib
import json
import re
import threading
from collections import Counter
from typing import Any, cast

from hmz.drivers._internal.model.figures import lasting
from hmz.harnessdrivers.engine import Usage

#: SendMessage resumes a finished background Agent under the same task id and a new run.
_TOOLS = frozenset({"Bash", "Monitor", "Agent", "Task", "SendMessage"})
_KINDS = frozenset({"local_bash", "local_agent", "monitor"})
#: The origin of a Monitor event, its expiry notice included: it carries no runId.
_EVENT = {"kind": "task-notification", "producer": "session-task"}
#: How a notification names its task, in the text Claude takes it in.
_NAMED = re.compile(r"<task-id>([^<]+)</task-id>")


class Background:
    """One turn's outstanding runs, keyed by run_id (a resumed agent reuses its task_id)."""

    def __init__(self, detached: dict[str, str]) -> None:
        """Start with no claim on tasks already running in the conversation."""
        self.guard = threading.Lock()
        self.timer: threading.Timer | None = None
        self.cleanup: threading.Timer | None = None
        self.tokens: Counter[str] = Counter()
        #: The latest message of each subagent, by the call it runs under, and its model:
        #: one a result settled now leaves out is one still being written.
        self.latest: dict[str, tuple[str, str]] = {}
        self.usage = Usage()
        #: And what each model spent, by kind, over the results held open so far.
        self.models: dict[str, Counter[str]] = {}
        self.overdue = False
        #: Whether the last result read left nothing outstanding, and came before the deadline
        #: did: the turn's answer.
        self.answer_in = False
        self.quiet = contextlib.ExitStack()
        self._calls: dict[str, str] = {}
        self._starts: dict[str, str] = {}
        self._new: set[str] = set()
        self._snapshot: dict[str, str] = {}
        self._live: dict[str, str] = {}
        self._monitors: set[str] = set()
        # An expired Monitor's notice is a Monitor event, answered without a runId.
        # Claude takes queued notices one turn at a time, oldest first: a notice
        # queued before a turn starts may be what that turn answers.
        self._expired: list[str] = []
        self._taken: list[str] = []
        self._agents: set[str] = set()
        self._waiting: set[str] = set()
        self._ending: set[str] = set()
        self._pending: dict[str, str] = {}
        self._included: set[str] = set()
        self._batched: set[str] = set()
        # Stop hooks follow the process, even for work later identified as
        # belonging to a different wakeup. Only the hold belongs to this turn.
        # Keyed by task id: the runs of an Agent paused on work of its own share it, and its
        # hook waits for the last.
        self._detached = detached
        self._stopping: set[str] = set()

    @property
    def _paused(self) -> set[str]:
        """Agents of this turn that Claude says will come back under a new run."""
        return self._waiting & self._agents

    def stops(self) -> str:
        """Request each live run once, using the task id Claude Code takes."""
        lines: list[str] = []
        for run, task in [*self._live.items(), *((t, t) for t in self._paused)]:
            if run in self._stopping:
                continue
            self._stopping.add(run)
            request = {
                "type": "control_request",
                "request_id": f"hmz-stop-{run}",
                "request": {"subtype": "stop_task", "task_id": task},
            }
            lines.append(json.dumps(request) + "\n")
        return "".join(lines)

    def timeout(self, limit: float) -> str:
        """Explain which part of deadline cleanup could not be confirmed."""
        tasks = ", ".join([*self._live.values(), *sorted(self._paused)])
        why = f"unconfirmed stop for {tasks}" if tasks else "no final answer"
        return f"Claude Code background wait exceeded {lasting(limit)}: {why}"

    @property
    def outstanding(self) -> bool:
        """Whether work is running or Claude still owes an answer to its end."""
        return bool(self._live or self._pending or self._paused)

    @property
    def unfinished(self) -> bool:
        """Whether the turn is to fail for what it has not got.

        A deadline that passed, or work and answers still owed; not once its answer is in
        (:attr:`settled`): a deadline that lapsed between the answer's being read and the
        attempt's ending cut the process, and nothing the turn still needed.
        """
        return (self.overdue or self.outstanding) and not self.settled

    @property
    def settled(self) -> bool:
        """Whether the turn's answer is in and nothing has been started since.

        A deadline then is of nothing. Derived, so that work started after the answer
        unsettles it as it starts: the answer is read as the last result left nothing
        outstanding (`answer_in`, set with it).
        """
        return self.answer_in and not self.outstanding

    @property
    def waiting(self) -> bool:
        """Whether the next reply depends on work that has yet to finish."""
        return bool((self._live or self._paused) and not self._pending)

    def called(self, tool: str, name: str) -> None:
        """Note a tool use on the main thread. Children answer for their own work."""
        if tool and (name in _TOOLS or name == "TaskStop"):
            self._calls[tool] = name

    def system(self, event: dict[str, Any]) -> list[str]:
        """Read a task event. Return the tool ids of background Agents that have ended."""
        kind = event.get("subtype")
        if kind == "init":
            self._taken += self._expired
            self._expired = []
            return []
        if kind == "background_tasks_changed":
            tasks: list[dict[str, Any]] = event.get("tasks") or []
            # A snapshot may precede task_started. Keep it until we know which
            # call launched each run. A disappearing entry cannot answer itself.
            self._snapshot = {
                str(t.get("run_id") or t["task_id"]): str(t["task_id"])
                for t in tasks
                if t.get("task_id") and self._covered(t)
            }
            for run in self._snapshot:
                self._claim(run)
            # An Agent that stopped with background work of its own still running
            # is listed as waiting and resumes under a new run: its result was interim.
            # One that leaves the list without coming back, stopped, has ended.
            waiting = {str(t) for t in event.get("waiting_task_ids") or ()}
            gone = self._waiting - waiting - set(self._snapshot.values())
            ended = (self._ending - waiting) | gone
            self._waiting, self._ending = waiting, set()
            return [self._detached.pop(t) for t in sorted(ended) if t in self._detached]
        task = str(event.get("task_id") or "")
        run = str(event.get("run_id") or task)
        if not task:
            return []
        if kind == "task_started" and self._covered(event):
            tool = str(event.get("tool_use_id") or "")
            if self._calls.get(tool) in _TOOLS:
                self._starts[run] = tool
                self._new.add(run)
                if event.get("is_backgrounded"):
                    self._snapshot[run] = task
                self._claim(run)
        elif kind == "task_updated" and cast(
            "dict[str, Any]", event.get("patch") or {}
        ).get("is_backgrounded"):
            self._snapshot[run] = task
            self._claim(run)
        elif kind == "task_notification":
            self._starts.pop(run, None)
            # A run that ended has written its last message.
            self.latest.pop(str(event.get("tool_use_id") or ""), None)
            if self._live.pop(run, None) is not None:
                if not event.get("owned_by_subagent"):
                    self._pending[run] = task
                    if run in self._monitors and event.get("status") == "stopped":
                        self._expired.append(run)
                else:
                    self._monitors.discard(run)
            if task in self._detached:
                # Final unless the snapshot that follows lists it as waiting.
                self._ending.add(task)
        return []

    @staticmethod
    def _covered(task: dict[str, Any]) -> bool:
        return task.get("task_type") in _KINDS and not any(
            task.get(key)
            for key in ("parent_task_id", "owned_by_subagent", "ambient", "persistent")
        )

    def _claim(self, run: str) -> None:
        tool = self._starts.get(run)
        if tool and run in self._snapshot:
            task = self._live[run] = self._snapshot[run]
            name = self._calls.get(tool)
            if name in ("Agent", "Task"):
                self._detached[task] = tool
            elif name == "Monitor":
                self._monitors.add(run)
            if name in ("Agent", "Task", "SendMessage"):
                self._agents.add(task)

    @staticmethod
    def _origin(message: dict[str, Any]) -> str:
        origin: dict[str, Any] = message.get("origin") or {}
        if (
            origin.get("kind") != "task-notification"
            or origin.get("producer") not in (None, "session-task")
            or origin.get("subkind")
        ):
            return ""
        return str(origin.get("runId") or "")

    def delivered(self, message: dict[str, Any]) -> None:
        """A notification folded into a tool round is replayed before the next request."""
        if message.get("parent_tool_use_id") or not message.get("isReplay"):
            return
        if (run := self._origin(message)) in self._pending:
            self._included.add(run)
        elif message.get("origin") == _EVENT:
            named = set(_NAMED.findall(json.dumps(message.get("message"))))
            self._included.update(
                r for r in self._expired + self._taken if self._pending.get(r) in named
            )

    def launched(self, tool: str, message: dict[str, Any]) -> bool:
        """Read a tool result and tell a background launch from a finished Agent."""
        result: object = message.get("tool_use_result")
        if isinstance(result, dict):
            info = cast("dict[str, Any]", result)
            name = self._calls.get(tool)
            if name in ("Agent", "Task") and info.get("status") == "async_launched":
                return True
            if name == "Monitor" and info.get("persistent"):
                # A persistent watch has no deadline and can outlive this turn.
                self._discard(
                    {run for run, call in self._starts.items() if call == tool}
                )
            # Claude's own TaskStop tells it the outcome in a tool result.
            # A stop_task from the host has no such delivery.
            if name == "TaskStop" and (task := info.get("task_id")):
                self._included.update(
                    r for r, name in self._pending.items() if name == task
                )
        return tool in self._detached.values()

    def _discard(self, runs: set[str]) -> None:
        for run in runs:
            self._starts.pop(run, None)
            self._agents.discard(self._live.pop(run, ""))
            self._monitors.discard(run)
            self._pending.pop(run, None)
        self._expired = [r for r in self._expired if r not in runs]
        self._taken = [r for r in self._taken if r not in runs]

    def answered(self, result: dict[str, Any]) -> bool:
        """Settle the deliveries this reply answers. Return False for a foreign wakeup.

        Claude identifies a wakeup only on its result. Discard any work it
        started. For a batch, each extra end gets an empty result before
        Claude actually answers, so keep those pending until that answer.
        """
        run = self._origin(result)
        new, self._new = self._new, set()
        origin = result.get("origin")
        # Monitor progress wakes Claude with no runId. Work it starts counts,
        # but the progress reply cannot settle the watch's eventual end. An
        # expiry is answered the same way: by the oldest one taken up.
        progress = origin == _EVENT and self._monitors - new
        if origin == _EVENT and self._taken:
            self._included.add(self._taken.pop(0))
        # The last run in a batch names the whole answer. That run may have
        # belonged to an earlier turn even when one of the empty results is ours.
        batch = run and self._batched
        if (
            origin
            and run not in self._pending
            and not self._included
            and not progress
            and not batch
        ):
            self._discard(new)
            return False
        if result.get("num_turns") == 0 and not result.get("result"):
            if run in self._pending:
                self._batched.add(run)
            return True
        if run in self._pending:
            self._included.add(run)
        if batch:
            self._included.update(self._batched)
            self._batched.clear()
        for key in self._included:
            self._pending.pop(key, None)
            self._monitors.discard(key)
        self._expired = [r for r in self._expired if r not in self._included]
        self._taken = [r for r in self._taken if r not in self._included]
        self._included.clear()
        return True
