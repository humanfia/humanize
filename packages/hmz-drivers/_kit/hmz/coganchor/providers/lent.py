"""The accounts and catalogues an owner lends this process, read in place of those on disk.

A process that drives a harness for another one is told each account it is to use, and what
that account runs, by whoever owns the stores. Once :func:`lends` has been called here,
:mod:`~hmz.coganchor.providers.store` and :mod:`hmz.coganchor.models` answer with what was
lent and look at neither store: an account nobody lent is an account there is none of.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from hmz.coganchor._internal.model.accounts import Model, Provider

__all__ = ["account", "catalogue", "directory", "lend", "lends", "lent", "offers"]


@dataclass(slots=True)
class _Lent:
    """What was lent, by the backend's own name and the account's."""

    accounts: dict[tuple[str, str], tuple[Provider, Path | None]] = field(
        default_factory=dict[tuple[str, str], "tuple[Provider, Path | None]"]
    )
    models: dict[tuple[str, str], tuple[Model, ...]] = field(
        default_factory=dict[tuple[str, str], "tuple[Model, ...]"]
    )


_lock = threading.Lock()
_held: _Lent | None = None


def lends(on: bool) -> None:  # noqa: FBT001 -- the one thing there is to say
    """Has this process go by what it is lent from here on, or by the stores on disk again."""
    global _held  # noqa: PLW0603 -- one owner a process
    with _lock:
        _held = _Lent() if on else None


def lent() -> bool:
    """Whether this process goes by what it is lent."""
    return _held is not None


def lend(one: Provider, at: Path | None) -> None:
    """Lends an account, in place of the one lent under its name before.

    Args:
      one: The account, whose `cli` is its backend's own name.
      at: The directory its credentials are kept in, or None for where the store keeps it.
    """
    with _lock:
        if _held is not None:
            _held.accounts[one.cli, one.name] = (one, at)


def offers(cli: str, name: str, models: Sequence[Model]) -> None:
    """Says what an account runs, in place of what was said of it before.

    Args:
      cli: The backend, by its own name.
      name: The account, or "" for the CLI as it is signed in.
      models: The models, none where the owner knows of none.
    """
    with _lock:
        if _held is not None:
            _held.models[cli, name] = tuple(models)


def account(cli: str, name: str) -> Provider | None:
    """The account lent under a name, or None."""
    with _lock:
        found = _held.accounts.get((cli, name)) if _held is not None else None
    return found[0] if found is not None else None


def directory(cli: str, name: str) -> Path | None:
    """The directory an account lent under a name is kept in, or None where none was said."""
    with _lock:
        found = _held.accounts.get((cli, name)) if _held is not None else None
    return found[1] if found is not None else None


def catalogue(cli: str, name: str) -> tuple[Model, ...]:
    """What an account was said to run, or nothing."""
    with _lock:
        return _held.models.get((cli, name), ()) if _held is not None else ()
