"""Track turn-owned background work on a Codex app-server thread.

Codex app-server turns can leave background work running when ``turn/completed`` arrives:

- Yielded or still-running ``commandExecution`` items (e.g. ``exec_command`` yield).
- Spawned sub-agents (``collabAgentToolCall`` / ``spawn_agent``) and their
  ``subAgentActivity`` notifications.

Humanize never sends an unsolicited prompt to poll Codex. Instead, while turn-owned
background items remain outstanding, the turn holds its mailbox open under the shared
:class:`~hmz.harnessdrivers.engine.BackgroundWait` controller, listening for late
``item/completed``, ``subAgentActivity``, and any follow-up turn Codex itself starts,
and cleanly tears down on interruption, close, hard budget, or deadline expiry.
"""

from __future__ import annotations

from typing import Any, cast

#: Statuses indicating an item or sub-agent is still running in the background.
_ACTIVE_STATUSES = frozenset(
    {
        "active",
        "background",
        "inprogress",
        "in_progress",
        "pending",
        "pendinginit",
        "pending_init",
        "queued",
        "running",
        "starting",
        "working",
        "yielded",
    }
)

#: Statuses indicating an item or sub-agent has reached a terminal state.
_TERMINAL_STATUSES = frozenset(
    {
        "cancelled",
        "canceled",
        "completed",
        "declined",
        "done",
        "errored",
        "failed",
        "idle",
        "interrupted",
        "notfound",
        "not_found",
        "shutdown",
        "stopped",
        "timedout",
        "timed_out",
    }
)


def _norm_status(value: Any) -> str:
    """Normalizes a status value to lowercase for case-insensitive matching."""
    return str(value or "").strip().lower()


def _agent_status(state: Any) -> str:
    """Extracts a normalized status string from an ``agentsStates`` entry."""
    if isinstance(state, dict):
        return _norm_status(cast("dict[str, Any]", state).get("status"))
    return _norm_status(state)


class CodexBackground:
    """Tracks outstanding turn-owned background items on one Codex thread turn."""

    def __init__(self) -> None:
        self._commands: set[str] = set()
        self._agents: set[str] = set()
        self._followup_turns: set[str] = set()

    @property
    def outstanding(self) -> bool:
        """Whether any turn-owned background command, sub-agent, or follow-up turn remains."""
        return bool(self._commands or self._agents or self._followup_turns)

    @property
    def waiting(self) -> bool:
        """Whether the turn is idling on background work rather than reading a follow-up turn."""
        return bool((self._commands or self._agents) and not self._followup_turns)

    def active_turn(self) -> str | None:
        """Returns an active follow-up turn id to interrupt if one is running, else None."""
        return next(iter(self._followup_turns), None)

    def summary(self) -> str:
        """Describes remaining background work for timeout diagnostics."""
        parts: list[str] = []
        if self._commands:
            parts.append(f"commands {', '.join(sorted(self._commands))}")
        if self._agents:
            parts.append(f"sub-agents {', '.join(sorted(self._agents))}")
        if self._followup_turns:
            parts.append(f"follow-up turn {', '.join(sorted(self._followup_turns))}")
        return "; ".join(parts) if parts else "no final completion"

    def observe_item(self, method: str, item: dict[str, Any]) -> None:
        """Updates tracked background state from an ``item/started`` or ``item/completed``."""
        kind = str(item.get("type") or "")
        done = method == "item/completed"
        status = _norm_status(item.get("status"))
        if kind == "commandExecution":
            ident = str(item.get("id") or item.get("itemId") or "")
            if not ident:
                return
            yielded = bool(item.get("yielded") or item.get("background"))
            if not done:
                if status not in _TERMINAL_STATUSES:
                    self._commands.add(ident)
            elif yielded or status in _ACTIVE_STATUSES:
                self._commands.add(ident)
            else:
                self._commands.discard(ident)
            return

        if kind == "collabAgentToolCall":
            ident = str(item.get("id") or item.get("itemId") or "")
            states = item.get("agentsStates")
            if isinstance(states, dict):
                for agent_id, state in cast("dict[str, Any]", states).items():
                    key = str(agent_id)
                    if not key:
                        continue
                    st = _agent_status(state)
                    if st in _ACTIVE_STATUSES:
                        self._agents.add(key)
                    elif st in _TERMINAL_STATUSES:
                        self._agents.discard(key)
            if not ident:
                return
            if not done:
                if status not in _TERMINAL_STATUSES:
                    self._agents.add(ident)
            elif status in _ACTIVE_STATUSES or bool(item.get("background")):
                self._agents.add(ident)
            else:
                self._agents.discard(ident)
            return

        if kind == "subAgentActivity":
            key = str(
                item.get("agentPath")
                or item.get("agentId")
                or item.get("subAgentThreadId")
                or item.get("id")
                or ""
            )
            if not key:
                return
            if not done:
                if status not in _TERMINAL_STATUSES:
                    self._agents.add(key)
            elif status in _ACTIVE_STATUSES:
                self._agents.add(key)
            else:
                self._agents.discard(key)

    def turn_started(self, turn_id: str) -> None:
        """Notes a follow-up turn Codex initiated while this turn is holding."""
        if turn_id:
            self._followup_turns.add(turn_id)

    def turn_completed(self, turn_id: str) -> None:
        """Clears a completed follow-up turn."""
        if turn_id:
            self._followup_turns.discard(turn_id)
