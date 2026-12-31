"""A CLI's virtual home: its user-level directory, rebuilt for one process of it and dropped after.

A coding agent CLI writes its own configuration while it runs. Claude Code rewrites
`.claude.json` with every project it has been opened in, Codex's app server writes
`projects."<workspace>".trust_level` into `config.toml` for every workspace it opened a writing
thread in -- and a flow opens a great many workspaces, temporary ones among them. Run against the
user's own home, every one of those writes is a change to their configuration that outlives the
run, and is read by every CLI they start afterwards.

So a process of such a CLI is started with its home variable naming a directory of its own,
built on the machine the CLI runs on as it starts and taken away when it stops:

- the files the CLI rewrites (:attr:`~hmz.coganchor.backends.Profile.rewrites`) are *copies* of
  the user's own, so that what it writes lands in the copy and goes with it;
- everything else of the user's home is *linked*, so that credentials, caches and the
  conversations the CLI keeps are the ones it always reads and writes -- a refreshed token is
  the user's refreshed token, and a session is where whatever reads it back looks. A CLI
  that saves such a file by writing another and renaming it over the name replaces the link
  with a file of the virtual home's own; as the home is dropped, each link so replaced is
  written back to what it stood for (:meth:`Home.drop`), unless what is there is newer;
- the user-level skills directory (:attr:`~hmz.coganchor.backends.Profile.lodges`) is a
  directory of links to each of the user's own skills, with the flow's beside them. A flow's
  skill of the same name as one of the user's is the one the CLI finds: the session is the
  flow's, and nothing of the user's is written to say so.

Nothing above the user level is touched: the system's own settings are wherever the CLI reads
them, and the project's are the workspace's, read as the CLI always reads them.

What Humanize itself manages for a CLI that takes it at its user level alone -- Qwen Code's
effort, a gateway's entry in Grok Build's `config.toml` -- is merged into those copies as the
home is built (:attr:`Virtual.merges`), each by a function its driver names (:func:`merger`,
:func:`named_merger`):
said as data, so that a home built on another machine has them merged there too.

Two builders, one for each place a CLI can be: :func:`build`, for a CLI this machine starts,
and `coganchor`'s own, for one it supervises on a harness's machine
(:attr:`hmz.coganchor.anchor.AnchorConfig.harness`) or drives on a target whose own CLI a
native anchor runs (:func:`hmz.coganchor.anchor.drive`) -- both from the same
:class:`Virtual`.

What :func:`build` copies and :meth:`Home.drop` writes back is read and written outside the
agent's fence, so each path is judged where its links lead and then reached through none
(:mod:`hmz.coganchor.beneath`): a link put in the way after the judgement fails rather than
leads elsewhere. And this machine's homes are built in a directory no fence reaches, each
process's fence reaching its own home alone (:func:`homing`).
"""

from __future__ import annotations

import contextlib
import fcntl
import fnmatch
import json
import logging
import os
import re
import secrets
import shutil
import stat
import time
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any

from hmz.coganchor._internal.atomic import creates, writes
from hmz.coganchor._internal.places import machine, private_directory
from hmz.coganchor.beneath import Resolved, unlinked

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable, Iterable, Mapping

    from hmz.coganchor.backends import Profile
    from hmz.coganchor.owned import Edits

