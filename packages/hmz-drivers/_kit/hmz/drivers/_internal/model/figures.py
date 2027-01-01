"""The kinds of token a turn spends, and how long one has gone on, as it is said."""

from __future__ import annotations

__all__ = ["KINDS", "lasting"]

#: Every kind of token Humanize counts, in the order a reader is shown them: what went in,
#: what came out, the two cache kinds, and the reasoning some backends count beside the output
#: rather than inside it. One vocabulary rather than each CLI's own, so that a run driving two
#: backends reads one word for one thing and the prices -- which are per kind -- can be put
#: against any of them. A backend counts some of these and not others; what it counts is what
#: it says, and a kind missing from a `Usage` is one it does not report rather than one it
#: reports as nothing.
#:
#: The order is what everything that draws them draws them in. A run whose columns reordered
#: themselves as a cache write first appeared would be a figure nobody could read at a glance.
KINDS = ("input", "output", "cache_read", "cache_write", "reasoning")

#: What a clock is read in, in the units the seconds it is given are.
_MINUTE = 60.0
_HOUR = 3600.0


def lasting(seconds: float) -> str:
    """How long something has been going, as a box on the diagram says it.

    Args:
      seconds: How long, in seconds.

    Returns:
      Seconds under a minute, minutes and seconds under an hour, and hours and minutes above
      it -- the second figure always two digits, so that a box does not shuffle its contents
      sideways every time a clock in it ticks past ten.
    """
    if seconds < _MINUTE:
        # Cut rather than rounded: a clock that read 60s for the half-second before it read
        # 1m00s would be a box counting past the unit it is in.
        return f"{int(seconds)}s"
    if seconds < _HOUR:
        return f"{int(seconds // _MINUTE)}m{int(seconds % _MINUTE):02d}s"
    return f"{int(seconds // _HOUR)}h{int(seconds % _HOUR // _MINUTE):02d}m"
