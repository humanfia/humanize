"""Which account a coding agent runs as, kept apart from which CLI it is.

An account is a named set of credentials for one backend: a subscription signed into, a key, an
endpoint of somebody else's speaking that vendor's protocol. An agent configured with one runs its
turns under it -- with that account's variables, and reading its credentials out of the directory
they are kept in rather than out of the one the CLI keeps its own in. Which is what lets one flow
drive two agents of the same CLI as two different accounts at the same time.

The stores of them are the owner's, who says each account this process is to use, and what that
account runs (:func:`lend`, :func:`offers`): an account nobody lent is an account there is none of.

Where a turn goes when the account it runs as goes down is not written here: that is a thing about
the place a turn runs at -- the CLI, the account and the model together -- rather than about the
credentials it runs with, and `hmz.harnessdrivers._engine.nous` is where it is said.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from hmz.drivers._internal.model.accounts import Provider
from hmz.harnessdrivers._engine import backends

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from hmz.drivers._internal.model.accounts import Model

__all__ = [
    "LOCAL",
    "begins",
    "catalogue",
    "composed",
    "directory",
    "environ",
    "find",
    "hushed",
    "lend",
    "offers",
    "swaps",
]

#: What the account this machine is already signed into is called, which is no name at all.
#: It is the CLI as whoever is at this machine runs it -- Humanize did not make it, keeps no
#: credentials for it and cannot take it away -- and it is already the spelling an agent
#: configured with no account uses, in `AgentConfig.provider`. So it is an account here too, and
#: the one thing every backend has whether or not anybody made one.
LOCAL = ""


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
_held = _Lent()


def begins() -> None:
    """Has this process begin with no account lent, and no catalogue."""
    global _held  # noqa: PLW0603 -- one owner a process
    with _lock:
        _held = _Lent()


def lend(one: Provider, at: Path | None) -> None:
    """Lends an account, in place of the one lent under its name before.

    Args:
      one: The account, whose `cli` is its backend's own name.
      at: The directory its credentials are kept in, or None where it keeps none.
    """
    with _lock:
        _held.accounts[one.cli, one.name] = (one, at)


def offers(cli: str, name: str, models: Sequence[Model]) -> None:
    """Says what an account runs, in place of what was said of it before.

    Args:
      cli: The backend, by its own name.
      name: The account, or "" for the CLI as it is signed in.
      models: The models, none where the owner knows of none.
    """
    with _lock:
        _held.models[cli, name] = tuple(models)


def directory(cli: str, name: str) -> Path | None:
    """The directory an account lent under a name is kept in, or None where none was said."""
    with _lock:
        found = _held.accounts.get((cli, name))
    return found[1] if found is not None else None


def catalogue(cli: str, name: str) -> tuple[Model, ...]:
    """What an account was said to run, or nothing."""
    with _lock:
        return _held.models.get((cli, name), ())


def find(cli: str, name: str) -> Provider | None:
    """The account of one backend that is called this.

    Args:
      cli: The backend, by any name it answers to.
      name: What the account is called, or :data:`LOCAL` for the one this machine is already
        signed into.

    Returns:
      It, or None where there is no such account. Never None for :data:`LOCAL`, which is an
      account of every backend there is: it is the CLI as whoever is at this machine runs it,
      and nothing is written down about it.
    """
    profile = backends.named(cli)
    if profile is None:
        # Not a backend, so not an account of one: said of the account this machine is signed
        # into as well as of any other.
        return None
    if name == LOCAL:
        return Provider(cli=profile.name, name=LOCAL, way="")
    with _lock:
        found = _held.accounts.get((profile.name, name))
    return found[0] if found is not None else None


def swaps(provider: Provider) -> tuple[tuple[str, str], ...]:
    """Every path a turn under an account reads and writes somewhere else instead.

    The backend's own credential paths, mapped onto this account's copies of them. Only
    those: a turn under an account keeps the sessions, the settings and the skills the CLI
    already has, and takes nothing but the account from here.

    Args:
      provider: The account.

    Returns:
      One `(the path the CLI names, the path it gets instead)` pair per credential, and
      nothing at all for a backend that has none written down.
    """
    profile = backends.named(provider.cli)
    # Nothing at all for the account this machine is already signed into: what it reads is
    # what the CLI reads, and answering those paths with themselves is a supervisor for
    # nothing.
    kept = directory(provider.cli, provider.name) if provider.name else None
    if profile is None or kept is None:
        return ()
    held: list[tuple[str, str]] = []
    for real, under_it in profile.credentials():
        instead = str(kept / under_it)
        held.append((real, instead))
        # And the same path with the links in it followed, where that is a different
        # spelling: a home reached through one -- `/home` pointing at `/homes` -- is the
        # same file under two names, and a CLI that settles a path before opening it
        # would otherwise name one this table had never heard of.
        settled = os.path.realpath(real)
        if settled != real:
            held.append((settled, instead))
    return tuple(held)


def environ(provider: Provider | None) -> dict[str, str]:
    """What a turn under a provider is run with, on top of what it inherits.

    Args:
      provider: The provider, or None for an agent running as the CLI already runs.

    Returns:
      The variables to add, which is nothing at all where there is no provider.
    """
    return dict(provider.env) if provider is not None else {}


def hushed(
    provider: Provider | None, profile: backends.Profile | None
) -> frozenset[str]:
    """The variables a turn under a provider is run without, whoever left them lying about.

    A provider is which account the agent is, and these CLIs take an account from an
    environment variable before the credentials they were signed in with. So a turn under a
    provider is run without every variable its backend would read an account from, except
    the ones that provider sets itself.

    Args:
      provider: The provider, or None for an agent running as the CLI already runs.
      profile: The backend, or None for a CLI nothing is written down about.

    Returns:
      The variables to take away: nothing at all where there is no provider or no backend.
    """
    if provider is None or profile is None:
        return frozenset()
    return profile.hushes() - set(provider.env)


def composed(
    provider: Provider | None, profile: backends.Profile | None
) -> dict[str, str]:
    """The environment a turn under a provider runs under, as far as its account is concerned.

    This process's own, less what the provider hushes and plus what it sets. It is what says
    where the account points the CLI's model, so it is what the hosts a fence lets through
    are read from, wherever the fence is drawn: a flow's harness and the agent itself read
    them from here, so a variable the turn is run without never opens a host.

    Args:
      provider: The provider, or None for an agent running as the CLI already runs.
      profile: The backend, or None for a CLI nothing is written down about.

    Returns:
      The variables.
    """
    gone = hushed(provider, profile)
    return {
        name: value for name, value in os.environ.items() if name not in gone
    } | environ(provider)
