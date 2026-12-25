"""The runs the interface follows, as the daemon tells them: their records, and their figures.

What is drawn of a run -- who is working and who handed to whom, how long each has been at it,
what each model has cost -- is worked out by the daemon holding the run, as figures it tells
this interface at most once a second (`epic.attach` with `figures`), and read here off those
alone: it is the daemon that reads what the agents spend off their logs, on the machine they
run on, which this one need not be. What is kept here of the records themselves is what they
say first-hand and the figures do not: which sessions the run opened, and what it has done
lately, for a side question about it.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.tui._internal.model.btw import (
    FlowSnapshot,
    Observation,
    compact,
    observed,
    snapshot,
)
from hmz.tui._internal.model.watching import Figures

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["Followed", "Opened"]

#: How many of what a run did a side question is shown, the newest kept.
_OBSERVED = 80


class Opened(NamedTuple):
    """One session a run opened, as it said it opened it.

    Attributes:
      agent: The agent it is a conversation of, by its name.
      model: The model it runs.
      role: The role of the flow it fills, or "".
    """

    agent: str
    model: str
    role: str


class Followed:
    """The run in front of the interface, as its records and its figures tell it.

    Fed on the screen's thread, as each message is taken; a side question reads it from that
    thread too, frozen (:meth:`snapshot`) before it is carried off.

    Attributes:
      run: The run in front of the interface, as its host numbers runs, or 0 before any.
      figures: That run's figures, as the daemon last told them.
      seen: That run's sessions, by the key a frontend names one by, `<agent>/<n>`, in the
        order they opened.
    """

    def __init__(self) -> None:
        self.run = 0
        self.figures = Figures()
        self.seen: dict[str, Opened] = {}
        # What the run in front has done, as a side question is told it.
        self._observed: deque[Observation] = deque(maxlen=_OBSERVED)
        self._observing = threading.Lock()

    def started(self, record: Mapping[str, Any]) -> None:
        """Takes a run that has just started as the one in front of the interface.

        Args:
          record: The run, as it started -- or as a `run` snapshot says it, for a run whose
            start was not kept for this interface to read back.
        """
        self.run = int(record["run"])
        # The conversations of the run before this one went with it: this run's first
        # conversation is its agent's first again.
        self.seen = {}
        # When it began, as long ago as its host said: its own clock is the host's, which
        # need not be this machine's, and the wall clock is what the two share.
        now = time.monotonic()
        at = record.get("at")
        began = now - max(0.0, time.time() - float(at)) if at else now
        self.figures = Figures(self.run, now=now, began=began)
        with self._observing:
            self._observed.clear()

    def opened(self, record: Mapping[str, Any]) -> bool:
        """Takes one session a run has just opened as one of the run's own.

        Args:
          record: The session, as it opened.

        Returns:
          Whether it is a conversation: a person holds none.
        """
        if record["person"]:
            return False
        if record["run"] == self.run:
            self.seen[str(record["key"])] = Opened(
                str(record["agent"]),
                str(record.get("model") or ""),
                str(record.get("role") or ""),
            )
        return True

    def heard(self, record: Mapping[str, Any]) -> str | None:
        """Takes one thing a turn said, for a side question.

        Args:
          record: What was said, by whose turn and in which of its conversations.

        Returns:
          The conversation it was said in, `<agent>/<n>`, where the run it is of is the one in
          front of the interface -- or None, for something said outside any conversation or
          by a run unwinding behind the next, which numbers its conversations from one as
          that one does and so is the agent's alone.
        """
        if record["run"] != self.run:
            return None
        if (observation := observed(record)) is not None:
            with self._observing:
                self._observed.append(observation)
        return str(record.get("session") or "") or None

    def printed(self, text: str) -> None:
        """Takes something the flow printed as what the run did, for a side question.

        Flow-owned progress -- a round counter, say -- is where a run has got to whether or
        not the interface shows it.

        Args:
          text: What was printed.
        """
        if text.strip():
            with self._observing:
                self._observed.append(
                    Observation(
                        agent="", kind="flow", text=compact(text), at=time.monotonic()
                    )
                )

    def took(self, payload: Mapping[str, Any]) -> None:
        """Takes the figures the daemon told, where they are of the run in front.

        Args:
          payload: The `figures` message.
        """
        if int(payload.get("run") or 0) == self.run:
            self.figures.took(payload)

    def ended(self, record: Mapping[str, Any]) -> None:
        """Stops the clocks of the run in front as it ends, ahead of its last figures.

        Args:
          record: The run, as it ended.
        """
        if record["run"] == self.run:
            self.figures.stops()

    def snapshot(
        self,
        *,
        flow: str,
        task: str,
        workspace: str,
        going: bool,
        waiting: int,
        waiting_for_input: bool,
    ) -> FlowSnapshot:
        """The run in front of the interface, frozen, as a side question is told it.

        Args:
          flow: What is running, flow inside flow, as the interface names it.
          task: What the run was started on.
          workspace: Where it runs.
          going: Whether it is going still.
          waiting: How many messages are waiting for a turn to take them.
          waiting_for_input: Whether the run is waiting on a person.

        Returns:
          The snapshot.
        """
        # One per agent, however many sessions it opened, with the role it fills.
        agents = {
            one.agent: (one.model, one.role)
            for one in list(self.seen.values())
            if one.agent
        }
        with self._observing:
            observations = tuple(self._observed)
        return snapshot(
            self.figures,
            agents,
            observations,
            flow=flow,
            task=task,
            workspace=workspace,
            going=going,
            waiting=waiting,
            waiting_for_input=waiting_for_input,
        )
