"""The harness interface: what a package driving one coding agent CLI implements.

A harness driver is a directory whose `hmz.toml` says `type = "harness-driver"` and names, under
`[driver] object`, an object implementing :class:`HarnessDriver`: the CLI's
:class:`~hmz.harnessdrivers.profile.Profile`, the agent class driving it and the config that class
is built from. That is the whole of what a harness must be; everything else Humanize can do
with a CLI -- ask which models it runs, read its session logs into a trace, list its sessions
for a chat to carry one on, read what a run spent off its log, keep its state on this machine
when its work is elsewhere, set a flow's session up its own way, say what installs it, make
its accounts -- is one optional capability each, a protocol below that the object is checked
against with `isinstance`. A capability it has is asked first; one it has not is a harness
that simply does not do that.

What the driver is written with -- the bases of an agent and its sessions, events, hooks, the
helpers launching a program -- is :mod:`hmz.harnessdrivers.engine`. A package imports this module
and that one, and nothing else of Humanize's.

Every record a capability answers is frozen, and a driver answers the same one every time it
is asked: see each one.

What this package offers is fetched the first time it is named, and importing it imports none
of its modules: a thread importing one of them by its own name while another imports this package
would wait for the package holding that module's import lock, which the package's own import of
the module would wait for in turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.harnessdrivers._engine.harnessed import (
        Accounting,
        Adoption,
        CanAccount,
        CanAdopt,
        CanHarnessFlows,
        CanInstall,
        CanListModels,
        CanListSkills,
        CanMirror,
        CanReadTraces,
        CanTally,
        Described,
        Flowing,
        HarnessDriver,
        Installing,
        Listing,
        Mirroring,
        Tallying,
    )
    from hmz.harnessdrivers.profile import (
        ALIKE,
        UNSAID,
        Bundled,
        Hooked,
        Launcher,
        Profile,
        Sign,
        alike,
    )

__all__ = [
    "ALIKE",
    "UNSAID",
    "Accounting",
    "Adoption",
    "Bundled",
    "CanAccount",
    "CanAdopt",
    "CanHarnessFlows",
    "CanInstall",
    "CanListModels",
    "CanListSkills",
    "CanMirror",
    "CanReadTraces",
    "CanTally",
    "Described",
    "Flowing",
    "HarnessDriver",
    "Hooked",
    "Installing",
    "Launcher",
    "Listing",
    "Mirroring",
    "Profile",
    "Sign",
    "Tallying",
    "alike",
]

#: Which module each of them is written in, imported the first time it is named.
_WRITTEN = {
    "ALIKE": "hmz.harnessdrivers.profile",
    "Accounting": "hmz.harnessdrivers._engine.harnessed",
    "Adoption": "hmz.harnessdrivers._engine.harnessed",
    "Bundled": "hmz.harnessdrivers.profile",
    "CanAccount": "hmz.harnessdrivers._engine.harnessed",
    "CanAdopt": "hmz.harnessdrivers._engine.harnessed",
    "CanHarnessFlows": "hmz.harnessdrivers._engine.harnessed",
    "CanInstall": "hmz.harnessdrivers._engine.harnessed",
    "CanListModels": "hmz.harnessdrivers._engine.harnessed",
    "CanListSkills": "hmz.harnessdrivers._engine.harnessed",
    "CanMirror": "hmz.harnessdrivers._engine.harnessed",
    "CanReadTraces": "hmz.harnessdrivers._engine.harnessed",
    "CanTally": "hmz.harnessdrivers._engine.harnessed",
    "Described": "hmz.harnessdrivers._engine.harnessed",
    "Flowing": "hmz.harnessdrivers._engine.harnessed",
    "HarnessDriver": "hmz.harnessdrivers._engine.harnessed",
    "Hooked": "hmz.harnessdrivers.profile",
    "Installing": "hmz.harnessdrivers._engine.harnessed",
    "Launcher": "hmz.harnessdrivers.profile",
    "Listing": "hmz.harnessdrivers._engine.harnessed",
    "Mirroring": "hmz.harnessdrivers._engine.harnessed",
    "Profile": "hmz.harnessdrivers.profile",
    "Sign": "hmz.harnessdrivers.profile",
    "Tallying": "hmz.harnessdrivers._engine.harnessed",
    "UNSAID": "hmz.harnessdrivers.profile",
    "alike": "hmz.harnessdrivers.profile",
}


def __getattr__(name: str) -> object:
    """Hands through what this package offers, out of the module it is written in.

    Args:
      name: What was asked for.

    Returns:
      The same object that module holds, so that there is one of each however it was reached.

    Raises:
      AttributeError: If nothing here is called that, as for any other module. It is also
        what sends Python looking for a module of that name beside this one.
    """
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(where_), name)
