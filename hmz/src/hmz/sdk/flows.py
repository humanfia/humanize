"""The flows on offer, and the flowverses they come from, as a program of the SDK asks for them.

What :class:`hmz.runtime.Flows` and :class:`hmz.runtime.Flowverses` answer in the process that
asks, asked here of this machine's daemon instead: every flow on offer, what one declares, a
copy of one, the flows running, and the flowverses -- what each index lists, what is installed
out of it, adding, fetching and removing one and installing and uninstalling a flow. Each call
is one session with the daemon, opened for it and closed after: nothing is read from or written
into Humanize's own directories by this process, which is the daemon's to do.

The records answered are what the daemon says, typed: a flowverse's directory, or an installed
flow's, is a place on the daemon's machine and is not among them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from posixpath import normpath
from typing import TYPE_CHECKING, Any, NamedTuple
from urllib.parse import unquote, urlsplit

from hmz.model import Refused

if TYPE_CHECKING:
    import os
    from pathlib import Path

    import semver

    from hmz.sdk.client import Client
    from hmz.sdk.families.flows import Declared, Flow
    from hmz.sdk.families.flowverses import Kept, Verse

__all__ = [
    "Flows",
    "Flowverses",
    "Index",
    "Installed",
    "LiveCall",
    "Release",
    "Skipped",
    "Update",
]

#: Humanize's own flowverse, whose flows are offered bare.
_OFFICIAL = "official"

#: The flows of your own: this project's, and the ones in Humanize's data directory. Places
#: like any other, but read where they stand rather than fetched, and so no daemon lists them
#: among the indexes: they are always there, after the rest, and looked in first.
_LOCAL = "local"
_USER = "user"
_MINE = (_LOCAL, _USER)

#: The code a daemon answers a flowverse it has none of with.
_NOT_FOUND = 404

#: `owner/repo`, which is how a repository on GitHub is named in an index.
_OWNED = re.compile(r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*\Z")


def _session() -> Client:
    """One session with this machine's daemon, started where none runs: closed by its holder."""
    from hmz.sdk.client import Client

    return Client.local(kind="sdk")


def _whole(workspace: str | os.PathLike[str] | None) -> str:
    """A workspace as the daemon takes one: its whole path, the current directory for none."""
    from pathlib import Path

    return str(
        (Path.cwd() if workspace is None else Path(workspace)).expanduser().absolute()
    )


@dataclass(frozen=True, slots=True)
class LiveCall:
    """One flow call going in the daemon, as its running tree shows it.

    Attributes:
      ref: The flow's canonical ref.
      name: Its name in its module.
      depth: How many flows deep: 1 for the flow its epic was started with.
      since: When it started, on the daemon's monotonic clock.
      id: Its id in its epic's journal, or 0 for an epic that keeps none.
      parent: The call that made it, or None for the one its epic was started with.
      task: What it was called to do.
      resumable: Whether its flow says it can be picked up again.
    """

    ref: str
    name: str
    depth: int
    since: float
    id: int
    parent: LiveCall | None
    task: str
    resumable: bool


@dataclass(frozen=True, slots=True)
class Release:
    """One release of one flow, as its flowverse's index lists it.

    Attributes:
      name: The flow, without the user it is listed under.
      version: Its SemVer.
      description: What the manifest says of it.
      repo: Where it is fetched from: `owner/repo` on GitHub, or a URL.
      ref: The tag or branch it is, "" for none.
      commit: The commit it is installed at.
      subdir: The directory of the repository it is in, "" for the top.
      license: Its licence, as the manifest says it.
      dependencies: The flows it needs, by what the index calls each, to a range of releases.
      owner: The user it is listed under, "" for none.
    """

    name: str
    version: str
    description: str
    repo: str
    ref: str
    commit: str
    subdir: str
    license: str
    dependencies: dict[str, str]
    owner: str

    @property
    def listed(self) -> str:
        """What the index calls it: `<flow>`, or `<user>/<flow>` for one listed under a user."""
        return f"{self.owner}/{self.name}" if self.owner else self.name

    @property
    def owned(self) -> str:
        """Who owns its repository on GitHub, in lower case, or "" for one elsewhere."""
        if _OWNED.match(self.repo):
            return self.repo.partition("/")[0].lower()
        said = urlsplit(self.repo)
        if (said.hostname or "") not in ("github.com", "www.github.com"):
            return ""
        # Read as it will be fetched: `%2e` is a dot, and `humanfia/../evil/x` is evil's.
        path = normpath("/" + unquote(said.path).strip("/"))
        return path.lstrip("/").partition("/")[0].lower()

    @property
    def semver(self) -> semver.Version:
        """The version, as something that compares."""
        import semver

        return semver.Version.parse(self.version)

    @property
    def url(self) -> str:
        """What git fetches it from: GitHub's address for `owner/repo`, else the URL itself."""
        return (
            f"https://github.com/{self.repo}" if _OWNED.match(self.repo) else self.repo
        )