__all__ = [
    "GIVEN",
    "STAGED",
    "UNPACKED",
    "Home",
    "Virtual",
    "asked",
    "build",
    "homing",
    "merged",
    "merger",
    "named_merger",
    "virtual",
]

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Virtual:
    """What one CLI's virtual home is made of, wherever it is built.

    Attributes:
      variable: The variable that moves the CLI's home, which is set to the virtual one; ""
        for a CLI that only a flag moves.
      default: Where that home is under the user's own where the variable is unset.
      rewrites: What under that home is copied rather than linked, relative to it.
      outside: For each of those kept outside the home while the variable is unset, where
        -- relative to the user's own home -- as `(path under the home, path under ~)`.
      lodges: The user-level skills directory under the home, or "" for none.
      secures: A variable that keeps where the CLI looks for its sign-in -- a keychain item
        named for its home, a credentials file in it -- where the user's own home would put
        it, or "" for a CLI whose sign-in moves with the home like any other file.
      private: Names directly under the home, each of which may be a glob, that are neither
        linked nor made: what a turn keeps in the virtual home itself, such as the
        conversations of an account projected into it.
      made: Names directly under the home whose own directory is made where the user has
        none yet, so that what the CLI first writes there lands in the user's home rather
        than in this one: where its conversations are kept. A name with a dot is a file, and
        is linked to where it would be without being made.
      kept: Globs of names directly under the home that are the user's to keep but cannot be
        linked before the CLI names them -- a database named for its schema's version. One
        the CLI made in the virtual home, where the user's has none, is moved into the user's
        as the home is dropped.
      skills: The flow's own skills, as `(name, the directory holding its SKILL.md)`.
      flag: The flag that moves the CLI's home where no variable does, which takes it relative
        to the directory `default` is in; "" for a CLI a variable moves.
      merges: What a driver merges into the home once it is built, in order, as
        `(the merger's name, its argument as JSON)` (:func:`merged`).
      records: Where the CLI writes down a path of its home that it reads back, as
        `(database, as a glob; table; column)`: said again as the home is dropped, and as a
        later one is built for a home never dropped.
      keeps: The directory its conversations are kept in instead of the user's home, as an
        absolute path, or "" for the user's: what :attr:`made` and :attr:`kept` link to, and
        what a database it made in the virtual home is moved into, where no supervisor
        answers their paths from there.
    """

    variable: str
    default: str
    rewrites: tuple[str, ...] = ()
    outside: tuple[tuple[str, str], ...] = ()
    lodges: str = ""
    secures: str = ""
    private: tuple[str, ...] = ()
    made: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()
    skills: tuple[tuple[str, str], ...] = ()
    flag: str = ""
    merges: tuple[tuple[str, str], ...] = ()
    records: tuple[tuple[str, str, str], ...] = ()
    keeps: str = ""
    scoped: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        """Refuses a virtual home that would name something outside itself.

        Raises:
          ValueError: If the variable is not a variable name, or a path in it climbs out.
        """
        for name in (self.variable, self.secures):
            if name and not name.replace("_", "a").isalnum():
                raise ValueError(f"unsupported variable {name!r}")
        if not (self.variable or self.flag.startswith("--")):
            raise ValueError(
                "a virtual home needs the variable or the flag that moves it"
            )
        for one in (
            self.default,
            *self.rewrites,
            *(there for _, there in self.outside),
            self.lodges,
            *self.made,
            *(name for name, _ in self.skills),
        ):
            if one.startswith("/") or ".." in one.split("/"):
                raise ValueError(f"unsupported path {one!r} in a virtual home")
        if self.keeps and not os.path.isabs(self.keeps):  # noqa: PTH117
            raise ValueError(
                f"unsupported directory {self.keeps!r} to keep sessions in"
            )
        for name, target in self.scoped:
            if not name or "/" in name or name in (".", ".."):
                raise ValueError(f"unsupported scoped name {name!r} in a virtual home")
            if not os.path.isabs(target):  # noqa: PTH117
                raise ValueError(
                    f"unsupported scoped directory {target!r} in a virtual home"
                )

    def dumps(self) -> str:
        """It, as one JSON line a command line can carry."""
        return json.dumps(
            {
                "variable": self.variable,
                "default": self.default,
                "rewrites": list(self.rewrites),
                "outside": [list(one) for one in self.outside],
                "lodges": self.lodges,
                "secures": self.secures,
                "private": list(self.private),
                "made": list(self.made),
                "kept": list(self.kept),
                "skills": [list(one) for one in self.skills],
                "flag": self.flag,
                "merges": [list(one) for one in self.merges],
                "records": [list(one) for one in self.records],
                "keeps": self.keeps,
                "scoped": [list(one) for one in self.scoped],
            },
            separators=(",", ":"),
        )

    @classmethod
    def loads(cls, said: str) -> Virtual:
        """Reads what :meth:`dumps` wrote.

        Raises:
          ValueError: If it is not that.
        """
        try:
            held = json.loads(said)
            return cls(
                variable=held["variable"],
                default=held["default"],
                rewrites=tuple(held["rewrites"]),
                outside=tuple((one, other) for one, other in held["outside"]),
                lodges=held["lodges"],
                secures=held["secures"],
                private=tuple(held["private"]),
                made=tuple(held["made"]),
                kept=tuple(held["kept"]),
                skills=tuple((one, other) for one, other in held["skills"]),
                flag=held.get("flag", ""),
                merges=tuple((one, other) for one, other in held.get("merges", ())),
                records=tuple(
                    (one, table, column)
                    for one, table, column in held.get("records", ())
                ),
                keeps=held.get("keeps", ""),
                scoped=tuple((one, other) for one, other in held.get("scoped", ())),
            )
        except (KeyError, TypeError) as wrong:
            raise ValueError(f"not a virtual home: {said!r}") from wrong

    def real(self, environ: Mapping[str, str]) -> Path:
        """The user's own home for this CLI, as a process with that environment finds it."""
        moved = environ.get(self.variable) if self.variable else None
        if moved:
            return Path(moved)
        return Path(environ.get("HOME") or Path.home()) / self.default


def virtual(
    profile: Profile,
    skills: Iterable[tuple[str, str]] = (),
    *,
    private: bool = False,
) -> Virtual | None:
    """What a process of one CLI is started with a virtual home of, or None for no such CLI.

    Args:
      profile: The CLI.
      skills: The flow's own skills it is to carry, as `(name, directory)`.
      private: Whether its conversations are kept in the virtual home itself rather than
        linked to the user's: a native turn whose account is projected into it, which brings
        them back from there. Its credentials are then the projected account's alone: none of
        the user's is linked or copied beside them.

    Returns:
      The virtual home, or None for a CLI that writes nothing of its home worth keeping from
      the user and carries no skills there -- every CLI that has not said otherwise -- and for
      one whose variable names a parent of its home rather than the home.
    """
    if not (profile.rewrites or profile.lodges) or not (
        profile.home_var or profile.home_flag
    ):
        return None
    if profile.home_in:
        return None
    names = tuple(dict.fromkeys(said.split("/")[0] for said in profile.sessions))
    creds = {
        said.split("/")[0]
        for said in profile.creds
        if not said.startswith(("~/", "config/"))
    }
    return Virtual(
        variable=profile.home_var,
        default=profile.home_dir,
        rewrites=tuple(
            one for one in profile.rewrites if not (private and one in creds)
        ),
        outside=profile.outside,
        lodges=profile.lodges,
        secures=profile.secures,
        private=(*names, *sorted(creds)) if private else (),
        made=() if private else tuple(one for one in names if not _globbed(one)),
        kept=() if private else tuple(one for one in names if _globbed(one)),
        skills=tuple(skills) if profile.lodges else (),
        flag="" if profile.home_var else profile.home_flag,
        # A private home's databases are its own, brought back with what they name.
        records=() if private else profile.records,
    )


