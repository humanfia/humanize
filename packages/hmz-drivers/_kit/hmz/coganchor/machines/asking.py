"""What has a process started here end as this one does."""

from __future__ import annotations

import ctypes
import os
import signal
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = ["ends_with_us"]

#: `PR_SET_PDEATHSIG`, by which a process asks Linux for a signal as its parent dies.
_SET_PDEATHSIG = 1


def ends_with_us() -> Callable[[], None] | None:
    """What has a process started with it as its `preexec_fn` killed as its parent dies.

    However it dies. Its parent is the thread that starts it: one that ends takes the process
    with it, so that only a thread that outlives the process may start it so.

    Returns:
      It, all it needs found before the fork; or None where the system has no such thing.
    """
    if sys.platform != "linux":
        return None
    prctl, parent = ctypes.CDLL(None, use_errno=True).prctl, os.getpid()

    def before() -> None:
        prctl(_SET_PDEATHSIG, int(signal.SIGKILL))
        if os.getppid() != parent:  # It died before that was asked for.
            os._exit(1)

    return before
