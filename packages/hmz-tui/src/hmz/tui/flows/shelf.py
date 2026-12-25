"""What a daemon has of flows: the flowverses, what each lists, what is installed, and what is done.

The answers of `flows.list`, `flowverses.list` and `flowverses.get` as records, which version is
newer and which flowverse can be fetched, the one reading of them that `/flow` and the Flows page
share (:class:`Shelf`), and installing, uninstalling, fetching, adding and removing, each a function
of its own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, cast

import semver

from hmz.tui._internal.words import t
from hmz.tui.pick.calls import LOCAL_DAEMON, _rpc

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

__all__ = [
    "FAILS",
    "GIT",
    "Flowverse",
    "Index",
    "Installed",
    "Listed",
    "Offer",
    "Shelf",
    "Skipped",
    "Version",
    "_rows",
    "_text",
    "add",
    "fetch",
    "fetchable",
    "install",
    "newer",
    "ordered",
    "remove",
    "source_of",
    "uninstall",
]


@dataclass(frozen=True)
class Offer:
    """One flow there is to run, as `flows.list` answers it.

    Attributes:
      name: What it is offered under, which `-f` takes.
      whose: Where it came from: a flowverse, this project's own, or the user's.
      about: What it says it does, in a line.
    """

    name: str
    whose: str
    about: str = ""


@dataclass(frozen=True)
class Installed:
    """One flow installed out of a flowverse, as `flowverses.list` answers it.

    Attributes:
      called: What it is offered under.
      verse: The flowverse it was installed out of.
      id: Its id, which is what that flowverse lists it as.
      version: The version installed: a tag, a ref, or `current`.
    """

    called: str
    verse: str
    id: str
    version: str


#: What a flowverse's or a ref's URL says it is: a git repository, an archive
#: downloaded, or a directory or an archive on the daemon's machine.
GIT, ARCHIVE, LOCAL_SOURCE = "git", "archive", "local"


def source_of(url: str) -> str:
    """Where a URL says something is: `git`, `archive` or `local`, or "" for no URL.

    As a ref to a flowverse or a ref to a flow writes one: `git+<url>`, an archive's `https://` URL,
    or a path.
    """
    if not url:
        return ""
    if url.startswith("git+"):
        return GIT
    if url.startswith(("https://", "http://")):
        return ARCHIVE
    return LOCAL_SOURCE


@dataclass(frozen=True)
class Flowverse:
    """One flowverse, as `flowverses.list` answers it.

    Attributes:
      name: What it is called.
      url: Where it is, as its ref says, anything signed into it taken out, or ""
        for a directory nothing names any more.
      fetched: Whether there is anything of it here yet.
      fixed: Whether it is always listed and cannot be removed.
      edited: Whether something is written into the clone of it.
      error: Why it lists nothing, or "" for nothing wrong.
      source: Where it comes from, as the daemon says: `git`, `archive` or `local`, or ""
        for nowhere.
      origin: Who named it, as the daemon says: `builtin`, `workspace` or `user`.
    """

    name: str
    url: str
    fetched: bool
    fixed: bool
    edited: bool = False
    error: str = ""
    source: str = ""
    origin: str = ""


@dataclass(frozen=True)
class Version:
    """One version of a flow a flowverse lists, as `flowverses.get` answers it.

    Attributes:
      id: The flow's id.
      version: The version: a tag, a ref, or `current`.
      semver: Whether it is `v<semver>` or `<id>-v<semver>`: in order, and offered as an
        update.
      prerelease: Whether it is such a version that says it is not ready.
      ref: The git ref it is, where the daemon says.
      commit: The commit it is, where the daemon says.
    """

    id: str
    version: str
    semver: bool = False
    prerelease: bool = False
    ref: str = ""
    commit: str = ""


#: The semver of a tag, `v<semver>` or `<id>-v<semver>`.
_TAGGED = re.compile(r"(?:\A|-)v?(\d[^\s]*)\Z")


def ordered(version: str) -> semver.Version | None:
    """The semver a version in order is, or None for any other."""
    found = _TAGGED.search(version)
    if found is None or not semver.Version.is_valid(found.group(1)):
        return None
    return semver.Version.parse(found.group(1))


@dataclass(frozen=True)
class Listed:
    """One flow a flowverse lists, as `flowverses.get` answers it.

    Attributes:
      id: What it is listed, installed and run as.
      called: What it is offered under once installed, as `install` takes it.
      kind: `flow` for one the flowverse holds, `ref` for one it points at.
      name: What it is shown as.
      description: One line about it.
      url: Where it is: the ref's URL, or the flowverse's.
      path: The directory of the flowverse it is in; "" for a ref to a flow.
      default: The version installed when none is named, "" where one has to be.
      versions: Every version: the ones in order newest first, then the rest.
      entries: Its entry points as its `hmz.toml` declares them, each its key, name and
        description; none for a ref to a flow whose default version the daemon has not fetched.
    """

    id: str
    called: str = ""
    kind: str = "flow"
    name: str = ""
    description: str = ""
    url: str = ""
    path: str = ""
    default: str = ""
    versions: tuple[Version, ...] = ()
    entries: tuple[tuple[str, str, str], ...] = ()

    @property
    def source(self) -> str:
        """Where it comes from: `git`, `archive` or `local`, or "" for nowhere said."""
        return source_of(self.url)


@dataclass(frozen=True)
class Skipped:
    """Something that could not be listed, and why.

    Attributes:
      at: Its `hmz.toml`'s directory or archive, on the daemon's machine.
      why: What was wrong with it, in a line.
      whose: The flowverse it is in, where that is said; "" where it goes without saying.
    """

    at: PurePath
    why: str
    whose: str = ""


@dataclass(frozen=True)
class Index:
    """What one flowverse lists, as `flowverses.get` answers it, and what it could not.

    Attributes:
      verse: The flowverse.
      listed: Every flow it lists, by id.
      skipped: Every entry and version that could not be listed, with why.
      error: Why it lists nothing, or "".
    """

    verse: str
    listed: Mapping[str, Listed] = field(default_factory=dict[str, Listed])
    skipped: tuple[Skipped, ...] = ()
    error: str = ""

    def flows(self) -> list[str]:
        """Every flow it lists that has a version, by id, alphabetically."""
        return sorted(name for name, one in self.listed.items() if one.versions)

    def find(self, flow: str) -> Listed | None:
        """The flow of this id, or None."""
        return self.listed.get(flow)

    def versions(self, flow: str) -> list[Version]:
        """Every version of one flow: the ones in order newest first, then the rest."""
        found = self.listed.get(flow)
        return list(found.versions) if found is not None else []

    def version(self, flow: str, version: str) -> Version | None:
        """One version of one flow, or None for one it does not list."""
        return next(
            (one for one in self.versions(flow) if one.version == version), None
        )

    def default(self, flow: str) -> Version | None:
        """The version installed when none is named, or None where one has to be named."""
        found = self.listed.get(flow)
        return self.version(flow, found.default) if found and found.default else None

    def shown(self, flow: str) -> Version | None:
        """The version a flow is shown by: its default, else the first it lists."""
        return self.default(flow) or next(iter(self.versions(flow)), None)


def _text(said: Mapping[str, Any], key: str) -> str:
    """One field of an answer as text, "" where it is not there."""
    value = said.get(key)
    return value if isinstance(value, str) else ""


def _rows(said: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    """One field of an answer that is a list of objects, anything else in it left out."""
    found = said.get(key)
    if not isinstance(found, list):
        return []
    return [
        cast("Mapping[str, Any]", one)
        for one in cast("list[object]", found)
        if isinstance(one, dict)
    ]


def _installed_of(said: Mapping[str, Any]) -> list[Installed]:
    """What a `flowverses.*` answer says is installed."""
    return [
        Installed(
            _text(one, "flow"),
            _text(one, "verse"),
            _text(one, "id"),
            _text(one, "version"),
        )
        for one in _rows(said, "installed")
    ]


def _verses_of(said: Mapping[str, Any]) -> list[Flowverse]:
    """The flowverses a `flowverses.*` answer lists, but your own two, which are places."""
    from hmz.tui._internal.model.verses import MINE

    return [
        Flowverse(
            _text(one, "name"),
            _text(one, "url"),
            one.get("fetched") is True,
            one.get("fixed") is True,
            one.get("edited") is True,
            _text(one, "error"),
            _text(one, "source"),
            _text(one, "origin"),
        )
        for one in _rows(said, "verses")
        if _text(one, "name") not in MINE
    ]


def _index_of(said: Mapping[str, Any]) -> Index:
    """What `flowverses.get` answers, as an index."""
    listed: dict[str, Listed] = {}
    for one in _rows(said, "flows"):
        flow = _text(one, "id")
        listed[flow] = Listed(
            flow,
            _text(one, "flow"),
            _text(one, "kind") or "flow",
            _text(one, "name") or flow,
            _text(one, "description"),
            _text(one, "url"),
            _text(one, "path"),
            _text(one, "default"),
            tuple(
                Version(
                    flow,
                    _text(each, "version"),
                    semver=each.get("semver") is True,
                    prerelease=each.get("prerelease") is True,
                    ref=_text(each, "ref"),
                    commit=_text(each, "commit"),
                )
                for each in _rows(one, "versions")
            ),
            tuple(
                (_text(each, "key"), _text(each, "name"), _text(each, "description"))
                for each in _rows(one, "entries")
            ),
        )
    return Index(
        _text(said, "name"),
        listed,
        tuple(
            Skipped(PurePath(_text(one, "at")), _text(one, "why"))
            for one in _rows(said, "skipped")
        ),
        _text(said, "error"),
    )


#: What a call of a daemon raises where it was not reached or refused what it was asked.
FAILS = (LookupError, OSError, RuntimeError, ValueError)


class Shelf:
    """What a daemon says about flows, asked once and asked again after anything lands.

    What `/flow` lists and what the Flows page lists are one reading: the flows there are to
    run (`flows.list`), the installs they are of and the newer version each flowverse lists
    and the flowverses (`flowverses.list`), and what each one lists (`flowverses.get`). Each is
    asked the first time it is wanted and held until :meth:`forgets`. What is changed --
    installed, uninstalled, fetched, added, removed, copied, set up -- is asked of the same
    daemon, through :meth:`asks`.
    """

    def __init__(
        self, daemon: str = LOCAL_DAEMON, workspace: str | None = None
    ) -> None:
        """Holds nothing until it is asked.

        Args:
          daemon: The daemon asked, by name: this machine's unless another is named.
          workspace: The directory whose own flows are listed beside the installed ones, or
            None for the one the interface runs in.
        """
        self.daemon = daemon
        self._workspace = workspace
        self._offers: list[Offer] | None = None
        self._passed: list[Skipped] | None = None
        self._listing: Mapping[str, Any] | None = None
        self._indexes: dict[str, Index] = {}
        #: Why the daemon was not answered since anything was last read, or "".
        self.failed = ""

    @property
    def workspace(self) -> str:
        """The directory a call about one workspace names."""
        return self._workspace or str(Path.cwd())

    def asks(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        writes: bool = False,
    ) -> dict[str, Any]:
        """One call of the daemon, answered.

        Args:
          method: The method.
          params: What it takes.
          writes: Whether it is a write, which carries an `idem` of its own.

        Returns:
          The answer, or nothing for one that is no object.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was not reached or refused
            it, saying why.
        """
        said = _rpc(self.daemon, method, params, writes=writes)
        return cast("dict[str, Any]", said) if isinstance(said, dict) else {}

    def _reads(
        self, method: str, params: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """One read of the daemon, or nothing where it was not answered, keeping why."""
        try:
            said = self.asks(method, params)
        except FAILS as why:
            self.failed = str(why) or type(why).__name__
            return {}
        return said

    def _here(self) -> dict[str, str]:
        """The workspace, as a `flowverses.*` call names it: its refs count too."""
        return {"workspace": self.workspace} if self.workspace else {}

    def all(self) -> list[Offer]:
        """Every flow there is to run."""
        if self._offers is None:
            said = self._reads("flows.list", {"workspace": self.workspace})
            self._offers = [
                Offer(_text(one, "name"), _text(one, "whose"), _text(one, "about"))
                for one in _rows(said, "flows")
            ]
            self._passed = [
                Skipped(
                    PurePath(_text(one, "at")), _text(one, "why"), _text(one, "whose")
                )
                for one in _rows(said, "skipped")
            ]
        return self._offers

    def skipped(self) -> list[Skipped]:
        """What looks like a flow where flows are kept and is not on offer, and why."""
        self.all()
        return list(self._passed or ())

    def entries(self, called: str) -> list[Offer]:
        """The entry points of an installed flow there are to run, each as `<flow>:<key>`.

        Args:
          called: The flow, as it is offered: `@<flowverse>/<id>`, or bare for the official
            flowverse's.

        Returns:
          Every one offered under its key, in the order the daemon lists them; nothing for a
          flow of one entry point, which is offered bare.
        """
        return [one for one in self.all() if one.name.startswith(f"{called}:")]

    def _listed(self) -> Mapping[str, Any]:
        """What `flowverses.list` answers, asked once."""
        if self._listing is None:
            self._listing = self._reads("flowverses.list", self._here())
        return self._listing

    def installs(self) -> dict[tuple[str, str], Installed]:
        """Every flow installed out of a flowverse, by flowverse and id."""
        return {(one.verse, one.id): one for one in _installed_of(self._listed())}

    def updates(self) -> dict[tuple[str, str], str]:
        """The newer version each installed flow's flowverse lists, by flowverse and id."""
        held = {one.called: one for one in _installed_of(self._listed())}
        newer: dict[tuple[str, str], str] = {}
        for one in _rows(self._listed(), "updates"):
            installed = held.get(_text(one, "flow"))
            if installed is not None:
                newer[installed.verse, installed.id] = _text(one, "to")
        return newer

    def index(self, verse: str) -> Index:
        """What one flowverse lists."""
        held = self._indexes.get(verse)
        if held is None:
            held = self._indexes[verse] = _index_of(
                self._reads("flowverses.get", {"name": verse, **self._here()})
            )
        return held

    def passed(self) -> list[Skipped]:
        """Every ref to a flowverse passed over, its name taken, and why."""
        return [
            Skipped(PurePath(_text(one, "at")), _text(one, "why"))
            for one in _rows(self._listed(), "skipped")
        ]

    def verses(self) -> list[Flowverse]:
        """Every flowverse but your own two, which are places rather than indexes.

        A directory under the flowverses home that is not a clone of anything -- what a clone
        killed partway leaves -- is one of them, with nothing to fetch: listed, so that it can
        be removed.
        """
        return _verses_of(self._listed())

    def forgets(self) -> None:
        """Drops everything read, which something landing has made wrong."""
        self._offers = self._listing = self._passed = None
        self._indexes = {}
        self.failed = ""

    @staticmethod
    def module(offer: Offer) -> tuple[str, str]:
        """Which installed flow an offer is of: its flowverse, and the flow's own name.

        A module that holds several flows offers `<flow>:<inside>` for each but the one named
        after it, and all of them are the one install.
        """
        from hmz.tui._internal.model.verses import split

        return split(offer.name.partition(":")[0])

    def held(self, offer: Offer) -> Installed | None:
        """The install an offer is of, or None for a flow of your own."""
        return self.installs().get(self.module(offer))

    def newer(self, offer: Offer) -> str | None:
        """The newer version an offer's flowverse lists, or None for none."""
        return self.updates().get(self.module(offer))

    # -- What is changed --------------------------------------------------------------------

    def install(self, verse: str, flow: str, version: str) -> tuple[str, set[str]]:
        """Installs one version of a flow: seconds of git or a download, so off the loop.

        Args:
          verse: The flowverse.
          flow: The flow's id.
          version: The version, or "" for its default.

        Returns:
          What to say of it, and the flow the install came to, as it is called.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be installed,
            saying why.
        """
        from hmz.tui._internal.model.verses import called

        asked = called(verse, flow)
        after = _installed_of(
            self.asks(
                "flowverses.install",
                {"flow": asked, "version": version, **self._here()},
                writes=True,
            )
        )
        now = next((one.version for one in after if one.called == asked), version)
        said = t("{name} {version} is installed.", name=asked, version=now)
        return said, {asked}

    def uninstall(self, verse: str, flow: str) -> str:
        """Takes one installed flow away, and answers what to say of it.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be, saying why --
            another flow needs it.
        """
        from hmz.tui._internal.model.verses import called

        named = called(verse, flow)
        self.asks("flowverses.uninstall", {"flow": named, **self._here()}, writes=True)
        return t("{name} is uninstalled.", name=named)

    def fetch(self, name: str) -> str:
        """Fetches one flowverse again, or for the first time, and answers what to say.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be fetched, saying
            why.
        """
        self.asks("flowverses.fetch", {"name": name, **self._here()}, writes=True)
        return t("Fetched {name}.", name=name)

    def add(self, url: str, name: str = "") -> tuple[str, str]:
        """Adds a flowverse and fetches it, and answers what to say and what it is called here.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be added, saying
            why.
        """
        before = {
            one.name for one in _verses_of(self.asks("flowverses.list", self._here()))
        }
        after = _verses_of(
            self.asks(
                "flowverses.add",
                {"url": url, "name": name, **self._here()},
                writes=True,
            )
        )
        added = next((one.name for one in after if one.name not in before), name)
        return t("Fetched {name}.", name=added), added

    def remove(self, name: str) -> str:
        """Takes a flowverse away with everything installed out of it, and answers what to say.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be, saying why.
        """
        self.asks("flowverses.remove", {"name": name, **self._here()}, writes=True)
        return t("{name} is removed.", name=name)

    def fork(self, flow: str) -> tuple[str, str]:
        """Copies a flow and returns its directory and qualified name.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it could not be copied, saying
            why.
        """
        said = self.asks(
            "flows.fork", {"flow": flow, "workspace": self.workspace}, writes=True
        )
        return _text(said, "at"), _text(said, "name")

    def setup(self, flow: str, set_up: Mapping[str, Any]) -> None:
        """Writes what the workspace runs a flow with, starting nothing (`flows.setup`).

        Args:
          flow: The flow.
          set_up: Its agents, envs, params, budget, profiling and backup, as `epic.start`
            takes them.

        Raises:
          LookupError, OSError, RuntimeError, ValueError: If it was refused, saying why.
        """
        self.asks(
            "flows.setup",
            {**set_up, "flow": flow, "workspace": self.workspace},
            writes=True,
        )


