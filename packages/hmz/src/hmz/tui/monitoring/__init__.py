"""The monitor: the run drawn across the whole screen, and the screen every log is left for.

Two screens make up the interface. The log is the transcript -- every agent's, one agent's --
and the monitor is the run itself: a node per agent that has worked, opened out to its
sessions and the environments they work in, marked as each one works, the handovers between
them as the arrows joining them, and the board under them. Drawn as a graph, or as a list
that says nothing of who handed to whom and puts whatever is working at the top. It is the
parent of the two, which is why the log is reached from it by picking what to read and why
`←` on an empty prompt comes back to it.

It is drawn with the same prompt under it as the log, because it is the same interface with the
transcript swapped for the graph: every command works here, and what the log says in its status
line and above its prompt is said here by the graph and the line under it.

A module here holds one part of it: the run as it is drawn, as boxes and arrows or as a list
(:mod:`.model`); what opens over it -- a line of the board, an environment, the epic itself, and
the question whether to stop it (:mod:`.sheets`); and the screen (:mod:`.screen`).
"""

# The sheets' own module, split along the one screen of it that is not a sheet: the monitor
# draws with the marks they draw with and opens their entry sheet, so it reads what they keep
# to themselves. Named `monitoring` for the screen, as `monitor` is named for what it reads.
