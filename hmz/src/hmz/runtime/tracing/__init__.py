"""Inspect agent flow trajectories.

What this package offers is fetched the first time it is named, and importing it imports none
of its modules: a thread importing one of them by its own name while another imports this package
would wait for the package holding that module's import lock, which the package's own import of
the module would wait for in turn.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.runtime.tracing.collector import collect

__all__ = ["collect"]

#: Which module each of them is written in, imported the first time it is named.
_WRITTEN = {
    "collect": "hmz.runtime.tracing.collector",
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