class Skipped(NamedTuple):
    """A manifest of an index that was not listed, and why.

    Attributes:
      at: The file, on the daemon's machine.
      why: What was wrong with it, in a line.
    """

    at: Path
    why: str


class Index(NamedTuple):
    """Everything one flowverse's index lists, as it was last fetched, and what it could not.

    Attributes:
      verse: The flowverse.
      releases: Every release that read, by what the index calls its flow and then newest
        first.
      skipped: Every manifest that did not, with why.
    """

    verse: str
    releases: tuple[Release, ...] = ()
    skipped: tuple[Skipped, ...] = ()

    def flows(self) -> list[str]:
        """Every flow it has a release of, by what it calls it, alphabetically."""
        return sorted({one.listed for one in self.releases})

    def versions(self, flow: str) -> list[Release]:
        """Every release of one flow, by what the index calls it, newest first."""
        return sorted(
            (one for one in self.releases if one.listed == flow),
            key=lambda one: one.semver,
            reverse=True,
        )

    def release(self, flow: str, version: str) -> Release | None:
        """One release of one flow, or None for one it does not list."""
        return next(
            (one for one in self.versions(flow) if one.version == version), None
        )

    def newest(self, flow: str, spec: str = "") -> Release | None:
        """The release to install of a flow when nobody said which.

        The newest that is not a prerelease, else the newest prerelease.

        Args:
          flow: The flow, by what the index calls it.
          spec: A range it must fall in, as a dependency writes one, or "" for any.

        Returns:
          The release, or None where there is none -- or none in the range.

        Raises:
          ValueError: If `spec` is not a range.
        """
        fits = [
            one
            for one in self.versions(flow)
            if not spec or _satisfies(one.semver, spec)
        ]
        return next((one for one in fits if not one.semver.prerelease), None) or next(
            iter(fits), None
        )


@dataclass(frozen=True, slots=True)
class Installed:
    """One flow installed out of a flowverse, and the release it is at.

    Attributes:
      verse: The flowverse.
      name: The flow, without the user it is listed under.
      version: The release.
      commit: The commit it was installed at.
      repo: Where it was fetched from.
      ref: The tag or branch it is, "" for none.
      subdir: The directory of its repository it is in, "" for the top.
      dependencies: The flows it needs, each to the range of releases it takes.
      skills: Each skill URL its roles name, to the skills fetched from it when installed.
      owner: The user it is listed under, "" for none.
      called: What it is offered under, which `install` and `uninstall` take.
    """

    verse: str
    name: str
    version: str
    commit: str
    repo: str
    ref: str
    subdir: str
    dependencies: dict[str, str] = field(default_factory=dict[str, str])
    skills: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    owner: str = ""
    called: str = ""

    @property
    def listed(self) -> str:
        """What its index calls it: `<flow>`, or `<user>/<flow>`."""
        return f"{self.owner}/{self.name}" if self.owner else self.name


class Update(NamedTuple):
    """A flow with a newer release in its index than the one installed.

    Attributes:
      installed: What is installed.
      version: The newest release after it.
    """

    installed: Installed
    version: str


