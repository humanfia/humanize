"""The harness drivers there are, installing one and removing one (`harnessdrivers.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from . import Family

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "HarnessDriverPackage",
    "HarnessDriverShown",
    "HarnessDrivers",
    "HarnessDriversKept",
    "Installed",
    "Skipped",
    "package",
]


@dataclass(frozen=True)
class Installed:
    """What an installed harness driver package's record says it was installed from."""

    version: str
    """A tag, a ref, or `current`."""
    commit: str = ""
    """The commit it was installed at, "" for what is no repository."""
    url: str = ""
    """Where it came from, with nothing signed into it."""
    path: str = ""
    """The directory of the repository it was copied out of."""


@dataclass(frozen=True)
class HarnessDriverPackage:
    """One harness driver, as the daemon finds it: a package, or one of Humanize's own."""

    id: str
    name: str
    """The product it drives: `Claude Code`."""
    description: str
    origin: str
    """`local`, `user`, `flowverse`, `builtin` or `legacy`: the place it is found in."""
    verse: str
    at: str
    """Its directory, or the archive holding it, on the daemon's machine; "" for `legacy`."""
    object: str
    """`<module>:<attr>`: what implements it; "" for `legacy`."""
    aliases: tuple[str, ...]
    """Every other name `-a` may call it by."""
    agent_mixins: tuple[str, ...]
    reflective: tuple[str, ...]
    environment: bool
    dependencies: tuple[str, ...]
    requires_python: str
    url: str
    installed: Installed | None
    site: str
    ready: bool
    loads: bool
    """Whether its object imports and is a harness driver."""
    error: str
    """Why it does not load, "" where it does."""


@dataclass(frozen=True)
class Skipped:
    """Something in a place harness drivers are found in that could not be taken, and why."""

    at: str
    why: str


@dataclass(frozen=True)
class HarnessDriversKept:
    """Every harness driver, and what the call that answered it did."""

    harness_drivers: tuple[HarnessDriverPackage, ...]
    shadowed: tuple[HarnessDriverPackage, ...]
    """Every package a nearer place hides."""
    skipped: tuple[Skipped, ...]
    said: str
    """What was done, in the daemon's words; "" where the call only read."""
    answer: dict[str, Any]
    """Everything the daemon answered."""
    touched: HarnessDriverPackage | None = None
    """What an install installed; None for any other call."""


@dataclass(frozen=True)
class HarnessDriverShown:
    """One harness driver, and the packages of its id a nearer place hides."""

    driver: HarnessDriverPackage
    shadowed: tuple[HarnessDriverPackage, ...]
    answer: dict[str, Any]
    """Everything the daemon answered."""


def package(one: Mapping[str, Any]) -> HarnessDriverPackage:
    """One harness driver, out of what the daemon answers of it."""
    kept: Mapping[str, Any] | None = one.get("installed")
    return HarnessDriverPackage(
        one["id"],
        one.get("name") or one["id"],
        one.get("description") or "",
        one["origin"],
        one.get("verse") or "",
        one.get("at") or "",
        one.get("object") or "",
        tuple(one.get("aliases") or ()),
        tuple(one.get("agent_mixins") or ()),
        tuple(one.get("reflective") or ()),
        bool(one.get("environment", True)),
        tuple(one.get("dependencies") or ()),
        one.get("requires_python") or "",
        one.get("url") or "",
        None
        if kept is None
        else Installed(
            kept["version"],
            kept.get("commit") or "",
            kept.get("url") or "",
            kept.get("path") or "",
        ),
        one.get("site") or "",
        bool(one.get("ready", True)),
        bool(one.get("loads", True)),
        one.get("error") or "",
    )


def _kept(said: Mapping[str, Any]) -> HarnessDriversKept:
    touched = said.get("touched")
    return HarnessDriversKept(
        tuple(package(one) for one in said["harness_drivers"]),
        tuple(package(one) for one in said["shadowed"]),
        tuple(Skipped(one["at"], one["why"]) for one in said["skipped"]),
        said.get("said", ""),
        dict(said),
        package(touched) if touched else None,
    )


class HarnessDrivers(Family):
    """The harness drivers there are, installing one and removing one."""

    METHODS: ClassVar = (
        "harnessdrivers.list",
        "harnessdrivers.get",
        "harnessdrivers.install",
        "harnessdrivers.remove",
    )

    def list(self, workspace: str | None = None) -> HarnessDriversKept:
        """Every harness driver, the packages a nearer place hides, and what was skipped.

        Args:
          workspace: A workspace, as a whole path, whose `.hmz/harnessdrivers` counts too;
            None for the home directory's.
        """
        return _kept(self._call("harnessdrivers.list", workspace=workspace))

    def get(self, id: str, workspace: str | None = None) -> HarnessDriverShown:  # noqa: A002 -- the method's
        """The harness driver a name is answered by.

        Raises:
          hmz.sdk.Refused: 404, if no driver answers that name.
        """
        said = self._call("harnessdrivers.get", id=id, workspace=workspace)
        return HarnessDriverShown(
            package(said),
            tuple(package(one) for one in said.get("shadowed") or ()),
            dict(said),
        )

    def install(
        self,
        source: str,
        *,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> HarnessDriversKept:
        """Installs a harness driver package, and what it depends on, over one installed.

        Args:
          source: A directory or archive on the daemon's machine, as a whole path,
            `git+<url>[@<ref>][#<dir>]` or an archive's `https://` URL.
          workspace: A workspace, as a whole path, whose `.hmz/harnessdrivers` counts too.
          idem: The key this is done once under.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 with why it was not installed.
        """
        return _kept(
            self._call(
                "harnessdrivers.install", idem=idem, source=source, workspace=workspace
            )
        )

    def remove(
        self,
        id: str,  # noqa: A002 -- the method's
        *,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> HarnessDriversKept:
        """Removes the user's installed copy of a harness driver package.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 for one not installed but there.
        """
        return _kept(
            self._call("harnessdrivers.remove", idem=idem, id=id, workspace=workspace)
        )