def asked(spec: Virtual | None, edits: Edits | None) -> Virtual | None:
    """A home as a driver written for an owner that builds its CLI's homes asks for it.

    But for `makes`, `files` and `own`, which :func:`build` does as it builds it.

    Raises:
      NotImplementedError: For what only an owner does.
    """
    if spec is None or edits is None:
        return spec
    owned = any(_globbed(name) or "/" in name for name, _ in edits.own)
    if edits.bare or edits.copies or owned:
        raise NotImplementedError("only an owner builds such a home")
    return replace(
        spec,
        rewrites=(*spec.rewrites, *edits.rewrites),
        private=(*spec.private, *edits.without),
        scoped=(*spec.scoped, *edits.scoped),
    )


def _globbed(name: str) -> bool:
    """Whether a name is a pattern rather than a name."""
    return any(one in name for one in "*?[")


#: What a merger is: called with the home just built, what :func:`merged` was given, and what
#: the agent the home is for may read and may write (:func:`build`'s `readable` and `writable`,
#: by which a merger reads the user's files and makes anything among them, outside the agent's
#: fence), it answers None, or the names directly in the home it made a directory of the home's
#: own in place of a link whose files are still the user's -- written back as the home is
#: dropped, as a link the CLI replaced is, rather than going with the home as a merger's own
#: files do.
type Merging = Callable[
    [Path, Any, Callable[[str], bool], Callable[[str], bool]], Iterable[str] | None
]

#: Every way of merging what a driver manages into a virtual home, by its name (:func:`merger`).
_MERGERS: dict[str, Merging] = {}


def merger[M: Merging](merging: M) -> M:
    """Makes a function one way of merging what a driver manages into a virtual home.

    Named by its module and its own name, which only the process it was made in knows it by.

    Args:
      merging: It, which is called with the home just built, what :func:`merged` was given and
        the agent's two judges, and answers as :data:`Merging` says.

    Returns:
      It, as it was.
    """
    return named_merger(f"{merging.__module__}:{merging.__qualname__}")(merging)


def named_merger[M: Merging](name: str) -> Callable[[M], M]:
    """Makes a function a merger under a name that stays when its module is moved.

    What a merger the cog has a port of is made with: a home of an agent whose CLI the cog
    starts is built there, from the name alone, so both sides know a merger by `<harness's
    id>:<what it merges>`. The cog refuses a home naming one it has no port of.

    Args:
      name: That name.

    Returns:
      What makes a function the merger of that name, answering the function as it was.
    """

    def made(merging: M) -> M:
        _MERGERS[name] = merging
        return merging

    return made


def merged(merging: Merging, said: Any = None) -> tuple[str, str]:
    """One merge into a home, as :attr:`Virtual.merges` holds it.

    Args:
      merging: A function :func:`merger` or :func:`named_merger` made one.
      said: What it is to be given, which crosses as JSON.

    Returns:
      `(its name, its argument as JSON)`.

    Raises:
      ValueError: If it is not one of those.
    """
    for name, one in _MERGERS.items():
        if one is merging:
            return name, json.dumps(said)
    raise ValueError(f"{merging.__module__}:{merging.__qualname__} is not a merger")


def _merging(name: str) -> Merging:
    """The merger of that name, which the driver the home is built for has made one.

    Raises:
      ValueError: If there is no merger of that name here.
    """
    try:
        return _MERGERS[name]
    except KeyError:
        raise ValueError(f"no merger {name!r}") from None


