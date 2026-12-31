"""What one turn says to the owner and asks of it, while it is in flight and after."""

from __future__ import annotations

import contextlib
import functools
import threading
from collections import Counter
from typing import TYPE_CHECKING, Any, Final, Literal

from hmz.coganchor.types import Billing, Counting
from hmz.drivers._internal.peer import Cancelled, LostError
from hmz.drivers._internal.wire import Fault

from .waiting import Late, waited

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.coganchor.agents import Event
    from hmz.coganchor.agents import Usage as Tokens
    from hmz.drivers._internal.peer import Peer

__all__ = ["KINDS", "Channel"]

#: What of a turn the owner is told. How it begins and ends is the owner's to say.
KINDS: Final = frozenset(
    {
        "text",
        "reasoning",
        "tool",
        "took",
        "asks",
        "subagent",
        "subagent-ends",
        "notice",
    }
)


class Channel:
    """The wire of one turn: its events until it is over, its charge for as long as any comes."""

    def __init__(self, peer: Peer, session_id: str, turn_id: str) -> None:
        self.turn_id = turn_id
        self._peer = peer
        self._of = {"session_id": session_id, "turn_id": turn_id}
        self._asked = Cancelled()
        self._telling = threading.Lock()
        self._over = False
        self._said: list[str] = []
        self._runs: set[int] = set()
        self._did = False
        self._billing = threading.Lock()
        #: What each of the engine's attempts in the turn comes to, which is one but for a
        #: harness whose goal takes several.
        self._charges: list[Mapping[str, Tokens]] = []
        #: Known no better again once worse, nor metered again once subscribed.
        self._counting = Counting.EXACT
        self._subscribed = False
        self._spent: dict[str, Any] | None = None

    # ------------------------------------------------------------------------ events

    def tells(self, event: Event) -> None:
        """Tells the owner one thing the agent said, in the order said and until it is over."""
        if event.kind not in KINDS:
            return
        said = {"kind": event.kind, "text": event.text}
        if event.whose:
            said["whose"] = event.whose
        with self._telling:
            if self._over:
                return
            if event.kind == "text":
                self._said.append(event.text)
            # A notice is the engine's own, of a turn that need not have begun.
            self._did |= event.kind != "notice"
            with contextlib.suppress(LostError):
                self._peer.notify("turn.event", **self._of, **said)

    def runs(self, pid: int) -> None:
        """Tells the owner which process its CLI runs in, once each, until it is over."""
        with self._telling:
            if self._over or pid in self._runs:
                return
            self._runs.add(pid)
            with contextlib.suppress(LostError):
                self._peer.notify("turn.process", **self._of, pid=pid)

    def ends(self) -> str:
        """Says nothing more of the turn, which is about to be answered.

        Returns:
          What the agent had said in it.
        """
        with self._telling:
            self._over = True
            return "\n".join(self._said).strip()

    @property
    def idle(self) -> bool:
        """Whether nothing was said, reached for or charged in the turn, as far as is known."""
        with self._telling, self._billing:
            charges = (
                one.values() for charge in self._charges for one in charge.values()
            )
            return not self._did and not any(any(one) for one in charges)

    # ------------------------------------------------------------------------- usage

    def attempts(
        self, counting: Counting
    ) -> Callable[[Mapping[str, Tokens], Counting, Billing], None]:
        """Where an attempt opening now is charged, from whichever thread reads a report.

        Args:
          counting: How well the agent taking it can say what it spends, at its best.
        """
        with self._billing:
            at = len(self._charges)
            self._charges.append({})
            if counting is Counting.UNKNOWN:
                self._spends(counting)
        return functools.partial(self._charged, at, counting)

    def _charged(
        self,
        at: int,
        best: Counting,
        charged: Mapping[str, Tokens],
        counting: Counting,
        billing: Billing,
    ) -> None:
        with self._billing:
            self._charges[at] = charged
            self._subscribed |= billing is Billing.SUBSCRIBED
            self._spends(min(best, counting))

    def unknown(self) -> None:
        """Says that what the turn spends is not known: its CLI may go on uncounted."""
        with self._billing:
            self._spends(Counting.UNKNOWN)

    def settled(self) -> None:
        """Says what the turn comes to where it was not said yet, were it nothing.

        A turn given up that nothing is said of is one its CLI was never sent.
        """
        with self._billing:
            self._spends(Counting.EXACT)

    def _spends(self, counting: Counting) -> None:
        """Tells the owner what the turn comes to, where that has changed."""
        self._counting = min(self._counting, counting)
        said = {
            "models": _summed(self._charges),
            "counting": self._counting.name.lower(),
            "billing": "subscribed" if self._subscribed else "metered",
        }
        if said == self._spent:
            return
        self._spent = said
        with contextlib.suppress(LostError):
            self._peer.notify("turn.usage", **self._of, **said)

    # -------------------------------------------------------------------- questions

    def asks(
        self, method: str, *, timeout: float | None = None, **params: Any
    ) -> dict[str, Any] | Literal["cut", "late"]:
        """Asks the owner, on a CLI's thread, which waits for the answer.

        Returns:
          What it answered; or `cut` where the turn was given up first, and `late` past
          `timeout`, the call cancelled either way.

        Raises:
          Fault: The owner refused.
        """
        with self._telling:
            self._did = True
        own = Cancelled()

        def asked() -> dict[str, Any]:
            if own:
                raise Fault.cancelled()
            return self._peer.call(method, own, **self._of, **params)

        taken_back = self._asked.then(own.set)
        try:
            return waited(asked, own, timeout=timeout)
        except Late:
            own.set()
            return "late"
        except LostError:
            return "cut"
        except Fault as why:
            if own or why.kind == "Cancelled":
                return "cut"
            raise
        finally:
            taken_back()

    def gives_up(self) -> None:
        """Cancels every question still unanswered, and every one asked from now on."""
        self._asked.set()


def _summed(charges: list[Mapping[str, Tokens]]) -> dict[str, dict[str, Any]]:
    """What several attempts come to, by model, as the contract says a charge."""
    said: dict[str, dict[str, Any]] = {}
    for charge in charges:
        for model, tokens in charge.items():
            one = said.setdefault(model, {"kinds": Counter[str](), "hour": 0.0})
            for kind, count in tokens.items():
                one["kinds"][kind] += max(count, 0.0)
            one["hour"] += max(tokens.hour, 0.0)
            tiered = one.setdefault("tiered", Counter[str]())
            for name, count in tokens.tiered.items():
                tiered[name] += max(count, 0.0)
    return {
        model: {key: value for key, value in one.items() if value or key == "kinds"}
        for model, one in said.items()
    }