def newer(one: Version, held: Installed | None) -> bool:
    """Whether a version is an update of what is installed: in order, and after it.

    A version that is not `v<semver>` is never one, nor is any version of a flow whose
    installed version is not in order: that one was asked for by name. A prerelease is one
    only of a prerelease, as the daemon offers updates.
    """
    if held is None or not one.semver:
        return False
    new, old = ordered(one.version), ordered(held.version)
    return (
        new is not None
        and old is not None
        and new > old
        and (not new.prerelease or bool(old.prerelease))
    )


def fetchable(one: Flowverse) -> bool:
    """Whether a flowverse is fetched from anywhere: one with no ref is not."""
    return bool(one.url)


def install(
    verse: str, flow: str, version: str, *, daemon: str = LOCAL_DAEMON
) -> tuple[str, set[str]]:
    """Installs one version of a flow (:meth:`Shelf.install`)."""
    return Shelf(daemon).install(verse, flow, version)


def uninstall(verse: str, flow: str, *, daemon: str = LOCAL_DAEMON) -> str:
    """Takes one installed flow away, and answers what to say of it (:meth:`Shelf.uninstall`)."""
    return Shelf(daemon).uninstall(verse, flow)


def fetch(name: str, *, daemon: str = LOCAL_DAEMON) -> str:
    """Fetches one flowverse again, and answers what to say (:meth:`Shelf.fetch`)."""
    return Shelf(daemon).fetch(name)


def add(url: str, name: str = "", *, daemon: str = LOCAL_DAEMON) -> tuple[str, str]:
    """Adds a flowverse and fetches it, answering what to say and its name (:meth:`Shelf.add`)."""
    return Shelf(daemon).add(url, name)


def remove(name: str, *, daemon: str = LOCAL_DAEMON) -> str:
    """Takes a flowverse away with what was installed out of it (:meth:`Shelf.remove`)."""
    return Shelf(daemon).remove(name)
