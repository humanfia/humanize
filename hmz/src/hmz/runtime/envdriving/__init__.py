"""Env drivers as packages: where they are found, and installing and removing one.

An env driver is a directory, or an archive of one, whose root holds an `hmz.toml` of
`type = "env-driver"` (:mod:`hmz.runtime.flowing.manifest`): what opens the environments of
one driver, the `docker` of `-e docker@name/...`. What one is and what it can do is read off
its `hmz.toml`; its code is imported only once its environments are to be opened, or its
runtimes asked about (:mod:`.hosting`).

:mod:`.known` says which ids there are, and what an environment on each may be declared
with. :mod:`.finding` says where they are: the user's, those installed out of a
flowverse and Humanize's own, each id answered by the nearest. :mod:`.installing` copies one
into the user's or a flowverse's place and installs what it depends on.

What this package offers is fetched the first time it is named, and importing it imports none
of its modules: a thread importing one of them by its own name while another imports this package
would wait for the package holding that module's import lock, which the package's own import of
the module would wait for in turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.runtime.envdriving.finding import (
        Driver,
        Found,
        builtin,
        drivers,
        named,
        user,
    )
    from hmz.runtime.envdriving.installing import (
        RECORD,
        Installed,
        install,
        prepared,
        remove,
        site,
    )
    from hmz.runtime.envdriving.known import MIXINS, Kind, kind, kinds

__all__ = [
    "MIXINS",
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
    "named",
    "prepared",
    "remove",
    "site",
    "user",
]

#: Which module each of them is written in, imported the first time it is named.
_WRITTEN = {
    "Driver": "hmz.runtime.envdriving.finding",
    "Found": "hmz.runtime.envdriving.finding",
    "Installed": "hmz.runtime.envdriving.installing",
    "Kind": "hmz.runtime.envdriving.known",
    "MIXINS": "hmz.runtime.envdriving.known",
    "RECORD": "hmz.runtime.envdriving.installing",
    "builtin": "hmz.runtime.envdriving.finding",
    "drivers": "hmz.runtime.envdriving.finding",
    "install": "hmz.runtime.envdriving.installing",
    "kind": "hmz.runtime.envdriving.known",
    "kinds": "hmz.runtime.envdriving.known",
    "named": "hmz.runtime.envdriving.finding",
    "prepared": "hmz.runtime.envdriving.installing",
    "remove": "hmz.runtime.envdriving.installing",
    "site": "hmz.runtime.envdriving.installing",
    "user": "hmz.runtime.envdriving.finding",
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
