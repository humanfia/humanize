"""The SDK: how a tool that is not Humanize reaches Humanize.

    from hmz.sdk import Hmz

    hmz = Hmz()
    hmz.run(
        "goal", "win", agents={"worker": "claude/claude-haiku-4-5:low"}, budget={"cost": 1}
    ).run()

:class:`Hmz` is a workspace and everything that can be done in it: what was set up to run
there, the accounts, the runtimes, the epics already written. Its epics are run by a daemon
and never in the process that asked: :meth:`Hmz.run` has this machine's daemon check the epic
and hold it on a slot of its own, and :class:`Run` follows it there as one more frontend, so
the epic outlives the program that asked for it. Every role is given as a spec.

An `Outworlder` role is answered by an :class:`hmz.model.asks.OutworlderDriver` given to
:meth:`Hmz.run`, asked each question as one :class:`Ask`: its prompt, the JSON Schema its answer
is a value of, and the context shown with it -- the same question a person is shown.

:class:`Client` is one session with one daemon, for any call of the daemon's own protocol;
:class:`Remotes` holds one to each daemon of another machine; a :class:`Route` is one way to
reach a daemon; and :class:`Programs` has the daemon's programs, those of this SDK's release, on
a machine. What Humanize's own clients take beside these is in :mod:`hmz.sdk.frontend`, which
may change in any release.

Everything here is fetched when it is named, for the reason a workspace's own layers are: a
tool that only lists the places flows come from must not pay for the runs, the accounts and
the traces to do it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.sdk._internal.model import Refused
    from hmz.sdk._internal.model.asks import Ask
    from hmz.sdk._internal.reach.routes import Route
    from hmz.sdk.accounts import Accounts
    from hmz.sdk.client import Client, Remotes
    from hmz.sdk.envdrivers import EnvDrivers
    from hmz.sdk.epics import Epics
    from hmz.sdk.flows import Flows, Flowverses
    from hmz.sdk.harnessdrivers import HarnessDrivers
    from hmz.sdk.machines import Machines
    from hmz.sdk.nous import NousBook
    from hmz.sdk.programs import (
        Channel,
        Programs,
        ProvisionError,
        Unfetched,
        Unreachable,
        Unsupported,
        Untrusted,
    )
    from hmz.sdk.running import Hmz, Run
    from hmz.sdk.runtimes import Runtimes

__all__ = [
    "Accounts",
    "Ask",
    "Channel",
    "Client",
    "EnvDrivers",
    "Epics",
    "Flows",
    "Flowverses",
    "HarnessDrivers",
    "Hmz",
    "Machines",
    "NousBook",
    "Programs",
    "ProvisionError",
    "Refused",
    "Remotes",
    "Route",
    "Run",
    "Runtimes",
    "Unfetched",
    "Unreachable",
    "Unsupported",
    "Untrusted",
]

#: Where each of them is written: the runtime's settings of this machine, and the epics run
#: through a daemon. One entry apiece, so that `from hmz.sdk import Hmz` costs the modules
#: `Hmz` needs rather than every layer Humanize has.
_WRITTEN = {
    "Accounts": "hmz.sdk.accounts",
    "Ask": "hmz.sdk._internal.model.asks",
    "Channel": "hmz.sdk.programs",
    "Client": "hmz.sdk.client",
    "EnvDrivers": "hmz.sdk.envdrivers",
    "Epics": "hmz.sdk.epics",
    "Flows": "hmz.sdk.flows",
    "Flowverses": "hmz.sdk.flows",
    "HarnessDrivers": "hmz.sdk.harnessdrivers",
    "Hmz": "hmz.sdk.running",
    "Machines": "hmz.sdk.machines",
    "NousBook": "hmz.sdk.nous",
    "Programs": "hmz.sdk.programs",
    "ProvisionError": "hmz.sdk.programs",
    "Refused": "hmz.sdk._internal.model",
    "Remotes": "hmz.sdk.client",
    "Route": "hmz.sdk._internal.reach.routes",
    "Run": "hmz.sdk.running",
    "Runtimes": "hmz.sdk.runtimes",
    "Unfetched": "hmz.sdk.programs",
    "Unreachable": "hmz.sdk.programs",
    "Unsupported": "hmz.sdk.programs",
    "Untrusted": "hmz.sdk.programs",
}


def __getattr__(name: str) -> object:
    """Hands through what this package offers, out of the layer it is written in.

    Args:
      name: What was asked for.

    Returns:
      The same object that layer holds, so that there is one of each however it was reached --
      a tool that named this and Humanize itself are holding one class, not two that agree.

    Raises:
      AttributeError: If nothing here is called that, as for any other module.
    """
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(where_), name)
