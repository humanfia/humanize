"""Track the background work of one Claude Code prompt, including its follow-up replies.

The live list is session-wide. A tool call of this turn establishes ownership, a
notification says that one run ended, and an origin tells us which reply answered it.
A request alone says nothing about which messages Claude took out of its queue.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections import Counter
from typing import Any, cast

from hmz.harnessdrivers.engine import Usage

_TOOLS = frozenset({"Bash", "Monitor", "Agent", "Task"})
_KINDS = frozenset({"local_bash", "local_agent", "monitor"})


class Background:
    """One turn's outstanding runs, keyed by run_id (a resumed agent reuses its task_id)."""

    def __init__(self, detached: dict[str, str]) -> None:
        """Start with no claim on tasks already running in the conversation."""
        self.guard = threading.Lock()
        self.timer: threading.Timer | None = None
        self.cleanup: threading.Timer | None = None
        self.tokens: Counter[str] = Counter()
        self.streaming: Counter[str] = Counter()
        self.usage = Usage()
        self.overdue = False
        self.quiet = contextlib.ExitStack()
        self._calls: dict[str, str] = {}
        self._starts: dict[str, str] = {}
        self._new: set[str] = set()
        self._snapshot: dict[str, str] = {}
        self._live: dict[str, str] = {}
        self._monitors: set[str] = set()
        self._pending: dict[str, str] = {}
        self._included: set[str] = set()
        self._batched: set[str] = set()
        # Stop hooks follow the process, even for work later identified as
        # belonging to a different wakeup. Only the hold belongs to this turn.
        self._detached = detached
        self._stopping: set[str] = set()

    def stops(self) -> str:
        """Request each live run once, using the task id Claude Code takes."""
        lines: list[str] = []
        for run, task in self._live.items():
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

    def timeout(self) -> str:
        """Explain which part of deadline cleanup could not be confirmed."""
        tasks = ", ".join(self._live.values())
        why = f"unconfirmed stop for {tasks}" if tasks else "no final answer"
        return f"Claude Code background wait exceeded 2 h 10 min: {why}"

    @property
    def outstanding(self) -> bool:
        """Whether work is running or Claude still owes an answer to its end."""
        return bool(self._live or self._pending)

    @property
    def waiting(self) -> bool:
        """Whether the next reply depends on work that has yet to finish."""
        return bool(self._live and not self._pending)

    def called(self, tool: str, name: str) -> None:
        """Note a tool use on the main thread. Children answer for their own work."""
        if tool and (name in _TOOLS or name == "TaskStop"):
            self._calls[tool] = name

    def system(self, event: dict[str, Any]) -> str:
        """Read a task event. Return a background Agent's tool id when its run ends."""
        kind = event.get("subtype")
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
            return ""
        task = str(event.get("task_id") or "")
        run = str(event.get("run_id") or task)
        if not task:
            return ""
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
            if self._live.pop(run, None) is not None:
                if not event.get("owned_by_subagent"):
                    self._pending[run] = task
                else:
                    self._monitors.discard(run)
            return self._detached.pop(run, "")
        return ""

    @staticmethod
    def _covered(task: dict[str, Any]) -> bool:
        return task.get("task_type") in _KINDS and not any(
            task.get(key)
            for key in ("parent_task_id", "owned_by_subagent", "ambient", "persistent")
        )

    def _claim(self, run: str) -> None:
        tool = self._starts.get(run)
        if tool and run in self._snapshot:
            self._live[run] = self._snapshot[run]
            if self._calls[tool] in ("Agent", "Task"):
                self._detached[run] = tool
            elif self._calls[tool] == "Monitor":
                self._monitors.add(run)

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
        if message.get("parent_tool_use_id"):
            return
        if message.get("isReplay") and (run := self._origin(message)) in self._pending:
            self._included.add(run)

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
            self._live.pop(run, None)
            self._monitors.discard(run)
            self._pending.pop(run, None)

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
        # but the progress reply cannot settle the watch's eventual end.
        progress = (
            origin == {"kind": "task-notification", "producer": "session-task"}
            and self._monitors - new
        )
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
        self._included.clear()
        return True
