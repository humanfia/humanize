"""The flowverses flows are installed from, and what is installed (`flowverses.*`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from . import Family

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "Entry",
    "Flowverses",
    "Index",
    "Installed",
    "Kept",
    "Listed",
    "Skipped",
    "Update",
    "Verse",
    "Version",
]


@dataclass(frozen=True)
class Verse:
    """One flowverse flows are installed out of."""

    name: str
    url: str
    """Where it is, with nothing signed into it; "" for one nothing names any more."""
    fetched: bool
    fixed: bool
    """Whether it is one that cannot be removed."""
    edited: bool
    """Whether something is written into its clone, which fetching resets."""
    installed: int
    """How many flows are installed out of it."""
    error: str = ""
    """Why it lists nothing, "" for nothing wrong."""
    source: str = ""
    """`git`, `archive` or `local`; "" for one nothing names any more."""
    origin: str = ""
    """`builtin` for `official`, `workspace` for one the workspace's `.hmz/flows` names,
    `user` for any other."""


@dataclass(frozen=True)
class Installed:
    """One flow installed out of a flowverse."""

    flow: str
    """What it is started by, and what `install` and `uninstall` take."""
    verse: str
    id: str
    version: str
    """A tag, a ref, or `current`."""
    commit: str = ""
    """The commit it was installed at, "" for what is no repository."""
    url: str = ""
    """Where it came from, with nothing signed into it."""
    path: str = ""
    """The directory of the repository or flowverse it was copied out of."""
    skills: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    """Each skill URL its roles name, to the skills fetched from it when it was installed."""


@dataclass(frozen=True)
class Update:
    """A newer version of an installed flow."""

    flow: str
    was: str
    """The version installed: the answer's `from`."""
    to: str
    """The newest version in order there is."""


@dataclass(frozen=True)
class Kept:
    """Every flowverse and installed flow, and what the call that answered it did."""

    verses: tuple[Verse, ...]
    installed: tuple[Installed, ...]
    updates: tuple[Update, ...]
    said: str
    """What was done, in the daemon's words; "" where the call only read."""
    answer: dict[str, Any]
    """Everything the daemon answered."""
    touched: tuple[Installed, ...] = ()
    """What an install installed; nothing for any other call."""
    skipped: tuple[Skipped, ...] = ()
    """Every ref to a flowverse passed over, a name taken, with why."""


@dataclass(frozen=True)
class Version:
    """One version of a flow a flowverse lists."""

    version: str
    """A tag, the ref a ref to a flow names, or `current`."""
    semver: bool
    """Whether it is `v<semver>` or `<id>-v<semver>`: in order, and offered as an update."""
    prerelease: bool
    ref: str = ""
    """The git ref it is, "" for none."""
    commit: str = ""
    """The commit it is at, "" where that is not known."""


@dataclass(frozen=True)
class Entry:
    """One entry point of a flow, as its `hmz.toml` declares it."""

    key: str
    name: str = ""
    """"" where the `hmz.toml` declares none."""
    description: str = ""


@dataclass(frozen=True)
class Listed:
    """One flow a flowverse lists."""

    id: str
    flow: str
    """What it is offered under once installed, as `install` takes it."""
    kind: str
    """`flow` for one the flowverse holds, `ref` for one it points at."""
    name: str
    description: str
    url: str
    """Where it is: the ref's URL, or the flowverse's."""
    path: str
    """The directory of the flowverse it is in; "" for a ref to a flow."""
    installed: str
    """The version installed, "" for none."""
    default: str
    """The version installed when none is named, "" where one has to be."""
    versions: tuple[Version, ...]
    """Every version: the ones in order newest first, then the rest."""
    entries: tuple[Entry, ...] = ()
    """Its entry points by key; none for a ref to a flow whose default version is not on the
    daemon's machine yet."""


@dataclass(frozen=True)
class Skipped:
    """Something in a flowverse that could not be listed, and why."""

    at: str
    why: str


@dataclass(frozen=True)
class Index:
    """One flowverse, and everything it lists."""

    name: str
    url: str
    fetched: bool
    fixed: bool
    edited: bool
    error: str
    """Why it lists nothing, "" for nothing wrong."""
    flows: tuple[Listed, ...]
    skipped: tuple[Skipped, ...]
    answer: dict[str, Any]
    """Everything the daemon answered."""
    source: str = ""
    """`git`, `archive` or `local`; "" for one nothing names any more."""
    origin: str = ""
    """`builtin`, `workspace` or `user`."""


def _installed(one: Mapping[str, Any]) -> Installed:
    return Installed(
        one["flow"],
        one["verse"],
        one["id"],
        one["version"],
        one.get("commit") or "",
        one.get("url") or "",
        one.get("path") or "",
        {
            str(url): [str(each) for each in names]
            for url, names in dict[str, Any](one.get("skills") or {}).items()
        },
    )


