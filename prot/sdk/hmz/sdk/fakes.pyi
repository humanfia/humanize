# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""In-memory drivers for testing a flow, run on a private daemon.

A private daemon is started by `run_fake`, and by `Hmz.run` given any driver object,
for the calling program alone: it runs its hosts in the calling process, holds the
driver objects as the roles they fill, and starts no hmz process of its own. It uses a
temporary home and machine directory (holding a copy of the settings file and a link to
the user's flows), which private daemons running at once in one process may share. It
never reads, writes, starts or reaches this machine's daemon, its socket or its epics,
listens on no socket, and leaves the process's `XDG_*` variables unchanged. It is torn
down, its temporary directories removed with the epics written there, when `run_fake`
returns or raises, or when the `Run` is closed or its ended result has been read.

`__all__` lists exactly the names offered. They ship with the daemon of hmz: where that
is not installed, this module still imports, and looking up any of its names, `run_fake`
included, raises `RuntimeError` saying to install it. Looking up a name outside `__all__`
reaches for nothing of the daemon of hmz: one the module does not have raises
`AttributeError`.
"""

from typing import Any

__all__ = [
    "Answer",
    "Command",
    "FakeAgentDriver",
    "FakeEnvDriver",
    "FakeOutworlder",
    "FakeSession",
    "Handler",
    "Reply",
    "run_fake",
]

class FakeAgentDriver: ...
class FakeSession: ...
class FakeEnvDriver: ...
class FakeOutworlder: ...

Answer: Any
Command: Any
Handler: Any
Reply: Any

async def run_fake(*args: Any, **kwargs: Any) -> Any:
    """Run a flow on a private daemon; return what it returned, or raise what it raised.

    The flow is a ref, loaded from where this is called, a `Flow`, or a module: the
    `Flow` of the module itself that a bare ref of it picks (the one named after the
    module, or its one visible flow), taken as it is and not imported again. Every role
    nobody gave is filled with a fake; the flow's own objects come back as they are, as
    `Hmz.run`'s `Run.result` and `Run.raised` do with fakes.
    """
