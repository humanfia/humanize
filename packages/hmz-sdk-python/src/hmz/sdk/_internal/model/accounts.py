"""What an account is, how one is signed into, and what a model runs at.

The ways into a coding agent CLI and the questions each puts are facts every end reads: the
runtime writes an account down out of the answers, the daemon hands the ways over the wire, and
the terminal interface asks them on a form. The models a CLI says it runs, and the efforts each
is run at, are read the same way by everything that offers one. Written here, at the bottom, so
that asking what a way still needs costs no credential store and saying `auto` costs no table
of every CLI: each is a type or a pure function, holding no state and touching no file.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "AUTO",
    "STALE",
    "SWARM",
    "Asked",
    "Model",
    "Provider",
    "Way",
    "asks",
    "env",
    "name_refused",
    "overdue",
    "written",
]


#: What an account may be called: a name that is one path component, holds nothing a shell or
#: a filesystem reads as something else, and cannot climb out of the directory it names.
_NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


@dataclass(frozen=True, slots=True)
class Model:
    """One model a backend runs, and the efforts it runs at.

    What a backend answered when it was asked what it runs, rather than anything written down
    here: :mod:`hmz.coganchor.models` is what asks and what keeps the answer.

    Attributes:
      name: What to ask the backend for. The id it answers to, never an alias it also takes:
        `opus` is whichever Opus is newest today and something else tomorrow, so an epic that
        recorded it says nothing about what actually ran.
      efforts: The efforts this model takes, hardest first, which is not always all of the
        ones its backend has.
      swarms: Whether it also runs a turn as a fleet of subagents rather than as one agent,
        which is a second thing to say about a turn and not a harder version of the first --
        so it is chosen alongside the effort rather than among them.
    """

    name: str
    efforts: tuple[str, ...]
    swarms: bool = False


#: What an effort is prefixed with to ask for a turn run as a fleet of subagents rather than
#: as one agent: `max` and `swarmmax` are the same thinking at two widths. Part of how a rung
#: is spelled rather than anything one driver invented: whatever reads an effort -- the
#: interface that offers one, the check that refuses one, the driver that sends one -- has to
#: take the prefix off before it has a rung, and a second copy of the word is a second chance
#: for one of them to read `swarmmax` as a rung no backend has.
SWARM = "swarm"

#: The written form of no rung at all: an agent asked for `auto` is an agent Humanize says
#: nothing to its CLI about how hard to think, which leaves the model at whatever that CLI
#: gives it.
#:
#: It exists because a rung is not always a thing a model has. Cursor's `composer-2.5`,
#: `gemini-3.1-pro` and `auto` take no rung, Antigravity has models with no variants, and a
#: gateway serves plenty of models that reason at one setting and no other. Inside, such an
#: agent runs at `""` -- the absence of a rung, which every driver already knows to say
#: nothing about. But `""` cannot be written down: an agent is spelled `CLI/MODEL:EFFORT`
#: everywhere a person or a settings file names one, and `cursor-agent/composer-2.5:` is not
#: a line anybody would type. Nor can the effort just be left off where it is written back:
#: a model may hold a `:` of its own, and `qwen3:latest` written with no effort after it reads
#: back as `qwen3` at `latest`. So the absence gets a word.
#:
#: The two are one value and not two. Every way in normalises `auto` to `""` and every way
#: out writes `""` back as `auto`, so nothing downstream has to know there were ever two
#: spellings, and a backend whose ladder happens to be empty is asked for the same nothing
#: as a model that simply has no rungs.
AUTO = "auto"


def written(effort: str) -> str:
    """One effort as a line names it, which is where the absence of a rung gets its word.

    The inverse of what :func:`hmz.coganchor.backends.read` does to an `auto` it is given.
    Used wherever an agent is written back out -- a settings file, a run remembered for `hmz`
    to offer again, the line the interface shows -- so that an agent at no rung round-trips
    instead of becoming `MODEL:`, which is not a spec anything can read.

    Args:
      effort: The rung, in the backend's own wording, or "" for no rung at all.

    Returns:
      That rung, or :data:`AUTO` where there is none.
    """
    return effort or AUTO


@dataclass(frozen=True, slots=True)
class Asked:
    """One thing a person has to say for a way in to be usable.

    Attributes:
      env: The environment variable the answer becomes, which is how every one of these CLIs
        takes a credential that was not left behind by a login. It is also what the answer is
        called wherever it is written down.
      about: The question, as it is put to whoever is answering it.
      secret: Whether what they type is a secret, and so is neither echoed nor shown again.
      keep: Whether the answer is kept as that variable. False for one that is only handed to
        the command the way runs -- a key read off stdin ends up inside the CLI's own store,
        and keeping a second copy of it in an environment would be a second place to leak it.
      fixed: What it is when nobody is asked, for a question with an answer that is usually
        right.
    """

    env: str
    about: str
    secret: bool = False
    keep: bool = True
    fixed: str = ""


@dataclass(frozen=True, slots=True)
class Way:
    """One way of getting credentials into a backend, as that backend offers it.

    A CLI has more than one: the subscription it signs into, an API key of the vendor's own,
    a gateway speaking the vendor's protocol, an account on somebody's console. Each is a
    different thing to be told and lands somewhere different -- a login writes the CLI's own
    store, a key is an environment variable -- and an account is one of these, answered.

    Attributes:
      name: What this way is called, which is what an account says it was made by.
      about: One line saying what it is, for whoever is choosing between them.
      argv: The backend's own command to run for it, under the account's own paths, with the
        terminal handed over -- which is what makes a login a login rather than a form. Empty
        for a way that is only answers.
      asks: What to ask before running it, in the order to ask.
      sets: What this way sets whatever the answers are, such as the variable that switches a
        backend onto a vendor's cloud.
      args: What to add to the backend's own command line for a turn run under it, with
        `{VARIABLE}` filled in from the answers -- for a backend told about an account on its
        command line rather than through its environment.
      stdin: The variable whose answer is written to `argv`'s standard input, for a command
        that reads a key rather than prompting for one.
    """

    name: str
    about: str
    argv: tuple[str, ...] = ()
    asks: tuple[Asked, ...] = ()
    sets: tuple[tuple[str, str], ...] = ()
    args: tuple[str, ...] = ()
    stdin: str = ""


@dataclass(frozen=True, slots=True, eq=False)
class Provider:
    """One named set of credentials for one backend: an account.

    What a flow chooses between when two agents drive the same CLI as two different accounts:
    an agent is configured with a name, and a turn of it runs with this account's variables
    and reads its credentials out of this account's own directory rather than the CLI's. The
    record alone: where it is kept and what a turn under it is run as are
    :mod:`hmz.coganchor.providers`'.

    Attributes:
      cli: The backend this is for, under the name that backend is called here.
      name: What this account is called, which is what an agent is configured with; "" for
        the one the machine is already signed into.
      way: The way it was made by, as :class:`Way` names them.
      env: What a turn run under it is given on top of the environment it inherits.
      args: What to add to the backend's own command line for such a turn.
      made: When it was made, as the moment written down.

    Where a turn goes when an account fails is not written here: that is a thing about the
    place a turn runs at -- the CLI, the account and the model together -- rather than about
    the credentials it runs with, and `hmz.coganchor.nous` is where it is said.
    """

    cli: str
    name: str
    way: str = "env"
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    args: tuple[str, ...] = ()
    made: str = ""

    def _fields(self) -> tuple[object, ...]:
        return (
            self.cli,
            self.name,
            self.way,
            frozenset(self.env.items()),
            self.args,
            self.made,
        )

    def __eq__(self, other: object) -> bool:
        """The same account: every field alike, whichever store read it back."""
        if not isinstance(other, Provider):
            return NotImplemented
        return self._fields() == other._fields()

    def __hash__(self) -> int:
        """Hashed by its fields, as it is compared."""
        return hash(self._fields())


def asks(way: Way, given: Mapping[str, str]) -> list[str]:
    """What a way still has to be told before it can be used.

    Args:
      way: The way in.
      given: What has been answered so far.

    Returns:
      The variables that are neither answered nor answerable from a fixed value, in the order
      the way asks them.
    """
    return [one.env for one in way.asks if not given.get(one.env) and not one.fixed]


def env(said: str) -> dict[str, str]:
    """Reads variables of your own out of the lines they were typed as.

    Args:
      said: `NAME=VALUE` a line at a time, as somebody typed them. Blank lines and lines
        starting with `#` are nothing; a line with no `=` in it is a line to correct.

    Returns:
      The variables, in the order they were given.

    Raises:
      ValueError: If a line is not a variable.
    """
    held: dict[str, str] = {}
    for line in said.splitlines():
        said_line = line.strip()
        if not said_line or said_line.startswith("#"):
            continue
        name, sep, value = said_line.partition("=")
        if not sep or not name.strip():
            raise ValueError(f"{line!r} is not NAME=VALUE")
        held[name.strip()] = value.strip()
    return held


def name_refused(name: str) -> str:
    """Why an account may not be called something, asked before anything is written down.

    Args:
      name: What it would be called.

    Returns:
      Why not, or "" for a name an account may have.
    """
    if _NAMED.match(name):
        return ""
    return (
        f"{name!r} is not a valid account name: letters, digits, dot, dash "
        "and underscore, starting with a letter or a digit"
    )


#: How long what a backend said it runs is taken as what it runs. Vendors move their lists
#: under a kept one -- `grok-4.5` was offered, and a fortnight later was an `unknown model id`
#: -- and every id in a list nobody asked again is offered as if it were not.
STALE = datetime.timedelta(days=7)


def overdue(when: str) -> bool:
    """Whether an account last asked then is too old to go on offering unasked.

    Args:
      when: The moment it was last asked, as :func:`hmz.coganchor.models.asked` answers it,
        "" for never.

    Returns:
      True for one never asked, or asked longer than :data:`STALE` ago.
    """
    try:
        at = datetime.datetime.strptime(when, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.UTC
        )
    except ValueError:
        return True
    return datetime.datetime.now(datetime.UTC) - at > STALE