class Flowverses:
    """Where flows come from, as this machine's daemon keeps them.

    Args:
      workspace: The workspace whose own flows are one of the places, or None for the
        directory being run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace

    def all(self) -> list[Verse]:
        """Every place there is, in the order their flows are offered.

        `official`, then each added one by name, then `local` and `user` -- the two places of
        your own, fetched from nowhere and always there.
        """
        with _session() as client:
            return [*client.flowverses.list().verses, *_own()]

    def nearest(self) -> list[Verse]:
        """The same places, in the order a flow's name is looked up in: yours first."""
        held = self.all()
        return [one for one in held if one.name in _MINE] + [
            one for one in held if one.name not in _MINE
        ]

    def find(self, name: str) -> Verse | None:
        """The place called this, or None for a name none answers to."""
        return next((one for one in self.all() if one.name == name), None)

    def add(self, url: str, name: str = "") -> Verse:
        """Clones an index and keeps it under a name, installing nothing.

        Args:
          url: A URL, a path, or `owner/repo` for one on GitHub.
          name: What to keep it under, "" for the repository's own name.

        Returns:
          The flowverse, fetched.

        Raises:
          Refused: If the name is taken, reserved or not a directory's, or the clone failed.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            before = {one.name for one in client.flowverses.list().verses}
            kept = client.flowverses.add(url, name or None)
        if name:
            return _named(kept.verses, name)
        # Named by the daemon after the repository: the one the list did not hold before.
        new = [one for one in kept.verses if one.name not in before]
        if len(new) != 1:
            raise Refused(f"{url} was added, but which flowverse it is cannot be told")
        return new[0]

    def fetch(self, name: str) -> Verse:
        """Fetches one's index again, or for the first time, discarding what was written in it.

        Raises:
          Refused: For an unknown name, `local` or `user`, or a fetch git refused.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            kept = client.flowverses.fetch(name)
        return _named(kept.verses, name)

    def remove(self, name: str) -> bool:
        """Takes one away, and every flow installed out of it.

        Returns:
          Whether there was one to take away.

        Raises:
          Refused: For `official`, `local` or `user`, or while an epic runs.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            before = {one.name for one in client.flowverses.list().verses}
            kept = client.flowverses.remove(name)
        return name in before and name not in {one.name for one in kept.verses}

    def holds(self, one: Verse) -> list[Flow]:
        """What one place holds to run: its installed flows, or the flows of `local` or `user`."""
        with _session() as client:
            offered = client.flows.list(_whole(self._workspace)).flows
        return [each for each in offered if each.whose == one.name]

    def index(self, name: str) -> Index:
        """Every release one place's index lists, as last fetched.

        Returns:
          Its releases, and the manifests that did not read with why; nothing for `local`,
          `user`, an index not fetched, or a name no place answers to.
        """
        with _session() as client:
            try:
                said = client.flowverses.get(name)
            except Refused as why:
                if why.code == _NOT_FOUND:
                    return Index(name)
                raise
        from pathlib import Path

        return Index(
            name,
            tuple(
                Release(
                    name=each.name,
                    version=each.version,
                    description=each.description,
                    repo=each.repo,
                    ref=each.ref,
                    commit=each.commit,
                    subdir=each.subdir,
                    license=each.license,
                    dependencies=dict(each.dependencies or {}),
                    owner=each.owner,
                )
                for one in said.flows
                for each in one.releases
            ),
            tuple(Skipped(Path(one.at), one.why) for one in said.skipped),
        )

    def install(self, flow: str, version: str = "") -> list[Installed]:
        """Installs one release of a flow and what it needs, switching one installed.

        Args:
          flow: The name it is offered under once installed.
          version: The release, or "" for the newest that is not a prerelease, else the
            newest prerelease.

        Returns:
          What is installed now of each flow the install came to, the one asked for last.

        Raises:
          Refused: For an unknown flowverse, flow or release, an unfetched index, a cycle, a
            range nothing satisfies or one of another flow broken, a failed fetch or copy, or
            while an epic runs.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            kept = client.flowverses.install(flow, version or None)
        return [_installed(one) for one in kept.touched]

    def uninstall(self, flow: str) -> bool:
        """Takes one installed flow away.

        Returns:
          Whether it was installed.

        Raises:
          Refused: If another installed flow needs it, it will not go, or an epic runs.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            before = {one.flow for one in client.flowverses.list().installed}
            kept = client.flowverses.uninstall(flow)
        return bool(before - {one.flow for one in kept.installed})

    def installed(self) -> list[Installed]:
        """Every flow installed out of an index, by flowverse then name."""
        with _session() as client:
            kept = client.flowverses.list()
        return [_installed(one) for one in kept.installed]

    def updates(self) -> list[Update]:
        """Every installed flow its index, as last fetched, lists a newer release of."""
        with _session() as client:
            kept = client.flowverses.list()
        return _updates(kept)

    def edited(self, one: Verse) -> bool:
        """Whether its clone holds what a fetch would discard; False for one not a clone."""
        if one.name in _MINE:
            return False
        with _session() as client:
            held = client.flowverses.list().verses
        return any(each.name == one.name and each.edited for each in held)

    def plain(self, url: str) -> str:
        """A URL with whatever was signed into it taken out, as it may be printed."""
        return _plain(url)

    def whence(self, one: Verse, nowhere: str = "-") -> str:
        """Where a place came from, as it may be shown to somebody.

        Args:
          one: The flowverse.
          nowhere: What to say for a directory with no readable origin.

        Returns:
          Its URL with anything secret taken out; `your own flows in .hmz/flows` for `local`,
          and `your own flows in <dir>` for `user`, a leading home written `~`.
        """
        if one.name == _LOCAL:
            return "your own flows in .hmz/flows"
        if one.name == _USER:
            from hmz import data

            return f"your own flows in {_tilded(data() / 'flows')}"
        return _plain(one.url) if one.url else nowhere


class Flows:
    """The flows on offer in a workspace, as this machine's daemon offers them.

    Args:
      workspace: The workspace whose own flows are offered with the rest, or None for the
        directory being run in.
    """

    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None:
        self._workspace = workspace
        self._verses = Flowverses(workspace)

    @property
    def verses(self) -> Flowverses:
        """Where the flows come from."""
        return self._verses

    def all(self) -> list[Flow]:
        """Every flow on offer, in offer order, by the name `-f` takes."""
        with _session() as client:
            return list(client.flows.list(_whole(self._workspace)).flows)

    def about(self, named: str) -> str:
        """The line a flow on offer says about itself, "" for one that says nothing or is none."""
        return next((one.about for one in self.all() if one.name == named), "")

    def declared(self, named: str) -> Declared:
        """What a flow on offer declares, and what the workspace last ran it with.

        Args:
          named: The flow, by the name it is offered under.

        Raises:
          Refused: 404, if it is not on offer here or will not load.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            return client.flows.get(named, _whole(self._workspace))

    def resumes(self, named: str) -> bool:
        """Whether a flow on offer says it can be picked up where the last epic left off.

        Raises:
          Refused: 404, if it is not on offer here or will not load.
          OSError: If the daemon cannot be reached.
        """
        return self.declared(named).resumable

    def fork(self, named: str) -> str:
        """Copies a flow into this project's own flows, whole: what it imports and its skills.

        Returns:
          The directory it was copied to, `.hmz/flows/<name>` of the workspace.

        Raises:
          Refused: If nothing of that name is a flow, there is a copy of it here already, or
            it could not be copied.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            return client.flows.fork(_whole(self._workspace), named).at

    def running(self) -> tuple[LiveCall, ...]:
        """Every flow call going in the daemon now, oldest first."""
        with _session() as client:
            going = client.flows.list(_whole(self._workspace)).running
        made: dict[int, LiveCall] = {}
        # Each made after the call that made it, which is fewer flows deep.
        for n in sorted(range(len(going)), key=lambda n: going[n].depth):
            one = going[n]
            made[n] = LiveCall(
                ref=one.ref,
                name=one.name,
                depth=one.depth,
                since=float(one.since),
                id=one.id,
                parent=None if one.parent is None else made.get(one.parent),
                task=one.task,
                resumable=one.resumable,
            )
        return tuple(made[n] for n in range(len(going)))


def _named(verses: tuple[Verse, ...], name: str) -> Verse:
    """The flowverse of a name among those the daemon answered.

    Raises:
      Refused: If it is not among them, as for one taken away meanwhile.
    """
    found = next((one for one in verses if one.name == name), None)
    if found is None:
        raise Refused(f"There is no flowverse {name}.", code=_NOT_FOUND)
    return found


def _own() -> tuple[Verse, ...]:
    """The two places of your own, as a flowverse like any other: fetched, fixed, from nowhere."""
    from hmz.sdk.families.flowverses import Verse

    return tuple(
        Verse(name, "", fetched=True, fixed=True, edited=False, installed=0)
        for name in _MINE
    )


def _installed(one: Any) -> Installed:
    """An installed flow, as the daemon lists it."""
    return Installed(
        verse=one.verse,
        name=one.name,
        version=one.version,
        commit=one.commit,
        repo=one.repo,
        ref=one.ref,
        subdir=one.subdir,
        dependencies=dict(one.dependencies),
        skills={url: list(names) for url, names in one.skills.items()},
        owner=one.owner,
        called=one.flow,
    )


def _updates(kept: Kept) -> list[Update]:
    """Every newer release the daemon lists, each with what is installed of its flow."""
    held = {one.flow: _installed(one) for one in kept.installed}
    return [Update(held[one.flow], one.to) for one in kept.updates if one.flow in held]


def _plain(url: str) -> str:
    """A URL with any user and password between `//` and `@` replaced."""
    return re.sub(r"(?<=//)[^/@]+@", "***@", url, count=1)


def _tilded(at: Path) -> str:
    """A path as a person writes it: under the home directory, from `~`."""
    from pathlib import Path

    home = Path("~").expanduser()
    if home.is_absolute() and at.is_relative_to(home) and at != home:
        return f"~/{at.relative_to(home).as_posix()}"
    return str(at)


#: One clause of a range, as python-semver reads it: an operator and a version.
_CLAUSE = re.compile(r"(<=|>=|==|!=|<|>)?(.+)\Z")


def _satisfies(version: semver.Version, spec: str) -> bool:
    """Whether a version is one a range of clauses joined by `,` takes, every clause holding.

    Raises:
      ValueError: If the range is not one.
    """
    import semver

    clauses: list[str] = []
    for part in spec.split(","):
        said = re.sub(r"\s+", "", part)
        found = _CLAUSE.match(said)
        if not said or found is None or not semver.Version.is_valid(found.group(2)):
            raise ValueError(f"{spec!r} is not a version range like >=0.1.0,<0.2.0")
        clauses.append(said if found.group(1) else f"=={said}")
    return all(version.match(clause) for clause in clauses)
