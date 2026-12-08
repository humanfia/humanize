"""What a report of Humanize's own failures carries, and what it never does, in plain words.

The promise a person answers the reporting question on: the interface asks it and `/settings`
repeats it, and the reporter keeps to it. Written here, at the bottom, so that a client says
the promise without loading the reporter that keeps it.
"""

from __future__ import annotations

__all__ = ["KEPT", "SENT"]

#: What is sent, in the words the question is asked in and the words `/settings` repeats. This
#: is the promise: whatever is not on this list does not leave the machine, and the scrubbing
#: of :mod:`hmz.runtime.telemetry` is what keeps the list true rather than the list being what
#: the scrubbing came to.
SENT = (
    "the error and where in Humanize it occurred",
    "which flow was running, and what each agent was configured to run",
    "which coding agents are installed, and account names",
    "which skills and flowverses are active, by name",
    "that a run went five minutes without any sign of progress",
    "the version of Humanize, of Python, and the operating system and architecture",
)

#: And what is not, in the same words. Written down rather than left to be inferred from the
#: first list: what somebody wants to know before answering is what Humanize will not take.
KEPT = (
    "nothing you typed: no task, prompt, or command",
    "no agent output, and nothing from any transcript or session log",
    "no files, directory names, or paths outside Humanize itself",
    "no keys, tokens, or account credentials -- not even environment variable names",
)