@dataclass(frozen=True, slots=True)
class Home:
    """One virtual home, built on this machine.

    Attributes:
      at: Where it is, with every link in its path followed: the spelling a CLI is told.
      real: The user's own home it stands for.
      sets: What a process started in it is to be started with on top of its environment.
      rewrites: What in it is a copy of its own, as :attr:`Virtual.rewrites`.
      kept: What of it is moved into the user's home as it is dropped, as :attr:`Virtual.kept`.
      argv: What the CLI is told after its own name to be started in it: the flag naming it,
        for a CLI no variable moves.
      linked: The names directly in it that were links to the user's home when it was built:
        what is written back as it is dropped, where the CLI replaced one.
      answered: What a supervisor answers a path of the user's home with, as :func:`build`
        took it: where what is written back goes instead, for an account's own file.
      records: Where the CLI writes down paths of this home, as :attr:`Virtual.records`.
      keeps: Where its conversations are kept instead of :attr:`real`, as
        :attr:`Virtual.keeps`; None for the user's home.
      held: The names of :attr:`linked` that were links into :attr:`keeps`: what is written
        back there rather than to the user's home.
      readable: Whether the agent this home is for may read a path, as :func:`build` took it.
      writable: Whether it may write one, as :func:`build` took it: what is written back goes
        only where it may, however the links lead there.
    """

    at: Path
    real: Path
    sets: tuple[tuple[str, str], ...]
    rewrites: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()
    argv: tuple[str, ...] = ()
    linked: tuple[str, ...] = ()
    answered: Callable[[str], str | None] = field(
        default=lambda _path: None, compare=False, repr=False
    )
    records: tuple[tuple[str, str, str], ...] = ()
    keeps: Path | None = None
    held: tuple[str, ...] = ()
    readable: Callable[[str], bool] = field(
        default=lambda _path: True, compare=False, repr=False
    )
    writable: Callable[[str], bool] = field(
        default=lambda _path: True, compare=False, repr=False
    )

    def environ(self, environ: Mapping[str, str] | None) -> dict[str, str]:
        """The whole environment a process of the CLI is started in, given the one it had.

        Args:
          environ: The environment it would have had, or None for this process's own.

        Returns:
          It, with the home moved here.
        """
        return {**(os.environ if environ is None else environ), **dict(self.sets)}

    def spelled(self, pairs: Iterable[tuple[str, str]]) -> tuple[tuple[str, str], ...]:
        """Paths a supervisor answers under the real home, said under this one too.

        A supervisor answers the path a CLI names, before anything follows a link in it: one
        that names a session or a credential through this home names a path no table of the
        real home's has heard of. So each is said again with this home in place of that one,
        and answered the same.

        Not what this home copies: that is this home's own, which the CLI is to read here
        rather than be answered for.

        Args:
          pairs: `(the path the CLI names, the path it gets)`, as a supervisor takes them.

        Returns:
          The pairs, and one more per pair under the real home -- by either spelling of it.
        """
        roots = dict.fromkeys((str(self.real), os.path.realpath(self.real)))
        copied = {one.split("/")[0] for one in self.rewrites}
        held = list(pairs)
        added: list[tuple[str, str]] = []
        for named, instead in held:
            for root in roots:
                if not named.startswith(root + "/"):
                    continue
                under = named[len(root) + 1 :]
                if under.split("/")[0] not in copied:
                    added.append((f"{self.at}/{under}", instead))
        return tuple(dict.fromkeys((*held, *added)))

    def drop(self) -> None:
        """Takes it away: the copies and the links, never what a link points at.

        A link the CLI replaced -- a credential or a session file it saved by renaming another
        over it -- is written back first to what it stood for, or to what a supervisor answers
        that with: a file whole and atomically, with the mode the one there had; a directory a
        file at a time, each that is new or changed. Never over one that is newer, which is
        another process of the same account having saved since: the last to save wins. And
        never where the links lead somewhere the agent may not write, nor from a file it may
        not read: this runs outside its fence, and a link in its own state directory is one it
        could have put there.

        What the CLI made here that is the user's to keep (:attr:`kept`) and that the user's
        home -- or :attr:`keeps`, for a home keeping its conversations there -- has none of yet
        is moved there next, rather than going with the rest: a file, judged as one written
        back is. And a path of this home it wrote down to read back (:attr:`records`) is said
        again with its links followed, while they are still here to follow: what it names is
        where they lead.
        """
        _respelled(self.at, self.records, self.kept, self.writable)
        for name in self.linked:
            whence = (
                self.keeps
                if self.keeps is not None and name in self.held
                else self.real
            )
            entry = self.at / name
            if entry.is_symlink() or not entry.exists():
                continue
            if entry.is_dir():
                try:
                    held = sorted(entry.rglob("*"))
                except OSError as why:
                    log.warning("could not write %s back: %s", entry, why)
                    continue
                for one in held:
                    if one.is_file() and not one.is_symlink():
                        _back(one, whence / name / one.relative_to(entry), self)
            else:
                _back(entry, whence / name, self)
        into = self.real if self.keeps is None else self.keeps
        with contextlib.suppress(OSError):
            for entry in self.at.iterdir() if self.kept else ():
                if not entry.is_symlink() and any(
                    fnmatch.fnmatchcase(entry.name, one) for one in self.kept
                ):
                    _back(entry, into / entry.name, self, made=True)
        try:
            parent = unlinked(str(self.at.parent))
        except OSError as why:
            log.warning("could not take %s away: %s", self.at, why)
            return
        try:
            shutil.rmtree(self.at.name, dir_fd=parent, ignore_errors=True)
        finally:
            os.close(parent)


def build(
    spec: Virtual,
    environ: Mapping[str, str] | None = None,
    *,
    under: Path,
    answered: Callable[[str], str | None] = lambda _path: None,
    readable: Callable[[str], bool] = lambda _path: True,
    writable: Callable[[str], bool] = lambda _path: True,
    edits: Edits | None = None,
) -> Home:
    """Builds one virtual home on this machine, for one process of the CLI about to start.

    Args:
      spec: What it is made of.
      environ: The environment that process would have been started in, which is what says
        where the user's own home is; None for this process's own.
      under: The directory to make it in: its agent's (:func:`homing`). The home is made in it
        as it is held open, reached through no link, and is named there: its own name is
        never followed.
      answered: What a supervisor would answer a path of the user's home with, or None for a
        path it leaves alone: a provider's own copy of a credential, which is what the CLI
        would have read where this home copies the file instead.
      readable: Whether the agent the home is for may read a path, every link in it followed:
        a file it may not is never copied into the home, which it may read, however the
        user's home links to it -- by a merger neither.
      writable: Whether it may write one, every link in it followed: where the home is
        written back to as it is dropped (:meth:`Home.drop`), and where a merger makes
        anything among the user's files.
      edits: What a driver written for an owner that builds its CLI's homes asks of this one.

    Returns:
      The home, to be dropped once the process is over.

    Raises:
      OSError: If it could not be built, which is a turn that must not run: a CLI pointed at
        half a home is a CLI that has lost its settings.
      ValueError: If one of its merges is none of Humanize's. And whatever a merger raises,
        for what it could not merge.
    """
    said = os.environ if environ is None else environ
    real = spec.real(said)
    for one in edits.makes if edits is not None else ():
        if writable(str(real / one)):
            (real / one).mkdir(parents=True, exist_ok=True)
    parent = os.path.realpath(under)
    into = unlinked(parent)
    try:
        name = _made(into)
        at = Path(parent, name)
        try:
            linked, held = _built(spec, said, real, at, answered, readable)
            theirs: set[str] = set()
            for merge, argument in spec.merges:
                merging = _merging(merge)
                theirs.update(
                    merging(at, json.loads(argument), readable, writable) or ()
                )
            if edits is not None:
                _edited(at, real, edits, readable)
                theirs.update(name for name, back in edits.own if back)
            # Paths a home never dropped wrote down, followed before the CLI reads them.
            _respelled(at, spec.records, writable=writable, left=True)
        except BaseException:
            shutil.rmtree(name, dir_fd=into, ignore_errors=True)
            raise
    finally:
        os.close(into)
    # What a merge made the home's own in place of a link is the driver's, never written back
    # -- unless the merger, or what the driver asked, said its files are still the user's.
    linked = tuple(one for one in linked if (at / one).is_symlink() or one in theirs)
    held = tuple(one for one in held if one in linked)
    sets = [(spec.variable, str(at))] if spec.variable else []
    argv: tuple[str, ...] = ()
    if spec.flag:
        # Relative to where the default home is, which is the only way such a flag takes one:
        # climbing out of there, for a home that is somewhere else entirely.
        whence = Path(said.get("HOME") or Path.home()) / spec.default
        argv = (f"{spec.flag}={os.path.relpath(at, whence.parent)}",)
    if spec.secures and spec.secures not in said:
        # The user's own value of the home variable, or nothing: Claude Code names its
        # keychain item and finds `.credentials.json` by this, and an empty one is the home
        # it would have had with the variable unset.
        sets.append((spec.secures, said.get(spec.variable, "")))
    return Home(
        at=at,
        real=real,
        sets=tuple(sets),
        rewrites=spec.rewrites,
        kept=spec.kept,
        argv=argv,
        linked=linked,
        answered=answered,
        records=spec.records,
        keeps=Path(spec.keeps) if spec.keeps else None,
        held=held,
        readable=readable,
        writable=writable,
    )


