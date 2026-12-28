"""What a provider is, and where the credentials of one are kept.

One directory per provider, under `~/.local/share/hmz/providers/<cli>/<name>/`: what it
was made by and what a turn under it is run with, in `provider.json`, and beside that the files
the CLI itself writes when it signs in -- kept at the same names it uses, under `home/` for the
ones inside its own directory and `user/` for the ones outside it.

Nothing here reaches a CLI. Making a provider is :mod:`hmz.coganchor.providers.login`, running a
turn under one is :mod:`hmz.coganchor.providers.redirect`, and this is only the answer to "which
ones are there, and what is in each".
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from hmz.coganchor import backends
from hmz.coganchor._internal import atomic
from hmz.coganchor._internal.model.accounts import Provider, Way, name_refused
from hmz.coganchor._internal.places import data

from . import lent

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.harnessed import Accounting
    from hmz.coganchor.launch import Launch

__all__ = [
    "ENV",
    "LOCAL",
    "Stored",
    "accounting",
    "add",
    "at",
    "command",
    "composed",
    "copies",
    "find",
    "grants",
    "hushed",
    "providers",
    "serves",
    "swaps",
    "ways",
    "where",
]

#: What the file a provider is written down in is called.
_HELD = "provider.json"

#: What the account this machine is already signed into is called, which is no name at all.
#: It is the CLI as whoever is at this machine runs it -- Humanize did not make it, keeps no
#: credentials for it and cannot take it away -- and it is already the spelling an agent
#: configured with no account uses, in `AgentConfig.provider` and in `Runs.provider`. So it is
#: an account here too, and the one thing every backend has whether or not anybody made one.
LOCAL = ""

#: The way in that every backend has, whatever else it offers: variables of your own. Every
#: one of these CLIs reads a key out of the environment under some name of its own -- pi has
#: one per provider it knows, opencode has one for each of a hundred and eighty -- and a list
#: of all of them would be a list to keep in step with six vendors. So the names are typed.
ENV = Way(
    name="env",
    about="variables of your own: whatever this CLI reads a key or an endpoint under",
)


def accounting(cli: str) -> Accounting:
    """How accounts of one backend are made, as its harness driver says.

    Args:
      cli: The backend, by any name it answers to.

    Returns:
      What its driver says, or what is true of every CLI's accounts where it says nothing.
    """
    from hmz.coganchor import harnessed

    packaged = harnessed.capable(cli, harnessed.CanAccount)
    return packaged.accounting() if packaged is not None else harnessed.Accounting()


def ways(cli: str, said: Accounting | None = None) -> tuple[Way, ...]:
    """Every way there is of getting credentials into one backend.

    Args:
      cli: The backend, by any name it answers to.
      said: What :func:`accounting` says of it, where that was asked already.

    Returns:
      What that backend offers, in the order it offers them, and variables of your own last
      where that backend accepts arbitrary credentials -- as its driver's
      :class:`~hmz.coganchor.harnessed.Accounting` says: one whose ways are `own` takes only
      those it names. Nothing at all for a name no backend answers to.
    """
    profile = backends.named(cli)
    if profile is None:
        return ()
    if (said or accounting(profile.name)).ways == "own":
        return profile.ways
    return (*profile.ways, ENV)


@dataclass(frozen=True, slots=True, eq=False)
class Stored(Provider):
    """An account as this store reads it back: the record, and where it is kept.

    What every one of this store's answers is, so that whoever holds one can say where its
    credentials are without asking the store again.
    """

    @property
    def at(self) -> Path:
        """The directory its credentials are kept in, as :func:`at` says."""
        return at(self)


def at(provider: Provider) -> Path:
    """The directory an account's credentials are kept in.

    Which for one Humanize made is its own directory, and for the account this machine is
    already signed into is the CLI's own home: those credentials are the CLI's, which is what
    makes that account the one nobody has to make.

    Args:
      provider: The account.
    """
    if not provider.name:
        profile = backends.named(provider.cli)
        return profile.directory() if profile is not None else Path()
    return lent.directory(provider.cli, provider.name) or where(
        provider.cli, provider.name
    )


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
    if profile is None or not provider.name:
        return ()
    held: list[tuple[str, str]] = []
    for real, under_it in profile.credentials():
        instead = str(at(provider) / under_it)
        held.append((real, instead))
        # And the same path with the links in it followed, where that is a different
        # spelling: a home reached through one -- `/home` pointing at `/homes` -- is the
        # same file under two names, and a CLI that settles a path before opening it
        # would otherwise name one this table had never heard of.
        settled = os.path.realpath(real)
        if settled != real:
            held.append((settled, instead))
    return tuple(held)


def _auth(path: Path) -> dict[str, object]:
    """The credential document, or no entries that can justify a write."""
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return {}
    return cast("dict[str, object]", entries) if isinstance(entries, dict) else {}


def _opencode_refreshes(path: Path) -> bool:
    """OpenCode and MiMo keep all providers in one file. A key can contain a refresh marker."""
    return any(
        isinstance(entry, dict)
        and cast("dict[str, object]", entry).get("type") == "oauth"
        for entry in _auth(path).values()
    )


def grants(provider: Provider) -> tuple[list[Path], list[Path]]:
    """The selected sign-in's read and write grants for a fenced turn.

    Login runs separately. A turn needs no place to create a new sign-in.
    Read a virtual home's settings from the store. A refresh can replace
    a token by renaming a sibling over it (the suffix rule in `policy.answered`),
    and a lock directory must be removable. Where either requires a directory
    grant, it also covers the settings in that same directory.
    """
    from hmz.coganchor import _lending

    profile = backends.named(provider.cli)
    if profile is None or not provider.name:
        return [], []
    root = at(provider)
    # One lent is kept where its owner says, which is whose word its directory is on.
    store = (
        under() if lent.directory(provider.cli, provider.name) is None else root.parent
    )
    resolved = store.resolve()
    copied = {root / "home" / name for name in profile.rewrites}
    copied.update(root / "user" / name for _, name in profile.outside)
    read: list[Path] = []
    write: list[Path] = []
    paths = dict.fromkeys(Path(dest) for _, dest in swaps(provider))
    for path in paths:
        # Granting a file directly follows its links. A link left by a
        # previous turn must not turn that grant into another account's.
        if path.resolve() != resolved / path.relative_to(store):
            raise PermissionError(f"cannot grant a linked account path: {path}")
    # A Grok provider command can renew an access token without a
    # refresh token. Never grant the settings directory for this account,
    # even when a second credential in it also needs updating.
    grok = root / "home/auth.json"
    external = (
        profile.name == "grok"
        and grok in paths
        and grok.is_file()
        and _auth(grok).get("auth_mode") == "external"
    )
    for path in paths:
        if path.suffix == ".lock":
            # Pi locks even a static key on reload and creates auth.json
            # on first use. Keep both mappings for every named account.
            write.append(path.parent)
        elif path.is_dir():
            # The directory is itself the mapped credential (Anthropic,
            # Kimi, MiniMax). It holds the token files and their locks.
            write.append(path)
        elif path.is_file():
            if path in copied or (
                profile.name == "cursor-agent" and path.parent == root / "home"
            ):
                # Claude's two settings spellings, MiniMax's config, and
                # Cursor's account display. The actual tokens live elsewhere.
                read.append(path)
            elif profile.name in {"opencode", "mimo"}:
                # These CLIs update the file in place. MCP sign-ins
                # refresh independently in mcp-auth.json.
                if path.name == "auth.json" and not _opencode_refreshes(path):
                    read.append(path)
                else:
                    write.append(path)
            elif external and path == grok:
                write.append(path)
            elif _lending.refreshes(str(path)):
                # A rotated token may be saved by renaming a sibling.
                write.append(path if external else path.parent)
            else:
                read.append(path)
    # A separate file mount under its writable directory would pin the file
    # on bubblewrap, preventing the very replacement that directory permits.
    return (
        [path for path in read if path.parent not in write],
        [path for path in write if path.parent not in write],
    )


def command(provider: Provider, argv: list[str] | tuple[str, ...]) -> Launch:
    """Says what runs `argv` under an account's own paths.

    Args:
      provider: The account.
      argv: The backend to run and its own arguments.

    Returns:
      `argv`, with the paths the controller answers for it -- held under nothing where
      there is nothing to point anywhere else, so that an account which is only variables
      costs no supervisor at all. Started with :mod:`hmz.coganchor.launch`.
    """
    from .redirect import command as redirected

    return redirected(swaps(provider), argv)


def _held(provider: Provider) -> dict[str, Any]:
    """An account as it is written down."""
    return {
        "cli": provider.cli,
        "name": provider.name,
        "way": provider.way,
        "env": dict(provider.env),
        "args": list(provider.args),
        "made": provider.made,
    }


def under() -> Path:
    """Where every provider is kept, which is one directory of Humanize's data directory.

    Returns:
      The directory, whether or not anything is in it.
    """
    return data() / "providers"


def where(cli: str, name: str) -> Path:
    """The directory one provider's credentials are kept in.

    Args:
      cli: The backend it is for, by any name it answers to.
      name: What the provider is called.

    Returns:
      The path, whether or not anything is there yet.

    Raises:
      ValueError: If the backend is not one there is, or the name is not one a provider may
        have -- a name is a directory, and one that climbs out of this one is not a name.
    """
    profile = backends.named(cli)
    if profile is None:
        raise ValueError(f"{cli}: unknown agent")
    if why := name_refused(name):
        raise ValueError(why)
    return under() / profile.name / name


def providers(cli: str = "") -> list[Provider]:
    """Every provider there is, or every one for a backend.

    Args:
      cli: The backend to list, by any name it answers to, or "" for all of them.

    Returns:
      One per provider, by backend and then by name. A directory holding nothing readable is
      not a provider and is left out rather than raised about: the list is what can be run.
      So is one under a name no provider could be made under, or under a directory no backend
      answers to -- a provider whose CLI is not one of these has no credentials written down
      and so no paths to answer, which is a turn that would run as whoever is at this machine.
    """
    profile = backends.named(cli) if cli else None
    wanted = profile.name if profile is not None else cli
    held: list[Provider] = []
    for folder in sorted(_directories(under())):
        whose = backends.named(folder.name)
        if whose is None or (wanted and whose.name != wanted):
            continue
        held.extend(
            provider
            for named in sorted(_directories(folder))
            if not name_refused(named.name)
            and (provider := _read(whose.name, named)) is not None
        )
    return held


def serves(one: Provider) -> tuple[str, ...]:
    """Which other backends this account could be run as.

    A vendor's credential is the vendor's rather than the CLI's: an Anthropic key is an
    Anthropic key whether Claude Code, pi, opencode or mimocode is holding it, and a
    subscription token is one under whatever name each of them reads it under. So an account
    made for one backend is often an account several others could be run as -- which is worth
    saying at the moment it is made, since making the same key four times by hand is four
    places to correct it when it is rotated.

    Args:
      one: The account.

    Returns:
      The other backends, in the order Humanize lists them. Nothing at all for an account
      that cannot travel: a subscription signed into writes the CLI's own credential store,
      in that CLI's own format, and nothing else reads it.
    """
    return tuple(
        profile.name
        for profile in backends.profiles()
        if profile.name != backends.named(one.cli).name  # pyright: ignore[reportOptionalMemberAccess]
        and backends.serves(one.env, profile.name) is not None
    )


def copies(one: Provider, cli: str, name: str = "") -> Provider:
    """Writes one account down for another backend, under the same name.

    Written over where there is already one of that name for that backend, which is what
    makes this a way of correcting several at once: a key rotated is a key rotated everywhere
    it was copied to, said once.

    Args:
      one: The account to copy.
      cli: The backend to copy it to, by any name it answers to.
      name: What to call it there, defaulting to what it is called here.

    Returns:
      The account as it is now written down for that backend.

    Raises:
      ValueError: If that backend could not be run as this account at all, or the name is not
        one an account may be kept under.
      OSError: If it cannot be written.
    """
    held = backends.serves(one.env, cli)
    if held is None:
        raise ValueError(f"{one.cli}/{one.name} cannot be used with {cli}")
    made = _as_made(cli, held)
    # And what that way adds to the command line, filled in as making it would have: Qwen
    # Code given an Anthropic key and endpoint with no `--auth-type anthropic` beside them
    # takes no turn at all, so a copy said to be made by that way has to carry it too.
    way = next((one for one in ways(cli) if one.name == made), ENV)
    args = tuple(filled(one, held) for one in way.args)
    return add(cli, name or one.name, made, held, args)


def _as_made(cli: str, env: Mapping[str, str]) -> str:
    """What to say a copied account was made by, on the backend it was copied to.

    Args:
      cli: The backend it is being written down for.
      env: What a turn under it is run with, under that backend's own names.

    Returns:
      The name of that backend's own way that asks for exactly these, so that a copied
      Anthropic key reads as the key way rather than as something nobody recognises -- and
      variables of your own where it has no such way, which is what these are then.
    """
    wanted = set(env)
    for way in ways(cli):
        if way.argv:
            continue  # a way with a command of its own is a login, and this is not one
        asked = {one.env for one in way.asks if one.keep} | {
            name for name, _ in way.sets
        }
        if asked == wanted:
            return way.name
    return ENV.name


def find(cli: str, name: str) -> Provider | None:
    """The account of one backend that is called this.

    Args:
      cli: The backend, by any name it answers to.
      name: What the account is called, or :data:`LOCAL` for the one this machine is already
        signed into.

    Returns:
      It, or None where there is no such account -- including for a name no account could
      have, since nothing can be kept under one. Never None for :data:`LOCAL`, which is an
      account of every backend there is: it is the CLI as whoever is at this machine runs it,
      and nothing is written down about it.
    """
    profile = backends.named(cli)
    if profile is None:
        # Not a backend, so not an account of one. Said of the account this machine is signed
        # into as well as of any other: a name nothing answers to must not be written down as
        # though it were, or a line with a typo in it reports success and leaves a file
        # nothing will ever read back.
        return None
    if name == LOCAL:
        return Stored(cli=profile.name, name=LOCAL, way="")
    if lent.lent():
        one = lent.account(profile.name, name)
        return (
            Stored(one.cli, one.name, one.way, one.env, one.args, one.made)
            if one is not None
            else None
        )
    if name_refused(name):
        return None
    return _read(profile.name, under() / profile.name / name)


def _writes(at: Path, said: str) -> None:
    """Writes one of these files whole, kept to its owner alone from the moment it exists.

    Args:
      at: The file to end up with.
      said: What to put in it.

    Note:
      Written beside and then moved into place, so that a file read while it is being written
      is the old one or the new one and never half of each -- and beside it under a name
      nothing else will pick, because two `hmz` at once (a menu saving while a script copies
      an account) writing one fixed `.new` is one of them finding its own file already moved
      away. It is `0600` before anything is written into it, which is what these hold: a
      key, a token, or an endpoint somebody pays for. A file that was readable for the moment
      between being written and being chmodded was readable.
    """
    atomic.writes(at, said, mode=0o600)


def add(
    cli: str,
    name: str,
    way: str = ENV.name,
    env: Mapping[str, str] | None = None,
    args: tuple[str, ...] = (),
) -> Provider:
    """Writes a provider down, and makes the directory its credentials will be kept in.

    What it holds is replaced rather than merged: a provider made again is the answers given
    the second time, and the credentials a login left in its directory are left alone -- a
    key corrected is not a reason to sign in again.

    Args:
      cli: The backend it is for, by any name it answers to.
      name: What to call it.
      way: The way it was made by.
      env: What a turn under it is run with.
      args: What to add to the backend's own command line.

    Returns:
      The provider, as it is now written down.

    Raises:
      ValueError: If the backend or the name is not one that may be used.
      OSError: If the directory cannot be made or the file cannot be written.
    """
    at = where(cli, name)
    profile = backends.named(cli)
    assert profile is not None  # noqa: S101 -- `where` has already refused anything else
    provider = Stored(
        cli=profile.name,
        name=name,
        way=way,
        env=dict(env or {}),
        args=tuple(args),
        made=datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    # The directory before the file: a login run under this provider writes into it, and
    # 0700 is what every one of these CLIs keeps its own credential directory at. A level at
    # a time, because `mkdir` gives the mode to the last of them and leaves the rest at
    # whatever the umask says -- and what is being made here is a directory of credentials.
    _kept(at)
    # Whole and then moved into place, and kept to its owner: it holds keys, and keys are not
    # for the rest of the machine.
    _writes(at / _HELD, json.dumps(_held(provider), indent=2) + "\n")
    ready(provider)
    return provider


def ready(provider: Provider) -> None:
    """Makes the places this provider's credentials will land, before anything writes one.

    A CLI writing its credentials file expects the directory it keeps its own in to be there;
    its own always is. The provider's is made here instead, at the mode these CLIs keep theirs
    at, so that a turn which refreshes a token has somewhere to write it back to.

    Args:
      provider: The provider.
    """
    for _, instead in swaps(provider):
        _kept(Path(instead).parent)


def _kept(at: Path) -> None:
    """Makes a directory and every one above it, each kept to its owner alone.

    `Path.mkdir(parents=True, mode=...)` gives the mode to the last directory only and makes
    the rest at whatever the umask allows, which for a tree of credentials is the wrong way
    round: what is being made is `~/.local/share/hmz/providers/<cli>/<name>/...`, and
    every level of it is this user's business and nobody else's.

    Args:
      at: The directory to make.
    """
    made: list[Path] = []
    for one in (at, *at.parents):
        if one.exists():
            break
        made.append(one)
    for one in reversed(made):
        one.mkdir(exist_ok=True)
        # Set rather than passed: `mkdir` takes the umask off the mode it is given, and a
        # group-writable directory of credentials is not what 0700 was asked for.
        one.chmod(0o700)


def remove(cli: str, name: str) -> bool:
    """Takes a provider away, credentials and all.

    Args:
      cli: The backend it is for, by any name it answers to.
      name: What it is called.

    Returns:
      Whether there was one to take away. Everything under it goes with it, which is the
      point: what is being removed is an account this machine can run turns as -- and so does
      the catalogue of what it runs, kept apart from it on this machine.

    Raises:
      ValueError: If the backend or the name is not one that may be used.
      OSError: If its directory cannot be removed.
    """
    from hmz.coganchor import models

    at = where(cli, name)
    if not at.is_dir():
        return False
    shutil.rmtree(at)
    # A cache, so a machine directory that cannot be reached is no reason to keep an account
    # somebody asked to be rid of: one made again under this name is asked the moment it is.
    with contextlib.suppress(OSError):
        models.where(cli, name).unlink(missing_ok=True)
    return True


def _read(cli: str, at: Path) -> Provider | None:
    """Reads one provider back off its directory.

    Args:
      cli: The backend whose directory it was found under, which is what it is for whatever
        the file says -- the place it is kept is the answer, and the file only describes it.
      at: The provider's directory.

    Returns:
      It, or None where there is nothing readable there.
    """
    try:
        said = json.loads((at / _HELD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(said, dict):
        return None
    held = cast("dict[str, Any]", said)
    env = held.get("env")
    args = held.get("args")
    return Stored(
        cli=cli,
        name=at.name,
        way=str(held.get("way") or ENV.name),
        env={
            str(key): str(value)
            for key, value in (
                cast("dict[Any, Any]", env).items() if isinstance(env, dict) else ()
            )
        },
        args=tuple(str(one) for one in cast("list[Any]", args))
        if isinstance(args, list)
        else (),
        # And nothing else: a `fallback` an older Humanize wrote here named the account to
        # carry on under, which accounts no longer say, so it is read past and gone the next
        # time the account is written down.
        made=str(held.get("made") or ""),
    )


def _directories(at: Path) -> list[Path]:
    """Every directory directly inside one, and nothing at all where there is no such place."""
    try:
        return [path for path in at.iterdir() if path.is_dir()]
    except OSError:
        return []


def filled(said: str, answers: Mapping[str, str]) -> str:
    """Fills the answers into something written with `{VARIABLE}` in it.

    Args:
      said: The text, as a way wrote it.
      answers: What was answered, by variable.

    Returns:
      The text with each `{VARIABLE}` replaced by its answer, and anything else left as it is
      -- a brace that names nothing is a brace the backend itself is being given.
    """
    for name, value in answers.items():
        said = said.replace("{" + name + "}", value)
    return said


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