def _kept(said: Mapping[str, Any]) -> Kept:
    return Kept(
        tuple(
            Verse(
                one["name"],
                one["url"],
                bool(one["fetched"]),
                bool(one["fixed"]),
                bool(one["edited"]),
                int(one["installed"]),
                one.get("error") or "",
                one.get("source") or "",
                one.get("origin") or "",
            )
            for one in said["verses"]
        ),
        tuple(_installed(one) for one in said["installed"]),
        tuple(Update(one["flow"], one["from"], one["to"]) for one in said["updates"]),
        said.get("said", ""),
        dict(said),
        tuple(_installed(one) for one in said.get("touched") or ()),
        tuple(Skipped(one["at"], one["why"]) for one in said.get("skipped") or ()),
    )


class Flowverses(Family):
    """The flowverses flows are installed from, and what is installed."""

    METHODS: ClassVar = (
        "flowverses.list",
        "flowverses.get",
        "flowverses.add",
        "flowverses.fetch",
        "flowverses.remove",
        "flowverses.install",
        "flowverses.uninstall",
    )

    def list(self, workspace: str | None = None) -> Kept:
        """Every flowverse, every flow installed out of one, and the newer versions.

        Args:
          workspace: A workspace, as a whole path, whose `.hmz/flows` refs to flowverses name
            flowverses too; None for the machine's alone.
        """
        return _kept(self._call("flowverses.list", workspace=workspace))

    def get(self, name: str, workspace: str | None = None) -> Index:
        """One flowverse: the flows it lists, each with every version.

        Raises:
          hmz.sdk.Refused: 404, if there is no such flowverse.
        """
        said = self._call("flowverses.get", name=name, workspace=workspace)
        return Index(
            said["name"],
            said["url"],
            bool(said["fetched"]),
            bool(said["fixed"]),
            bool(said["edited"]),
            said.get("error") or "",
            tuple(
                Listed(
                    one["id"],
                    one["flow"],
                    one["kind"],
                    one.get("name") or one["id"],
                    one.get("description") or "",
                    one.get("url") or "",
                    one.get("path") or "",
                    one["installed"],
                    one.get("default") or "",
                    tuple(
                        Version(
                            each["version"],
                            bool(each["semver"]),
                            bool(each["prerelease"]),
                            each.get("ref") or "",
                            each.get("commit") or "",
                        )
                        for each in one["versions"]
                    ),
                    tuple(
                        Entry(
                            each["key"],
                            each.get("name") or "",
                            each.get("description") or "",
                        )
                        for each in one.get("entries") or ()
                    ),
                )
                for one in said["flows"]
            ),
            tuple(Skipped(one["at"], one["why"]) for one in said["skipped"]),
            dict(said),
            said.get("source") or "",
            said.get("origin") or "",
        )

    def add(
        self,
        url: str,
        name: str | None = None,
        *,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Kept:
        """Adds a flowverse: a ref to a flowverse in the daemon's user flows, fetched.

        Args:
          url: Where it is: `git+<url>[@<ref>][#<dir>]`, an archive's `https://` URL, or an
            absolute path to a directory or archive on the daemon's machine.
          name: What it is kept as, None for the name its URL ends in.
          workspace: A workspace, as a whole path, whose refs to flowverses count too.
          idem: The key this is done once under.

        Raises:
          hmz.sdk.Refused: 400, with why it was not added.
        """
        return _kept(
            self._call(
                "flowverses.add", idem=idem, url=url, name=name, workspace=workspace
            )
        )

    def fetch(
        self, name: str, *, workspace: str | None = None, idem: str | None = None
    ) -> Kept:
        """Fetches a flowverse again, resetting anything written into its clone.

        Raises:
          hmz.sdk.Refused: 400, with why it was not fetched.
        """
        return _kept(
            self._call("flowverses.fetch", idem=idem, name=name, workspace=workspace)
        )

    def remove(
        self, name: str, *, workspace: str | None = None, idem: str | None = None
    ) -> Kept:
        """Removes a flowverse, and every flow installed out of it.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 with why it was not removed.
        """
        return _kept(
            self._call("flowverses.remove", idem=idem, name=name, workspace=workspace)
        )

    def install(
        self,
        flow: str,
        version: str | None = None,
        *,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Kept:
        """Installs a version of a flow, in place of the one installed where there is one.

        Args:
          flow: The flow, as `Listed.flow` names it: bare for the official flowverse's,
            `@<flowverse>/<id>` for another's.
          version: The version, None for the default: the newest `v<semver>` that is not a
            prerelease.
          workspace: A workspace, as a whole path, whose refs to flowverses count too.
          idem: The key this is done once under.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 with why it was not installed.
        """
        return _kept(
            self._call(
                "flowverses.install",
                idem=idem,
                flow=flow,
                version=version,
                workspace=workspace,
            )
        )

    def uninstall(
        self, flow: str, *, workspace: str | None = None, idem: str | None = None
    ) -> Kept:
        """Uninstalls a flow.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 with why it was not.
        """
        return _kept(
            self._call(
                "flowverses.uninstall", idem=idem, flow=flow, workspace=workspace
            )
        )
