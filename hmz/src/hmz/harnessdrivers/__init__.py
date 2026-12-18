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
"""

from __future__ import annotations

from hmz.coganchor.harnessed import (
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

from .profile import ALIKE, UNSAID, Bundled, Hooked, Launcher, Profile, Sign, alike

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
