"""The flows on offer, and the flowverses they come from, as a program of the SDK asks for them.

What :class:`hmz.runtime.Flows` and :class:`hmz.runtime.Flowverses` answer in the process that
asks, asked here of this machine's daemon instead: every flow on offer, what one declares, a
copy of one, the flows running, and the flowverses -- what each lists, what is installed out of
it, adding, fetching and removing one and installing and uninstalling a flow. Each call
is one session with the daemon, opened for it and closed after: nothing is read from or written
into Humanize's own directories by this process, which is the daemon's to do.

The records answered are what the daemon says, typed: a flowverse's directory, or an installed
flow's, is a place on the daemon's machine and is not among them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from hmz.sdk._internal.model import Refused
from hmz.sdk._internal.model.verses import (
    FLOWS,
    LOCAL,
    MINE,
    USER,
    lookup_order,
    plain,
    tilded,
)

if TYPE_CHECKING:
    import os
    from pathlib import Path

    from hmz.sdk.client import Client
    from hmz.sdk.families.flows import Declared, Flow
    from hmz.sdk.families.flowverses import Kept, Verse

__all__ = [
    "Entry",
    "Flows",
    "Flowverses",
    "Index",
    "Installed",
    "Listed",
    "LiveCall",
    "Skipped",
    "Update",
    "Version",
]

#: The code a daemon answers a flowverse it has none of with.
_NOT_FOUND = 404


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
class Version:
    """One version of a flow a flowverse lists.

    Attributes:
      version: A tag, the ref a ref to a flow names, or `current` for what a flowverse holds.
      semver: Whether it is `v<semver>` or `<id>-v<semver>`: in order, installed by default
        and offered as an update.
      prerelease: Whether it is such a version that says it is not ready.
      ref: The git ref it is, "" for none.
      commit: The commit it is at, "" where that is not known.
    """

    version: str
    semver: bool
    prerelease: bool
    ref: str = ""
    commit: str = ""


@dataclass(frozen=True, slots=True)
class Entry:
    """One entry point of a flow, as its `hmz.toml` declares it.

    Attributes:
      key: What it is called by after the flow's id, `<id>:<key>`.
      name: What it is shown as, "" where the `hmz.toml` says nothing.
      description: One line about it, "" where the `hmz.toml` says nothing.
    """

    key: str
    name: str = ""
    description: str = ""


@dataclass(frozen=True, slots=True)
class Listed:
    """One flow a flowverse lists.

    Attributes:
      id: What it is listed, installed and run as.
      kind: `flow` for one the flowverse holds, `ref` for one it points at.
      name: What it is shown as.
      description: One line about it.
      url: Where it is: the ref's URL, or the flowverse's, with nothing signed in.
      path: The directory of the flowverse it is in; "" for a ref to a flow.
      versions: Every version: the ones in order newest first, then the rest.
      chosen: The version installed when none is named, "" where one has to be.
      entries: Its entry points, by key; none for a ref to a flow whose default version is not
        on the daemon's machine yet.
    """

    id: str
    kind: str
    name: str
    description: str
    url: str
    path: str
    versions: tuple[Version, ...]
    chosen: str = ""
    entries: tuple[Entry, ...] = ()

    def version(self, said: str) -> Version | None:
        """The version called this, or None."""
        return next((one for one in self.versions if one.version == said), None)

    def default(self) -> Version | None:
        """The version installed when none is named, or None where one has to be."""
        return self.version(self.chosen) if self.chosen else None


class Skipped(NamedTuple):
    """Something a flowverse could not list, and why.

    Attributes:
      at: Its `hmz.toml`'s directory or archive, on the daemon's machine.
      why: What was wrong with it, in a line.
    """

    at: Path
    why: str


class Index(NamedTuple):
    """Everything one flowverse lists, as it was last fetched, and what it could not.

    Attributes:
      verse: The flowverse.
      flows: Every flow it lists, by id.
      skipped: Every entry and version that could not be listed, with why.
      error: Why it lists nothing at all, or "".
    """

    verse: str
    flows: tuple[Listed, ...] = ()
    skipped: tuple[Skipped, ...] = ()
    error: str = ""

    def find(self, flow: str) -> Listed | None:
        """The flow of this id, or None."""
        return next((one for one in self.flows if one.id == flow), None)


@dataclass(frozen=True, slots=True)
class Installed:
    """One flow installed out of a flowverse, and the version it is at.

    Attributes:
      verse: The flowverse.
      id: The flow.
      version: The version: a tag, a ref, or `current`.
      commit: The commit it was installed at, "" for what is no repository.
      url: Where it came from, with nothing signed in.
      path: The directory of the repository or flowverse it was copied out of.
      skills: Each skill URL its roles name, to the skills fetched from it when installed.
      called: What it is offered under, which `install` and `uninstall` take.
    """

    verse: str
    id: str
    version: str
    commit: str = ""
    url: str = ""
    path: str = ""
    skills: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    called: str = ""


class Update(NamedTuple):
    """A flow with a newer version in order than the one installed.

    Attributes:
      installed: What is installed.
      version: The newest version after it.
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

    def _where(self) -> str:
        """The workspace, as the daemon takes one: its refs name flowverses too."""
        return _whole(self._workspace)

    def all(self) -> list[Verse]:
        """Every place there is, in the order their flows are offered.

        `official` comes first, followed by flowverses named by a ref, then those
        without a ref. Each group is sorted by flowverse name. The two places for
        your own flows, `local` and `user`, come last.
        """
        with _session() as client:
            return [*client.flowverses.list(self._where()).verses, *_own()]

    def nearest(self) -> list[Verse]:
        """The places a bare name searches, in lookup order."""
        return lookup_order({one.name: one for one in self.all()})

    def find(self, name: str) -> Verse | None:
        """The place called this, or None for a name none answers to."""
        return next((one for one in self.all() if one.name == name), None)

    def add(self, url: str, name: str = "") -> Verse:
        """Names a flowverse with a ref to a flowverse in the daemon's user flows, and fetches it.

        Args:
          url: `git+<url>[@<ref>][#<dir>]`, an archive's `https://` URL, or an absolute path
            to a directory or an archive on the daemon's machine.
          name: What to keep it under, "" for the name its URL ends in.

        Returns:
          The flowverse, fetched.

        Raises:
          Refused: If the URL is none of those, the name is taken, reserved or not a
            directory's, the fetch failed, or what is there is no flowverse.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            before = {one.name for one in client.flowverses.list(self._where()).verses}
            kept = client.flowverses.add(url, name or None, workspace=self._where())
        if name:
            return _named(kept.verses, name)
        # Named by the daemon after the repository: the one the list did not hold before.
        new = [one for one in kept.verses if one.name not in before]
        if len(new) != 1:
            raise Refused(f"{url} was added, but which flowverse it is cannot be told")
        return new[0]

    def fetch(self, name: str) -> Verse:
        """Fetches one again, or for the first time, discarding what was written in its clone.

        Raises:
          Refused: For an unknown name, `local` or `user`, or a fetch git refused.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            kept = client.flowverses.fetch(name, workspace=self._where())
        return _named(kept.verses, name)

    def remove(self, name: str) -> bool:
        """Takes one away: the ref naming it, what was fetched, every flow installed out of it.

        Returns:
          Whether there was one to take away.

        Raises:
          Refused: For `official`, `local` or `user`, or while an epic runs.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            before = {one.name for one in client.flowverses.list(self._where()).verses}
            kept = client.flowverses.remove(name, workspace=self._where())
        return name in before and name not in {one.name for one in kept.verses}

    def holds(self, one: Verse) -> list[Flow]:
        """What one place holds to run: its installed flows, or the flows of `local` or `user`."""
        with _session() as client:
            offered = client.flows.list(_whole(self._workspace)).flows
        return [each for each in offered if each.whose == one.name]

    def index(self, name: str) -> Index:
        """Every flow one place lists, with every version, as last fetched.

        Returns:
          Its flows, what could not be listed with why, and why it lists nothing where that
          is so; nothing for `local`, `user`, one not fetched, or a name no place answers to.
        """
        with _session() as client:
            try:
                said = client.flowverses.get(name, self._where())
            except Refused as why:
                if why.code == _NOT_FOUND:
                    return Index(name)
                raise
        from pathlib import Path

        return Index(
            name,
            tuple(
                Listed(
                    id=one.id,
                    kind=one.kind,
                    name=one.name,
                    description=one.description,
                    url=one.url,
                    path=one.path,
                    versions=tuple(
                        Version(
                            version=each.version,
                            semver=each.semver,
                            prerelease=each.prerelease,
                            ref=each.ref,
                            commit=each.commit,
                        )
                        for each in one.versions
                    ),
                    chosen=one.default,
                    entries=tuple(
                        Entry(each.key, each.name, each.description)
                        for each in one.entries
                    ),
                )
                for one in said.flows
            ),
            tuple(Skipped(Path(one.at), one.why) for one in said.skipped),
            said.error,
        )

    def skipped(self) -> list[Skipped]:
        """Every ref to a flowverse of yours or the workspace's passed over: a name taken."""
        from pathlib import Path

        with _session() as client:
            kept = client.flowverses.list(self._where())
        return [Skipped(Path(one.at), one.why) for one in kept.skipped]

    def install(self, flow: str, version: str = "") -> list[Installed]:
        """Installs one version of a flow, switching one installed.

        Args:
          flow: The name it is offered under once installed.
          version: The version, or "" for the newest `v<semver>` that is not a prerelease,
            else the newest prerelease.

        Returns:
          What is installed now: the one flow.

        Raises:
          Refused: For an unknown flowverse, flow or version, one not fetched, a version
            holding no flow of that id, a failed fetch or copy, or while an epic runs.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            kept = client.flowverses.install(
                flow, version or None, workspace=self._where()
            )
        return [_installed(one) for one in kept.touched]

    def uninstall(self, flow: str) -> bool:
        """Takes one installed flow away.

        Returns:
          Whether it was installed.

        Raises:
          Refused: If it will not go, or an epic runs.
          OSError: If the daemon cannot be reached.
        """
        with _session() as client:
            before = {
                one.flow for one in client.flowverses.list(self._where()).installed
            }
            kept = client.flowverses.uninstall(flow, workspace=self._where())
        return bool(before - {one.flow for one in kept.installed})

    def installed(self) -> list[Installed]:
        """Every flow installed out of a flowverse, by flowverse then id."""
        with _session() as client:
            kept = client.flowverses.list(self._where())
        return [_installed(one) for one in kept.installed]

    def updates(self) -> list[Update]:
        """Every installed flow its flowverse, as last fetched, lists a newer version of."""
        with _session() as client:
            kept = client.flowverses.list(self._where())
        return _updates(kept)

    def edited(self, one: Verse) -> bool:
        """Whether its clone holds what a fetch would discard; False for one not a clone."""
        if one.name in MINE:
            return False
        with _session() as client:
            held = client.flowverses.list(self._where()).verses
        return any(each.name == one.name and each.edited for each in held)

    def plain(self, url: str) -> str:
        """A URL with whatever was signed into it taken out, as it may be printed."""
        return plain(url)

    def whence(self, one: Verse, nowhere: str = "-") -> str:
        """Where a place came from, as it may be shown to somebody.

        Args:
          one: The flowverse.
          nowhere: What to say for a directory with no readable origin.

        Returns:
          Its URL with anything secret taken out; `your own flows in .hmz/flows` for `local`,
          and `your own flows in <dir>` for `user`, a leading home written `~`.
        """
        if one.name == LOCAL:
            return "your own flows in .hmz/flows"
        if one.name == USER:
            from pathlib import Path

            from hmz.sdk._internal.places import data

            home = Path("~").expanduser()
            return f"your own flows in {tilded(data() / FLOWS, home)}"
        return plain(one.url) if one.url else nowhere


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
          The copy's directory in the workspace, or in the user's flows for a former home.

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
        for name in MINE
    )


def _installed(one: Any) -> Installed:
    """An installed flow, as the daemon lists it."""
    return Installed(
        verse=one.verse,
        id=one.id,
        version=one.version,
        commit=one.commit,
        url=one.url,
        path=one.path,
        skills={url: list(names) for url, names in one.skills.items()},
        called=one.flow,
    )


def _updates(kept: Kept) -> list[Update]:
    """Every newer release the daemon lists, each with what is installed of its flow."""
    held = {one.flow: _installed(one) for one in kept.installed}
    return [Update(held[one.flow], one.to) for one in kept.updates if one.flow in held]
