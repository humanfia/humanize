"""What a run, a flow call or one turn may spend, what it has spent, and what stops it.

A budget is set three ways -- by a flow on itself or a turn, by whoever calls a flow, and by
`-p budget.<limit>=` on a command line or the sheet the terminal interface draws -- and is read
by the runtime that holds a run to it. Written here, at the bottom, so that a frontend reading a
budget off a line, or catching the one a run ran out of, names neither the flow API nor the
runtime. The flow API hands a flow these same classes under its own names.
"""

from __future__ import annotations

import enum

__all__ = [
    "Billing",
    "Counting",
    "Strictness",
]


class Counting(enum.IntEnum):
    """How well what was spent is known: each figure is as good as the worst of what made it.

    Ordered, worst first, so that what several spends come to is the least of them, and a
    figure only ever degrades.

    Attributes:
      UNKNOWN: Not known: some of it could not be priced, or was not reported at the model
        that served it, or may be spent where nothing counts it.
      ACCOUNTED: Counted from a backend's own per-response records under controls Humanize
        verified, each response priced at the model its record names; what the records cannot
        see is a stated residual, never a bound.
      EXACT: Every token reported at the model that served it, at a price the run's list
        gives it.
    """

    UNKNOWN = 0
    ACCOUNTED = 1
    EXACT = 2


class Billing(enum.Enum):
    """How what an attempt spends is paid for, which says what its figure in dollars is.

    Attributes:
      METERED: Per use, at the backend's rates: the figure is a list-price estimate of what is
        billed.
      SUBSCRIBED: Under a subscription sign-in whose plan includes its use -- a ChatGPT plan,
        or a claude.ai plan that includes Claude Code's use -- that Humanize verified: the
        figure is API-equivalent, the same use priced at list rates, a convention for budgeting
        rather than what the subscription charges.
    """

    METERED = enum.auto()
    SUBSCRIBED = enum.auto()


class Strictness(enum.Enum):
    """How a machine holds a finite cost limit: its `strict_cost_caps` setting, as read.

    Attributes:
      OFF: A cost limit that cannot hold what is spent against it is said once, and the run
        goes on.
      EXACT: Such a limit refuses the run, and holds only what is known exactly
        (:attr:`Counting.EXACT`).
      ACCOUNTED: The same, and it also holds what is accounted (:attr:`Counting.ACCOUNTED`).
    """

    OFF = "off"
    EXACT = "exact"
    ACCOUNTED = "accounted"

    def holds(self, counting: Counting) -> bool:
        """Whether a strict cost limit can hold spending known this well; anything, when off."""
        if self is Strictness.EXACT:
            return counting is Counting.EXACT
        if self is Strictness.ACCOUNTED:
            return counting >= Counting.ACCOUNTED
        return True


# ------------------------------------------------------------------------ the command line