def _edited(
    at: Path, real: Path, edits: Edits, readable: Callable[[str], bool]
) -> None:
    """Does to a home just built what is left of a driver's edits (:func:`asked`).

    Args:
      at: The home.
      real: The user's own.
      edits: What is asked of it.
      readable: What the agent may read.
    """

    def text(name: str) -> str | None:
        # The home's own copy, for what is copied into it, or else what the user has.
        copied = at / name
        found = copied if copied.is_file() and not copied.is_symlink() else real / name
        if found != copied and not readable(str(found)):
            return None
        try:
            return found.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    for name, _ in edits.own:
        held = at / name
        if held.is_symlink():
            theirs = held.resolve()
            held.unlink()
            held.mkdir()
            for one in theirs.iterdir() if theirs.is_dir() else ():
                _link(held, one.name, one)
        held.mkdir(exist_ok=True)
    if callable(edits.files):
        files = edits.files({name: text(name) for name in edits.reads})
    else:
        files = edits.files
    for name, said in files.items():
        one = at / name
        one.parent.mkdir(parents=True, exist_ok=True)
        if not one.parent.resolve().is_relative_to(at.resolve()):
            raise OSError(f"{name} is in a directory of the user's own")
        # Unlinked first, so that whatever is there, what is written is the home's.
        one.unlink(missing_ok=True)
        one.write_text(said, encoding="utf-8")


#: What may follow `hmz.` in a name :func:`_made` makes, as :func:`tempfile.mkdtemp` picks them.
_LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789_"

#: A name :func:`_made` makes, a virtual home's or an agent's directory of homes': one a path
#: written down in an earlier home names, whatever the directory it was made in, and the only
#: one a sweep takes away (:func:`_swept`). coganchor's `homed` matches the same names.
_HOMED = re.compile(rf"hmz\.[{_LETTERS}]{{8}}")


def _left(at: Path, path: str) -> str | None:
    """Where a path written down in a virtual home since gone is, followed: None for none.

    One whose process was killed is never dropped, and its directory is cleaned away later: the
    same name under `at` is followed through `at`'s links instead -- to somewhere outside it,
    which outlives it. A path still there is left alone: another home's, still in use.
    """
    parts = PurePath(path).parts
    named = [i for i, one in enumerate(parts) if _HOMED.fullmatch(one)]
    if not named or not (under := parts[named[-1] + 1 :]) or os.path.lexists(path):
        return None
    followed = os.path.realpath(at.joinpath(*under))
    if followed.startswith(f"{at}/") or not Path(followed).exists():
        return None
    return followed


