"""Env drivers as packages: where they are found, and installing and removing one.

An env driver is a directory, or an archive of one, whose root holds an `hmz.toml` of
`type = "env-driver"` (:mod:`hmz.runtime.flowing.manifest`): what opens the environments of
one driver, the `docker` of `-e docker@name/...`. What one is and what it can do is read off
its `hmz.toml`; its code is imported only once its environments are to be opened, or its
runtimes asked about (:mod:`.hosting`).

:mod:`.known` says which ids there are, and what an environment on each may be declared
with. :mod:`.finding` says where they are: this project's, the user's, those installed out of a
flowverse and Humanize's own, each id answered by the nearest. :mod:`.installing` copies one
into the user's or a flowverse's place and installs what it depends on.
"""

from __future__ import annotations

from .finding import ORIGINS, Driver, Found, builtin, drivers, local, named, user
from .installing import (
    RECORD,
    Installed,
    install,
    prepared,
    remove,
    site,
)
from .known import MIXINS, Kind, kind, kinds

__all__ = [
    "MIXINS",
    "ORIGINS",
    "RECORD",
    "Driver",
    "Found",
    "Installed",
    "Kind",
    "builtin",
    "drivers",
    "install",
    "kind",
    "kinds",
    "local",
    "named",
    "prepared",
    "remove",
    "site",
    "user",
]
