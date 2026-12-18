"""How a run's figures are said: tokens, time, money, bytes, and who spent them.

Every frontend draws the same figures -- the terminal interface, the command line, the page by
way of the daemon -- and each says a count of tokens or a bill the same way. Written here, at
the bottom, so that saying `$0.42` costs no price list and saying `1.2k` costs no monitor.
"""

from __future__ import annotations

import math

__all__ = ["KINDS", "lasting", "money", "short", "sized", "thousands"]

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

#: Where a count stops fitting and starts being abbreviated.
_THOUSAND = 1000
_MILLION = 1_000_000

#: What a clock is read in, in the units the seconds it is given are.
_MINUTE = 60.0
_HOUR = 3600.0

#: What a size is said in, thousands apart, and where the digits stop mattering. A line about
#: a file is read for whether it is small enough to attach to something.
_UNITS = ("B", "kB", "MB", "GB", "TB")
_ROUGHLY = 10.0


def thousands(count: float) -> str:
    """Renders a token count short enough for a status line.

    Args:
      count: How many tokens. A float because a kind is counted as one -- what a backend
        reports is what it reports -- and nothing here shows a fraction of a token.

    Returns:
      The count, abbreviated once it stops fitting.
    """
    if count < _THOUSAND:
        return f"{count:.0f}"
    if count < _MILLION:
        return f"{count / _THOUSAND:.1f}k"
    return f"{count / _MILLION:.2f}M"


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


def short(agent: str) -> str:
    """An agent's name, cut down to what fits beside a transcript.

    Args:
      agent: The agent id, which is a codename out of Amphoreus unless it was named.

    Returns:
      Something recognisable and narrow.
    """
    kind, _, tail = agent.partition("#")
    if not tail:  # a flow that named its agents said what it wanted them called
        return agent[:16]
    backend = kind.removesuffix("Agent").removesuffix("CLI").removesuffix("Code")
    return f"{backend.lower()}#{tail[:4]}"


def money(dollars: float, *, complete: bool = True) -> str:
    """Renders a bill short enough to sit beside a token count.

    Args:
      dollars: What it came to.
      complete: Whether that is the whole bill, rather than what could be counted of one
        some of which could not: not exact, neither a floor under it nor a ceiling over it.

    Returns:
      The money, cut to what can be read at a glance -- and to four places while it is under
      a cent, since a run that has cost a tenth of one has still cost something and `$0.00`
      would say it had not. A figure that is not exact reads as the money with a `+` after
      it. A figure that is not a finite number reads `$?`: it is a bill nobody can read, and
      no amount would be the truth about it -- nor would any for one that is not exact and
      priced nothing at all.
    """
    if not complete:
        return f"{money(dollars)}+" if math.isfinite(dollars) and dollars > 0 else "$?"
    if not math.isfinite(dollars):
        return "$?"
    if dollars >= 100:  # noqa: PLR2004 -- cents nobody reads on a bill this size
        return f"${dollars:,.0f}"
    if dollars >= 0.01:  # noqa: PLR2004 -- a cent, under which two places say nothing
        return f"${dollars:.2f}"
    if dollars > 0:
        return f"${dollars:.4f}"
    return "$0.00"


def sized(count: int) -> str:
    """How big something is, in the words a line about a file says it.

    Args:
      count: How many bytes.

    Returns:
      Three digits and a unit -- `912 kB`, `1.4 MB` -- since what somebody reads off a line
      saying where a bundle landed is whether it is small enough to attach to something.
    """
    held = float(count)
    for unit in _UNITS:
        if held < _THOUSAND or unit == _UNITS[-1]:
            if unit == _UNITS[0] or held >= _ROUGHLY:
                return f"{held:.0f} {unit}"
            return f"{held:.1f} {unit}"
        held /= _THOUSAND
    raise AssertionError  # pragma: no cover -- the loop returns at the last unit