def _respelled(
    at: Path,
    records: Iterable[tuple[str, str, str]],
    moved: Iterable[str] = (),
    writable: Callable[[str], bool] = lambda _path: True,
    *,
    left: bool = False,
) -> None:
    """Says each path of a virtual home a CLI's databases hold with that home's links followed.

    Only through a database that is a link, which is the user's, or one of the home's own that
    is moved out of it as it is dropped (`moved`, globs of its names): any other goes with it.
    And only one the agent may write (`writable`) where its links lead. A path whose file is
    not there to follow to is left as it was.

    With `left`, as `at` is built rather than dropped: the paths of every *other* virtual home
    instead that is gone without having been dropped -- its process killed -- followed through
    this one's links (:func:`_left`).
    """
    moved = tuple(moved)
    import sqlite3

    root = f"{at}/"
    for pattern, table, column in records:
        for database in sorted(at.glob(pattern)):
            if not database.is_symlink() and not any(
                fnmatch.fnmatchcase(database.name, one) for one in moved
            ):
                continue
            connection = _connected(database, at, writable)
            if connection is None:
                continue
            try:
                said = connection.execute(
                    f'select rowid, "{column}" from "{table}"'  # noqa: S608 -- names of ours
                    + (
                        f" where \"{column}\" like '%/hmz.%'"
                        if left
                        else f' where substr("{column}", 1, ?) = ?'
                    ),
                    () if left else (len(root), root),
                ).fetchall()
                changes: list[tuple[str, int, str]] = []
                for row, path in said:
                    if not isinstance(path, str):
                        continue
                    followed = (
                        (_left(at, path) or path) if left else os.path.realpath(path)
                    )
                    if followed != path and Path(followed).exists():
                        changes.append((followed, row, path))
                # Read first and written in one short transaction: the database is the user's,
                # and a CLI of theirs may be writing it.
                if changes:
                    with connection:
                        connection.executemany(
                            f'update "{table}" set "{column}" = ?'  # noqa: S608
                            f' where rowid = ? and "{column}" = ?',
                            # Not over one the CLI wrote since it was read.
                            changes,
                        )
            except sqlite3.Error as why:
                log.warning("could not respell %s in %s: %s", column, database, why)
            finally:
                connection.close()


def _connected(
    database: Path, at: Path, writable: Callable[[str], bool]
) -> sqlite3.Connection | None:
    """A database of the home at `at`, opened where its links lead: None where it may not be.

    Not where the agent may not write it -- one of the home's own it may (:func:`_owned`) --
    nor where no database is there -- none is made -- nor where its name held another file
    by the time it was opened. SQLite opens a file by its path alone, so the file it opened
    is checked after: by the name it settled, and by what that name holds, against what was
    judged.
    """
    import sqlite3
    from urllib.parse import quote

    try:
        with Resolved.of(os.path.realpath(database)) as found:
            seen = found.entry()
            if seen is None or not stat.S_ISREG(seen.st_mode):
                return None
            if not (_owned(found, at) or found.allowed(writable, seen)):
                log.warning("not respelling %s: the agent may not write it", database)
                return None
            connection = sqlite3.connect(
                f"file:{quote(os.fsencode(found.at))}?mode=rw", uri=True, timeout=10
            )
            try:
                os.close(found.reopened(seen))
                opened = {
                    name: file
                    for _, name, file in connection.execute("pragma database_list")
                }
            except BaseException:
                connection.close()
                raise
            if opened.get("main") != found.at:
                connection.close()
                log.warning("not respelling %s: it was replaced as it opened", database)
                return None
            return connection
    except (OSError, sqlite3.Error) as why:
        log.warning("could not read %s: %s", database, why)
        return None


