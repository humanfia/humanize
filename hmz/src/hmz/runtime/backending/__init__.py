"""Env backends as packages: where they are found, and installing and removing one.

An env backend is a directory, or an archive of one, whose root holds an `hmz.toml` of
`type = "env-backend"` (:mod:`hmz.runtime.flowing.manifest`): what opens the environments of
one backend, the `docker` of `-e docker@name/...`. Nothing here imports one: what one is and
what it can do is read off its `hmz.toml`, and its code is run elsewhere, by a process of its
own (:mod:`hmz.envbackends`).

:mod:`.finding` says where they are: this project's, the user's, those installed out of a
flowverse and Humanize's own, each id answered by the nearest. :mod:`.installing` copies one
into the user's or a flowverse's place and installs what it depends on.
"""

from __future__ import annotations

from .finding import ORIGINS, Backend, Found, backends, builtin, local, named, user
from .installing import (
    RECORD,
    Installed,
    install,
    prepared,
    remove,
    site,
)

__all__ = [
    "ORIGINS",
    "RECORD",
    "Backend",
    "Found",
    "Installed",
    "backends",
    "builtin",
    "install",
    "local",
    "named",
    "prepared",
    "remove",
    "site",
    "user",
]
