"""`accounts.*`: the accounts an agent may be run as, listed, made, asked again, taken away.

The accounts page `/settings` opens in the terminal interface reads and writes them here, as
every other client does. What a client is handed of an account is its name, the way it was made
by and the names of the variables it sets -- never a value, since it is drawn where somebody can
read it. A way in that runs the backend's own sign-in needs a terminal, which this daemon has
not got: `accounts.login` makes the account and hands back the command that signs it in, for
the client to run on its own -- the one answer that carries what an account sets, since that
command is run with it.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Any

from hmz.daemon._internal.model.accounts import Provider, asks
from hmz.daemon._internal.rpc import Code, RpcError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from hmz.coganchor.harnessed import Accounting
    from hmz.daemon._internal.model.accounts import Way
    from hmz.daemon._internal.rpc import Handler

__all__ = [
    "METHODS",
    "copy",
    "correct",
    "create",
    "listed",
    "login",
    "models",
    "preview",
    "remove",
]


def listed(hmz: Any) -> dict[str, Any]:
    """Every account, by the backend it is for, and how each backend can be signed into.

    The account this machine is already signed into is listed under each backend that has
    accounts of its own, last of them, as the terminal interface lists it: it is what an
    agent nobody gave an account runs as.
    """
    from hmz.coganchor.providers import LOCAL

    accounts = hmz.accounts
    held: list[Provider] = accounts.all()
    profiles = hmz.backends()
    whose = {one.cli for one in held}
    mine = [
        one
        for profile in profiles
        if profile.name in whose
        and (one := accounts.find(profile.name, LOCAL)) is not None
    ]
    # Read once a backend, for its accounts and its ways alike.
    told = {profile.name: accounts.accounting(profile.name) for profile in profiles}
    return {
        "accounts": [
            _account(accounts, one, told.get(one.cli))
            for one in sorted(
                [*held, *mine], key=lambda one: (one.cli, not one.name, one.name)
            )
        ],
        "backends": [
            {
                "cli": profile.name,
                "ways": [
                    _way(one) for one in accounts.ways(profile.name, told[profile.name])
                ],
                "accounting": {
                    "local": told[profile.name].local,
                    "unaccounted": told[profile.name].unaccounted,
                },
            }
            for profile in profiles
        ],
    }


def _account(accounts: Any, one: Provider, said: Accounting | None) -> dict[str, Any]:
    """One account, as a client is shown it.

    `usable` is whether a turn of its CLI runs under it, as its harness driver says: one the
    driver would refuse is still listed, for somebody to correct or take away. The account
    nobody made is offered apart, so always usable.
    """
    return {
        "cli": one.cli,
        "name": one.name,
        "way": one.way,
        "sets": sorted(one.env),
        "made": one.made,
        "models": [model.name for model in accounts.models(one.cli, one.name)],
        "asked": accounts.asked(one.cli, one.name),
        "serves": list(accounts.serves(one)) if one.name else [],
        "usable": not one.name
        or said is None
        or said.usable is None
        or bool(said.usable(one)),
    }


def _way(way: Way) -> dict[str, Any]:
    return {
        "name": way.name,
        "about": way.about,
        "terminal": bool(way.argv),
        "asks": [
            {
                "env": one.env,
                "about": one.about,
                "secret": one.secret,
                "fixed": one.fixed,
            }
            for one in way.asks
        ],
    }


def create(
    hmz: Any, cli: str, name: str, named: str, answers: Mapping[str, object]
) -> dict[str, Any]:
    """Makes an account out of the answers to a way in.

    Args:
      hmz: Humanize.
      cli: The backend it is for.
      name: What it is called.
      named: The way in it is made by.
      answers: What each variable the way asks is, by name; one left empty is unanswered.

    Returns:
      What :func:`listed` answers afterwards.

    Raises:
      RpcError: 400 for an unknown way, one that needs a terminal, a variable unanswered or
        an invalid name, and 409 for a name taken.
    """
    try:
        way = hmz.accounts.way(cli, named)
    except ValueError as why:
        raise _refused(str(why)) from why
    if way is None:
        raise _refused(f"{cli} has no way in called {named}.")
    if way.argv:
        raise _refused(
            f"{named} runs {cli}'s own sign-in, which needs a terminal: make it from "
            "/settings in hmz."
        )
    said = {key: value for key, value in _answers(answers).items() if value}
    if missing := asks(way, said):
        raise _refused(f"{named} still needs {', '.join(missing)}.")
    try:
        if hmz.accounts.find(cli, name) is not None:
            raise RpcError(
                Code.CONFLICT, f"{cli} has an account called {name} already."
            )
        hmz.accounts.make(cli, name, way, said)
    except (ValueError, OSError) as why:
        raise _refused(str(why)) from why
    return listed(hmz)


def login(
    hmz: Any, cli: str, name: str, named: str, answers: Mapping[str, object]
) -> dict[str, Any]:
    """The command a way in that runs the CLI's own sign-in is, for a terminal to run.

    The terminal is the client's: a login opens a browser, prints a code, waits to be told
    something, and this daemon has nobody at it. So the account is made here where there is
    none of that name yet, and what signs it in is handed back to be run where somebody is --
    on this machine, since what it runs is this machine's supervisor answering the account's
    paths. An account already made by that way is signed in again: written down again with
    whatever was answered now, what it keeps answering the rest.

    Args:
      hmz: Humanize.
      cli: The backend it is for.
      name: What the account is called.
      named: The way in it is made by, which runs a command of its own.
      answers: What each variable the way asks is, by name; one left empty is unanswered.

    Returns:
      `argv`, `env` (the variables to run it with on top of what it inherits) and `cwd`.

    Raises:
      RpcError: 400 for an unknown way, one that runs no command, a variable unanswered or an
        invalid name, and 409 for a name taken by an account made another way.
    """
    from hmz.coganchor.providers.login import signing

    try:
        way = hmz.accounts.way(cli, named)
    except ValueError as why:
        raise _refused(str(why)) from why
    if way is None:
        raise _refused(f"{cli} has no way in called {named}.")
    if not way.argv:
        raise _refused(
            f"{named} runs no command of its own: make it with accounts.create."
        )
    if not name:
        raise _refused(f"Name the account of {cli} to sign in.")
    said = {key: value for key, value in _answers(answers).items() if value}
    try:
        one = hmz.accounts.find(cli, name)
    except ValueError as why:
        raise _refused(str(why)) from why
    if one is not None and one.way != way.name:
        raise RpcError(
            Code.CONFLICT,
            f"{cli} has an account called {name} already, made by {one.way}.",
        )
    given = (dict(one.env) if one is not None else {}) | said
    if missing := asks(way, given):
        raise _refused(f"{named} still needs {', '.join(missing)}.")
    # Written down again only for an answer it keeps that has changed: one its command reads
    # and the CLI keeps in a store of its own is handed over and never written here.
    kept = {each.env for each in way.asks if each.keep}
    changed = one is not None and any(
        one.env.get(key) != value for key, value in said.items() if key in kept
    )
    try:
        if one is None or changed:
            one = hmz.accounts.make(cli, name, way, given)
        argv, env = signing(one, way, given)
        cwd = hmz.accounts.where(cli, name)
    except (ValueError, OSError) as why:
        raise _refused(str(why)) from why
    return {"argv": list(argv), "env": dict(env), "cwd": str(cwd)}


def correct(
    hmz: Any, cli: str, name: str, answers: Mapping[str, object]
) -> dict[str, Any]:
    """Writes an account down again with what its way in is answered with now.

    What is left blank keeps what it was: a client is never handed a value to show back, so it
    can only say what changes. An account of variables of your own takes any variable, one
    made by a way that asks for some only those. A way in that runs the CLI's own sign-in is
    corrected at a terminal, which signs in again (`accounts.login`).

    Raises:
      RpcError: 404 for no such account, and 400 for a variable the way does not ask or a way
        that needs a terminal.
    """
    from hmz.coganchor.providers import ENV

    try:
        one = hmz.accounts.find(cli, name)
    except ValueError as why:
        raise _refused(str(why)) from why
    if one is None or not name:
        raise RpcError(
            Code.NOT_FOUND,
            f"{cli} has no account called {name or 'of this machine'} to correct.",
        )
    way = hmz.accounts.way(cli, one.way) if one.way else None
    if way is not None and way.argv:
        raise _refused(
            f"{name} runs {cli}'s own sign-in, which needs a terminal: sign in again from "
            "/settings in hmz."
        )
    said = _answers(answers)
    # Variables of your own are whichever variables they are.
    if (
        way is not None
        and way.name != ENV.name
        and (unknown := sorted(set(said) - {each.env for each in way.asks}))
    ):
        raise _refused(f"{one.way} asks nothing called {', '.join(unknown)}.")
    env = dict(one.env) | {key: value for key, value in said.items() if value}
    try:
        hmz.accounts.write(cli, name, one.way, env)
    except (ValueError, OSError) as why:
        raise _refused(str(why)) from why
    return listed(hmz)


def remove(hmz: Any, cli: str, name: str) -> dict[str, Any]:
    """Removes an account.

    Raises:
      RpcError: 404 for no such account, and 400 for one that cannot be removed.
    """
    try:
        if not hmz.accounts.remove(cli, name):
            raise RpcError(Code.NOT_FOUND, f"{cli} has no account called {name}.")
    except (ValueError, OSError) as why:
        raise _refused(str(why)) from why
    return listed(hmz)


def models(hmz: Any, cli: str, name: str) -> dict[str, Any]:
    """Asks a CLI what it runs as an account, `""` being this machine's own.

    Raises:
      RpcError: 404 for no such account, and 502 for a CLI that will not say.
    """
    try:
        found = hmz.accounts.find(cli, name)
    except ValueError as why:
        raise _refused(str(why)) from why
    if found is None:
        raise RpcError(
            Code.NOT_FOUND, f"{cli} has no account called {name or 'of this machine'}."
        )
    try:
        hmz.accounts.ask(cli, name)
    except (ValueError, OSError, subprocess.TimeoutExpired) as why:
        raise RpcError(
            Code.UPSTREAM, f"{cli} would not say what it runs: {why}"
        ) from why
    return listed(hmz)


def copy(hmz: Any, cli: str, name: str, into: str) -> dict[str, Any]:
    """Copies an account to another CLI.

    Raises:
      RpcError: 404 for no such account, and 400 for a copy that cannot be made.
    """
    try:
        one = hmz.accounts.find(cli, name)
        if one is None:
            raise RpcError(Code.NOT_FOUND, f"{cli} has no account called {name}.")
        hmz.accounts.copies(one, into)
    except (ValueError, OSError) as why:
        raise _refused(str(why)) from why
    return listed(hmz)


def preview(hmz: Any, cli: str, named: str, names: Sequence[object]) -> dict[str, Any]:
    """Where an account not made yet could be copied, as `serves` says of one once it is.

    For a form being filled in. Only the names of the variables the account would set are
    read, as the store would write them down: nothing is made, signed into, asked or written.

    Args:
      hmz: Humanize.
      cli: The backend it would be for.
      named: The way in it would be made by.
      names: The variables it would set, for the way of variables of your own; any other way
        sets those it asks for and keeps, and those it sets.

    Returns:
      `serves`: the other backends, in the order they are listed.

    Raises:
      RpcError: 400 for a backend nothing drives, a way in it does not offer, or a name
        that is not text.
    """
    from hmz.coganchor.providers.login import kept

    said = [one for one in names if isinstance(one, str)]
    if len(said) != len(names):
        raise _refused("Say each name as text.")
    try:
        way = hmz.accounts.way(cli, named)
    except ValueError as why:
        raise _refused(str(why)) from why
    if way is None:
        raise _refused(f"{cli} has no way in called {named}.")
    # Answered as accounts.create has a way answered, every variable it asks, and with the
    # names given, which only the way of variables of your own keeps. What each holds is
    # nothing anybody reads here.
    answered = dict.fromkeys([*(one.env for one in way.asks), *said], "_")
    drafted = Provider(cli, "", way.name, kept(way, answered))
    return {"serves": list(hmz.accounts.serves(drafted))}


def _answers(answers: Mapping[str, object]) -> dict[str, str]:
    """The answers sent, each of which must be text."""
    if not all(isinstance(one, str) for one in answers.values()):
        raise _refused("Say each answer as text.")
    return {key: str(value) for key, value in answers.items()}


def _refused(message: str) -> RpcError:
    return RpcError(Code.REFUSED, message)


def _hmz() -> Any:
    from hmz.runtime import Hmz

    return Hmz()


#: Every method of `accounts.*`, by name.
METHODS: Mapping[str, Handler] = {
    "accounts.list": lambda _: listed(_hmz()),
    "accounts.create": lambda call: create(
        _hmz(),
        call.params["cli"],
        call.params["name"],
        call.params["way"],
        call.params.get("answers", {}),
    ),
    "accounts.login": lambda call: login(
        _hmz(),
        call.params["cli"],
        call.params["name"],
        call.params["way"],
        call.params.get("answers", {}),
    ),
    "accounts.correct": lambda call: correct(
        _hmz(), call.params["cli"], call.params["name"], call.params.get("answers", {})
    ),
    "accounts.remove": lambda call: remove(
        _hmz(), call.params["cli"], call.params["name"]
    ),
    "accounts.models": lambda call: models(
        _hmz(), call.params["cli"], call.params["name"]
    ),
    "accounts.copy": lambda call: copy(
        _hmz(), call.params["cli"], call.params["name"], call.params["into"]
    ),
    "accounts.preview": lambda call: preview(
        _hmz(), call.params["cli"], call.params["way"], call.params.get("names", [])
    ),
}