def _built(
    spec: Virtual,
    said: Mapping[str, str],
    real: Path,
    at: Path,
    answered: Callable[[str], str | None],
    readable: Callable[[str], bool],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Fills a virtual home in; :func:`build`'s, which takes it away again if this fails.

    What it makes in the home it makes in a directory of it reached through no link. A file it
    copies it copies only where the agent may read what the links lead to (`readable`): the
    copy is the agent's to read, and a link in its state directory is one it could have put
    there. One it may not is left out, as one that is not there is.

    Returns:
      The names directly in it that it linked to the user's home or to where its
      conversations are kept, and of those the ones linked to the latter.
    """
    linked: list[str] = []
    held: list[str] = []
    keeps = Path(spec.keeps) if spec.keeps else None
    sessions = real if keeps is None else keeps
    for one in spec.rewrites:
        whence = real / one
        if not said.get(spec.variable):
            for name, there in spec.outside:
                if name == one:
                    whence = Path(said.get("HOME") or Path.home()) / there
        _copied(Path(answered(str(whence)) or whence), at, one, readable)
    copied = {one.split("/")[0] for one in spec.rewrites}
    scoped = {name for name, _ in spec.scoped}
    for name, target in spec.scoped:
        if name in copied or name == spec.lodges:
            continue
        target_path = Path(target)
        target_path.mkdir(parents=True, exist_ok=True)
        _link(at, name, target_path)
    for name in spec.made:
        if name in copied or name == spec.lodges or name in scoped:
            continue
        if "." not in name:
            (sessions / name).mkdir(parents=True, exist_ok=True)
        elif not sessions.is_dir():
            sessions.mkdir(parents=True)
        if _link(at, name, sessions / name):
            linked.append(name)
            held.append(name)
    if keeps is not None and spec.kept:
        # A database named for its schema's version: whichever the user's home or the kept
        # directory has, linked to the kept one -- there or not yet -- so that the CLI opening
        # it opens that one, as every process keeping its conversations there does.
        keeps.mkdir(parents=True, exist_ok=True)
        names = {
            entry.name
            for root in (real, keeps)
            if root.is_dir()
            for entry in root.iterdir()
            if any(fnmatch.fnmatchcase(entry.name, one) for one in spec.kept)
        }
        for name in sorted(names):
            if _link(at, name, keeps / name):
                linked.append(name)
                held.append(name)
    if real.is_dir():
        for entry in real.iterdir():
            name = entry.name
            if name in copied or name == spec.lodges or name in scoped:
                continue
            if any(fnmatch.fnmatchcase(name, one) for one in spec.private):
                continue
            if _link(at, name, entry):
                linked.append(name)
    if spec.lodges:
        into = at / spec.lodges
        os.close(unlinked(str(into), make=lambda path: path.startswith(f"{at}/")))
        flows = {name for name, _ in spec.skills}
        theirs = real / spec.lodges
        if theirs.is_dir():
            for entry in theirs.iterdir():
                if entry.name not in flows:
                    _link(into, entry.name, entry)
        for name, whence in spec.skills:
            _link(into, name, Path(whence))
    return tuple(linked), tuple(held)


def _copied(source: Path, at: Path, one: str, readable: Callable[[str], bool]) -> None:
    """Copies one file the CLI rewrites into its home `at`, as `one` there.

    Read only where the agent may read what its links lead to (`readable`), and then only the
    file judged, reached through no link (:class:`~hmz.coganchor.beneath.Resolved`); written
    in the directory of the home it goes in, reached through none either. The copy keeps its
    mode and times, as `shutil.copy2` keeps them.

    Raises:
      OSError: If it could not be copied, which is a home not to start a CLI in -- its name
        holding another file since it was judged among that.
    """
    name = PurePath(one).name
    into = unlinked(str((at / one).parent), make=lambda path: path.startswith(f"{at}/"))
    try:
        try:
            found = Resolved.of(os.path.realpath(source))
        except (FileNotFoundError, NotADirectoryError):
            return  # nothing there to copy
        with found:
            seen = found.entry()
            if seen is not None and stat.S_ISDIR(seen.st_mode):
                # A directory the CLI writes into -- Claude's backups of what it rewrites --
                # starts empty: what it holds is the user's, and none of it is read back.
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, dir_fd=into)
                return
            if seen is None or not stat.S_ISREG(seen.st_mode):
                return
            if not found.allowed(readable, seen):
                log.warning("not copying %s: the agent may not read it", source)
                return
            with os.fdopen(found.reopened(seen), "rb") as reading:
                writes(
                    name,
                    iter(lambda: reading.read(1 << 20), b""),
                    mode=stat.S_IMODE(seen.st_mode),
                    dir_fd=into,
                )
        os.utime(
            name,
            dir_fd=into,
            follow_symlinks=False,
            ns=(seen.st_atime_ns, seen.st_mtime_ns),
        )
    finally:
        os.close(into)


def _link(at: Path, name: str, to: Path) -> bool:
    """Links one name in the directory `at`, reached through no link, to what it stands for.

    Returns:
      Whether it linked it: one already there is left as it is.
    """
    into = unlinked(str(at))
    try:
        os.symlink(to, name, dir_fd=into)
    except FileExistsError:
        return False
    finally:
        os.close(into)
    return True


#: Below this much free space where an agent's directory of homes is made, in bytes and as a
#: share of the whole file system, making one warns: its homes hold copies of the CLI's
#: settings and whatever the CLI writes into them, beside what a runtime of the CLI unpacks
#: there, and the machine directory is often a small file system held in memory.
_LOW_BYTES = 256 << 20
_LOW_SHARE = 0.10


def _spaced(into: int, named: str) -> None:
    """Warns where the file system an agent's directory was made on, held at `into`, is low.

    A warning and no more: nothing is refused, and nothing is set aside for the agent. Only
    where both are low, so that a small file system with room enough is not warned of for
    every agent.
    """
    try:
        seen = os.fstatvfs(into)
    except OSError:
        return
    whole, free = seen.f_blocks * seen.f_frsize, seen.f_bavail * seen.f_frsize
    if whole and free < _LOW_BYTES and free < whole * _LOW_SHARE:
        log.warning(
            "%s has %d MiB free of %d MiB: what an agent's CLI keeps there may fill it",
            named,
            free >> 20,
            whole >> 20,
        )


def _owned(found: Resolved, at: Path) -> bool:
    """Whether a path, its links followed, is a file of the home at `at` itself.

    Such a file is the agent's own, whatever its fence says, as the home is its own process's:
    it is read and written as its home is dropped without asking the fence. What a link in the
    home leads to is no file of the home, and is judged where it leads.
    """
    return found.at.startswith(f"{at}/")


def _made(into: int) -> str:
    """Makes a directory of its own, mode `0700`, in the one held at `into`.

    A virtual home, in its agent's directory of homes; or that directory, in `homes`
    (:func:`homing`).

    Returns:
      Its name there, as :data:`_HOMED` matches one.
    """
    while True:
        name = "hmz." + "".join(secrets.choice(_LETTERS) for _ in range(8))
        try:
            os.mkdir(name, 0o700, dir_fd=into)
        except FileExistsError:
            continue
        return name


def _back(entry: Path, whence: Path, home: Home, *, made: bool = False) -> None:
    """Writes one file the CLI saved in its home back to where it stands for in the user's.

    One saved in place of a link goes to what the link pointed at -- or to what a supervisor
    answers that with -- over what is there, unless that is newer; one the CLI made that is
    the user's to keep (`made`) goes only where nothing is there yet. Only where the agent may
    write what the links lead to, and from a file it may read (:attr:`Home.writable`,
    :attr:`Home.readable`) -- the home's own files being its to read: this runs outside its
    fence. Each is judged where its links lead
    and then reached through none (:class:`~hmz.coganchor.beneath.Resolved`): what is read is
    the file judged, written beside where it lands and moved there. Never raises: this runs as
    a home is dropped, which is the end of a turn.

    Args:
      entry: The file the CLI saved.
      whence: Where it stands for in the user's home.
      home: The home it is in, for what a supervisor answers that with and what the agent may
        reach.
      made: Whether the CLI made it rather than replacing a link with it.
    """
    there: str | Path = whence
    try:
        with Resolved.of(os.path.realpath(entry)) as source:
            now = source.entry()
            if now is None or not stat.S_ISREG(now.st_mode):
                if made and now is not None and stat.S_ISDIR(now.st_mode):
                    log.warning(
                        "not moving %s: only a file the CLI made is moved", entry
                    )
                return
            if not (_owned(source, home.at) or source.allowed(home.readable, now)):
                log.warning(
                    "not writing %s back to %s: the agent may not reach it",
                    entry,
                    there,
                )
                return
            # Over no link for what it made, which a copy would write through; where the
            # links lead for what it replaced, as the link it replaced led.
            named = (
                whence
                if made
                else os.path.realpath(home.answered(str(whence)) or whence)
            )
            making: Callable[[str], bool] = (
                (lambda _at: False) if made else home.writable
            )
            with Resolved.of(named, make=making) as target:
                there = target.at
                was = target.entry()
                if not target.allowed(home.writable, was):
                    log.warning(
                        "not writing %s back to %s: the agent may not reach it",
                        entry,
                        there,
                    )
                    return
                if was is not None and (
                    made
                    or not stat.S_ISREG(was.st_mode)
                    or was.st_mtime_ns >= now.st_mtime_ns
                ):
                    return  # there already, saved there since, or not a file to write over
                with os.fdopen(source.reopened(now), "rb") as reading:
                    (creates if made else writes)(
                        target.name,
                        iter(lambda: reading.read(1 << 20), b""),
                        mode=stat.S_IMODE((was or now).st_mode),
                        dir_fd=target.dir,
                    )
                os.utime(
                    target.name,
                    dir_fd=target.dir,
                    follow_symlinks=False,
                    ns=(now.st_atime_ns, now.st_mtime_ns),
                )
    except OSError as why:
        log.warning("could not write %s back to %s: %s", entry, there, why)


#: How long a directory of an agent's homes is left alone before a sweep may take it as one
#: left behind, in seconds: its maker locks it as soon as it is made, so this only covers the
#: moment between the two.
_SWEPT_AFTER = 60.0

#: How `homes`, and an agent's directory of homes in it, are held: to be read or locked, never
#: through a link at their own name.
_HELD = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


#: In an agent's directory of homes, beside them: what is written for the agent's CLI to load
#: -- an extension, a configuration -- which its processes read and none of them changes
#: (:meth:`hmz.coganchor.agents.AgentBase.given`).
GIVEN = "given"

#: The same, of what a runtime of the agent's CLI unpacks there for itself to load, which its
#: processes write (:meth:`hmz.coganchor.agents.AgentBase.unpacked`).
UNPACKED = "unpacked"

#: The same, of the copies of the agent's credentials a supervisor answers its CLI's reads
#: with, which its processes write as their scratch is written
#: (:attr:`hmz.coganchor.fence.Fence.stage`).
STAGED = "staged"


def homing() -> tuple[Path, Callable[[], None]]:
    """Makes the directory one agent's virtual homes are built in, held for as long as it is.

    In `homes` of the machine directory (:func:`hmz.places.machine`), which is one of
    Humanize's stores, and so reached by no fence: the fence of a process started in a home
    reaches that home alone (:meth:`hmz.coganchor.agents.AgentBase.spawned`), and nothing
    else of this directory or of the agent's -- but :data:`GIVEN`, :data:`UNPACKED` and
    :data:`STAGED` in it, which every process of the agent's reaches. Held locked while the
    agent is, so that one whose process went without taking it away -- killed, or crashed --
    is swept away as a later one is made: nothing else cleans them away there.

    `homes` must be what the machine directory must be, a directory of this user's that nobody
    else can write (:func:`hmz.places.private_directory`). It is held open while the agent is,
    and making this directory in it, locking it, sweeping those left behind and taking it away
    all go through that descriptor, never through a link.

    Returns:
      The directory, every link in its path followed, and what takes it away again: what is
      in it, and its lock.

    Raises:
      PermissionError: If `homes` is not a directory of this user's that nobody else can
        write: a link is not.
    """
    root = Path(os.path.realpath(machine()), "homes")
    with contextlib.suppress(FileExistsError):
        root.mkdir(mode=0o700)
    if not private_directory(root):
        raise PermissionError(
            f"{root} is not a directory only this user can write; remove it"
        )
    into = os.open(root, _HELD)
    try:
        _swept(into)
        name = _made(into)
        held = os.open(name, _HELD, dir_fd=into)
    except BaseException:
        os.close(into)
        raise
    made = root / name
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _spaced(held, str(made))
        for one in (GIVEN, UNPACKED, STAGED):
            os.mkdir(one, 0o700, dir_fd=held)
    except BaseException:
        os.close(held)
        shutil.rmtree(name, dir_fd=into, ignore_errors=True)
        os.close(into)
        raise

    def unmade() -> None:
        shutil.rmtree(name, dir_fd=into, ignore_errors=True)
        os.close(held)
        os.close(into)

    return made, unmade


def _swept(into: int) -> None:
    """Takes away each directory of homes in `into` left behind: unlocked, and not just made.

    Only one of the names :func:`_made` makes (:data:`_HOMED`).
    """
    try:
        entries = list(os.scandir(into))
    except OSError:
        return
    for entry in entries:
        if not _HOMED.fullmatch(entry.name):
            continue
        try:
            if (
                not entry.is_dir(follow_symlinks=False)
                or time.time() - entry.stat(follow_symlinks=False).st_mtime
                < _SWEPT_AFTER
            ):
                continue
            held = os.open(entry.name, _HELD, dir_fd=into)
        except OSError:
            continue
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            continue  # its agent holds it still
        else:
            shutil.rmtree(entry.name, dir_fd=into, ignore_errors=True)
        finally:
            os.close(held)
