"""Making a provider: what is asked, what is written down, and what signs in.

A CLI's own login is the only thing that can perform that CLI's login -- it is a browser
opened, a code read out, a token exchanged and refreshed on a schedule nobody else knows. So
it is not reimplemented here: the CLI's own command is run, on this terminal, with its
credential paths pointed into the provider's directory. What it writes when it succeeds is
the provider, and it is the CLI that wrote it.

The ways in that are answers rather than a command -- a key, an endpoint, an account on
somebody's console -- are written down instead, as the variables that backend reads them
under. Both kinds end up as one provider, and a turn run under it cannot tell which it was.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from hmz.coganchor.launch import spawnable

from . import redirect
from .store import ENV, add, filled, find, ready, swaps, ways

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor._internal.model.accounts import Provider, Way

__all__ = ["kept", "make", "signing", "way_of"]

#: What a shell takes for the name of a variable.
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def way_of(cli: str, name: str) -> Way | None:
    """The way in one backend offers under a name.

    Args:
      cli: The backend, by any name it answers to.
      name: What the way is called.

    Returns:
      It, or None for a name that backend does not offer.
    """
    return next((way for way in ways(cli) if way.name == name), None)


def make(
    cli: str, name: str, way: Way, answers: Mapping[str, str] | None = None
) -> Provider:
    """Writes a provider down out of what its way was answered with.

    Args:
      cli: The backend it is for, by any name it answers to.
      name: What to call it.
      way: The way in it was made by.
      answers: What was answered, by variable. A question with a fixed answer that nobody was
        asked takes that.

    Returns:
      The provider, with its directory made and every place a credential of it will land
      ready to be written to.

    Raises:
      ValueError: If the backend or the name is not one that may be used.
      OSError: If the directory cannot be made.
    """
    said = {one.env: one.fixed for one in way.asks if one.fixed} | dict(answers or {})
    return add(
        cli,
        name,
        way=way.name,
        env=kept(way, said),
        args=tuple(filled(one, said) for one in way.args),
    )


def kept(way: Way, said: Mapping[str, str]) -> dict[str, str]:
    """What an account made by a way sets, out of what the way was answered with.

    Only what is kept: a key read off stdin by the CLI's own login ends up inside that CLI's
    store, and a second copy of it in an environment would be a second place to leak. Every
    variable of your own is, and what the way sets whatever the answers are.

    Args:
      way: The way in.
      said: What was answered, by variable, a fixed answer nobody was asked included.

    Returns:
      The variables, as a turn under the account is given them.
    """
    keeping = {one.env for one in way.asks if one.keep}
    env = {
        name: value
        for name, value in said.items()
        if value and (way is ENV or name in keeping)
    }
    return env | dict(way.sets)


def signing(
    provider: Provider, way: Way, answers: Mapping[str, str] | None = None
) -> tuple[list[str], dict[str, str]]:
    """What runs a backend's own way in, under this provider's paths, on somebody's terminal.

    Said rather than run: a login opens a browser, prints a code, waits to be told something,
    and the terminal it does that on is the one somebody is sitting at -- which is the
    interface's that asked, not this process's. What it writes lands in the provider's
    directory, because every path it would have written to is answered by one there.

    Args:
      provider: The provider being signed in, which must already have been made.
      way: The way in, whose own command is what runs.
      answers: What was answered, for a command that takes one of them on its standard input
        or inside its arguments.

    Returns:
      The command, which any process can spawn -- the supervisor that answers the paths
      where there are any to answer -- and the variables to run it with on top of the
      environment it inherits. A way whose command reads a key off its standard input is
      handed it by a shell, out of a variable of the same name: never on a command line,
      which is in every user's `ps`.

    Raises:
      ValueError: If the way runs no command, or reads its standard input into a variable no
        shell could name.
      OSError: If a place its credentials land cannot be made.
    """
    if not way.argv:
        raise ValueError(f"{way.name} runs no command of its own")
    said = {one.env: one.fixed for one in way.asks if one.fixed} | dict(answers or {})
    # Again, in case the provider was made before whatever it is signing into was: a login
    # writes where it reads, and it reads a path that has to be there to be written to.
    ready(provider)
    argv = spawnable(
        redirect.command(swaps(provider), [filled(one, said) for one in way.argv])
    )
    env = dict(provider.env)
    if not way.stdin:
        return argv, env
    if not _VARIABLE.fullmatch(way.stdin):
        raise ValueError(f"{way.stdin!r} is not a variable a shell can name")
    env[way.stdin] = said.get(way.stdin, "")
    # Fed off a pipe, and gone from what the command itself inherits.
    fed = f'printf "%s\\n" "${way.stdin}" | {{ unset {way.stdin}; exec "$@"; }}'
    return ["/bin/sh", "-c", fed, "sh", *argv], env


def again(cli: str, name: str) -> Provider | None:
    """The provider of that name, read back as it is now written down.

    Args:
      cli: The backend, by any name it answers to.
      name: What the provider is called.

    Returns:
      It, or None if it is not there.
    """
    return find(cli, name)
