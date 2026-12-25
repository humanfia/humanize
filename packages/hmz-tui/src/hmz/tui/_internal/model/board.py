"""Whose a line of a run's board is: the flow's, the person's, or either's.

A board line says who may change it, and every end reads that word: the run that refuses a
write, the terminal interface that draws a line as one side's own, the daemon that says it over
the wire. Written here, at the bottom, so that drawing a board costs no agent driver.
"""

from __future__ import annotations

__all__ = ["ANYONE", "FLOW", "USER", "WHOSE"]

#: Who may change one line. `both` is the ordinary one: a line either of them may write is
#: how a flow and a person hand something back and forth. The other two are for the lines
#: that are one side's own -- a flow's note of how far through it is, a person's list of what
#: they want next -- which the other side may read and may not rewrite.
ANYONE, USER, FLOW = "both", "user", "flow"

#: Every answer to that, in the order a menu offers them.
WHOSE = (ANYONE, USER, FLOW)
