"""What a program of Humanize's own holds in memory, kept out of core files.

Each of Humanize's own entry points -- the `hmz` command and its interface, the daemon and the
runners started detached, the launch interpreter -- first sets its core size limit, soft and
hard, to one byte, which every program it starts inherits and none can raise. One byte rather
than zero: a `core_pattern` that pipes to a crash collector still starts the collector under a
limit of zero, and not under one byte.

Never done by code a program of somebody else's runs, an SDK's client among it: that program,
and how it is to be debugged, is its user's.
"""

from __future__ import annotations

import logging
import sys

__all__ = ["withheld"]


def withheld() -> None:
    """Keeps this process, and every program it starts, from leaving core files.

    Its core size limit, soft and hard, becomes one byte, or zero where the hard limit already
    is. At its best: where the system refuses, that is said in the log at the warning level,
    and nothing else changes.
    """
    if sys.platform == "win32":
        return
    import resource

    try:
        _, hard = resource.getrlimit(resource.RLIMIT_CORE)
        byte = 0 if hard == 0 else 1
        resource.setrlimit(resource.RLIMIT_CORE, (byte, byte))
    except (OSError, ValueError) as failed:
        logging.getLogger(__name__).warning(
            "this process could not be kept from leaving core files: %s", failed
        )
