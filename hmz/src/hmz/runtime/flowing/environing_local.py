"""This machine, as an environment driver does its work on it: what fills a `LocalEnv` role.

Everything it does is :class:`~.here.Here`'s -- commands as the event loop's own
subprocesses, each in a process group of its own; a terminal on a pty `ptyprocess` forks;
files read, written and listed by this process on a worker thread; holds by `flock`; and
what the machine has, read from the kernel and `nvidia-smi` -- which is also what an env
backend's machine does where its sandbox is on this machine. This is that transport under
the name an `-e local/...` gives it.
"""

from __future__ import annotations

from .here import Here

__all__ = ["LocalMachine"]


class LocalMachine(Here):
    """This machine."""
