"""The env drivers there are, installing one and removing one (`envdrivers.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from . import Family

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["Driver", "EnvDrivers", "Installed", "Kept", "Shown", "Skipped"]


@dataclass(frozen=True)
class Installed:
    """What an installed driver's record says it was installed from."""

    version: str
    """A tag, a ref, or `current`."""
    commit: str = ""
    """The commit it was installed at, "" for what is no repository."""
    url: str = ""
    """Where it came from, with nothing signed into it."""
    path: str = ""
    """The directory of the repository or flowverse it was copied out of."""


@dataclass(frozen=True)
class Driver:
    """One env driver, as the daemon finds it."""

    id: str
    name: str
    description: str
    origin: str
    """`user`, `flowverse` or `builtin`: the place it is found in."""
    verse: str
    """The flowverse it was installed out of, "" for any other place."""
    at: str
    """Its directory, or the archive holding it, on the daemon's machine."""
    object: str
    """`<module>:<attr>`: what implements it."""
    env_mixins: tuple[str, ...]
    pool: str
    """`accelerated`, `compute` or `none`."""
    here_default: bool
    dependencies: tuple[str, ...]
    requires_python: str
    url: str
    """Where it is published, with nothing signed into it; "" for nowhere."""
    installed: Installed | None
    """What its record says, or None for one no install put there."""
    site: str
    """Where what it depends on is installed, "" for one that depends on nothing."""
    ready: bool
    """Whether what it depends on is installed."""


@dataclass(frozen=True)
class Skipped:
    """Something in a place drivers are found in that could not be taken, and why."""

    at: str
    why: str


@dataclass(frozen=True)
class Kept:
    """Every driver, and what the call that answered it did."""

    drivers: tuple[Driver, ...]
    shadowed: tuple[Driver, ...]
    """Every one a nearer place hides."""
    skipped: tuple[Skipped, ...]
    said: str
    """What was done, in the daemon's words; "" where the call only read."""
    answer: dict[str, Any]
    """Everything the daemon answered."""
    touched: Driver | None = None
    """What an install installed; None for any other call."""


@dataclass(frozen=True)
class Shown:
    """One driver, and the ones of its id a nearer place hides."""

    driver: Driver
    shadowed: tuple[Driver, ...]
    answer: dict[str, Any]
    """Everything the daemon answered."""


def driver(one: Mapping[str, Any]) -> Driver:
    """One driver, out of what the daemon answers of it."""
    kept: Mapping[str, Any] | None = one.get("installed")
    return Driver(
        one["id"],
        one.get("name") or one["id"],
        one.get("description") or "",
        one["origin"],
        one.get("verse") or "",
        one["at"],
        one["object"],
        tuple(one.get("env_mixins") or ()),
        one.get("pool") or "none",
        bool(one.get("here_default")),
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
        bool(one.get("ready")),
    )


def _kept(said: Mapping[str, Any]) -> Kept:
    touched = said.get("touched")
    return Kept(
        tuple(driver(one) for one in said["env_drivers"]),
        tuple(driver(one) for one in said["shadowed"]),
        tuple(Skipped(one["at"], one["why"]) for one in said["skipped"]),
        said.get("said", ""),
        dict(said),
        driver(touched) if touched else None,
    )


class EnvDrivers(Family):
    """The env drivers there are, installing one and removing one."""

    METHODS: ClassVar = (
        "envdrivers.list",
        "envdrivers.get",
        "envdrivers.install",
        "envdrivers.remove",
    )

    def list(self, workspace: str | None = None, *, wait: float | None = None) -> Kept:
        """Every driver, the ones a nearer place hides, and what was skipped.

        Args:
          workspace: The absolute workspace path whose `.hmz/envdrivers` sources are skipped.
            None for the home directory.
          wait: How many seconds an answer is waited for, None for as long as it takes.

        Raises:
          TimeoutError: If no answer came within `wait`.
        """
        return _kept(self._call("envdrivers.list", wait=wait, workspace=workspace))

    def get(self, id: str, workspace: str | None = None) -> Shown:  # noqa: A002 -- the method's
        """The driver an id is answered by.

        Raises:
          hmz.sdk.Refused: 404, if no place holds one of that id.
        """
        said = self._call("envdrivers.get", id=id, workspace=workspace)
        return Shown(
            driver(said),
            tuple(driver(one) for one in said.get("shadowed") or ()),
            dict(said),
        )

    def install(
        self,
        source: str,
        version: str | None = None,
        *,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Kept:
        """Installs a driver, and what it depends on, in place of one installed.

        Args:
          source: `@<flowverse>/<id>` for one a flowverse lists; else a directory or archive
            on the daemon's machine, as a whole path, `git+<url>[@<ref>][#<dir>]` or an
            archive's `https://` URL.
          version: For one a flowverse lists, the version; None for the default.
          workspace: The absolute workspace path whose `.hmz/envdrivers` sources are skipped.
          idem: The key this is done once under.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 with why it was not installed.
        """
        return _kept(
            self._call(
                "envdrivers.install",
                idem=idem,
                source=source,
                version=version,
                workspace=workspace,
            )
        )

    def remove(
        self,
        id: str,  # noqa: A002 -- the method's
        *,
        workspace: str | None = None,
        idem: str | None = None,
    ) -> Kept:
        """Removes an installed driver: the nearest copy, or `@<flowverse>/<id>`'s.

        Raises:
          hmz.sdk.Refused: 409 while an epic is running; 400 for one not installed but there.
        """
        return _kept(
            self._call("envdrivers.remove", idem=idem, id=id, workspace=workspace)
        )
