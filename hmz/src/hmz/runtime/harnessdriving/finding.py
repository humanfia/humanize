"""Where harness drivers are, and which one a name is.

Three places hold active drivers, each searched as :func:`manifest.scan` searches -- every directory
holding an `hmz.toml`, and every archive holding one, is an entry -- for entries of
`type = "harness-driver"`:

1. `user`: the user's, `harnessdrivers/` in Humanize's data directory, where
   `hmz harness-drivers install` puts one given by a path or a URL;
2. `flowverse`: those installed out of a flowverse, `flowverses/<verse>/harnessdrivers/` in the
   data directory;
3. `builtin`: Humanize's own, `harnessdrivers/builtin/` inside the package.

One id is answered by the nearest place in that order, and what a nearer one hides is kept
apart as shadowed. Within one place, the first entry of an id in the order searched is taken
and any later one skipped; so is one naming, as its id or an alias, a name a nearer or earlier
harness already answers to. An entry that cannot be read, is of another type, cannot be
unpacked or does not run on this Python is skipped too, with why.

Project manifests are listed separately as skipped. Nothing here imports a harness.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from hmz.runtime.envdriving.finding import (
    DIRECTORIES,
    Installed,
    Origin,
    package_root,
    record,
    verses,
)
from hmz.runtime.envdriving.finding import places as driver_places
from hmz.runtime.envdriving.finding import user as driver_user
from hmz.runtime.flowing.manifest import (
    FILE,
    HarnessDriver,
    ManifestError,
    Skipped,
    scan,
)

__all__ = [
    "Found",
    "Package",
    "builtin",
    "harnesses",
    "installed",
    "named",
    "places",
    "stamp",
    "user",
]


@dataclass(frozen=True, slots=True)
class Package:
    """One harness driver found.

    Attributes:
      id: What it is called by, the harness of `-a <role>=<id>/...`.
      origin: The place it was found in: `user`, `flowverse` or `builtin`.
      at: Its directory, or the archive holding it, where it was found.
      root: The directory holding its `hmz.toml`: `at`, or the archive unpacked.
      manifest: What its `hmz.toml` says.
      verse: The flowverse it was installed out of, "" for any other place.
      installed: What its record says it was installed from, or None for one that was put
        there by hand -- and for every `builtin`.
    """

    id: str
    origin: Origin
    at: Path
    root: Path
    manifest: HarnessDriver
    verse: str = ""
    installed: Installed | None = None


class Found(NamedTuple):
    """Every harness driver there is, and what could not be taken.

    Attributes:
      harnesses: The package each id is answered by, by id.
      shadowed: Every one a nearer place hides, nearest first.
      skipped: Every entry that could not be taken, with why.
    """

    harnesses: tuple[Package, ...] = ()
    shadowed: tuple[Package, ...] = ()
    skipped: tuple[Skipped, ...] = ()

    def find(self, name: str) -> Package | None:
        """The package a name is answered by, its id or one of its aliases, or None."""
        return next((one for one in self.harnesses if name in one.manifest.names), None)


def user() -> Path:
    """The user's harnesses, and where one given by a path or a URL is installed."""
    return driver_user("harness-driver")


def builtin() -> Path:
    """Humanize's own harness drivers, shipped in the package: one not there holds none."""
    return Path(__file__).parents[2] / "harnessdrivers" / "builtin"


def places() -> list[tuple[Origin, Path, str]]:
    """Every directory searched, nearest first, each with its place and flowverse."""
    return driver_places("harness-driver", builtin())


def stamp() -> tuple[object, ...]:
    """What changes whenever what :func:`harnesses` would find may have: cheap to take.

    Each place's path and when it was last written, and each entry in it with when its
    `hmz.toml` -- or the archive itself -- was: so a package put in, taken out or edited is a
    different stamp, while nothing is read.
    """
    said: list[object] = []
    for _, place, _ in places():
        try:
            children = sorted(place.iterdir())
            said.append((str(place), place.stat().st_mtime_ns))
        except OSError:
            said.append((str(place), None))
            continue
        for child in children:
            held = child / FILE if child.is_dir() else child
            try:
                said.append((child.name, held.stat().st_mtime_ns))
            except OSError:
                said.append((child.name, None))
    return tuple(said)


def harnesses() -> Found:
    """Every harness driver in every place, the one each id is answered by, and the skipped."""
    python = platform.python_version()
    chosen: dict[str, Package] = {}
    shadowed: list[Package] = []
    skipped: list[Skipped] = []
    for origin, place, verse in places():
        seen: dict[str, Path] = {}
        found, passed = scan(place, ("harness-driver",))
        skipped.extend(passed)
        for entry in found:
            said = entry.manifest
            if not isinstance(said, HarnessDriver):  # pragma: no cover -- scan only
                continue
            taken = next((one for one in said.names if one in seen), None)
            if taken is not None:
                skipped.append(
                    Skipped(
                        entry.at, f"{seen[taken]} is a harness called {taken} already"
                    )
                )
                continue
            if not said.runs_on(python):
                skipped.append(
                    Skipped(
                        entry.at,
                        f"{said.id} runs on Python {said.requires_python}, "
                        f"and Humanize runs on {python}",
                    )
                )
                continue
            try:
                root = package_root(entry.at, origin)
            except (ManifestError, OSError) as why:
                skipped.append(Skipped(entry.at, str(why)))
                continue
            one = Package(
                said.id,
                origin,
                entry.at,
                root,
                said,
                verse,
                None if origin == "builtin" else record(entry.at),
            )
            if said.id in chosen:
                seen.update(dict.fromkeys(said.names, entry.at))
                shadowed.append(one)
            elif clash := next(
                (
                    other.id
                    for other in chosen.values()
                    if set(other.manifest.names) & set(said.names)
                ),
                None,
            ):
                skipped.append(
                    Skipped(entry.at, f"a name of {said.id} is {clash}'s already")
                )
            else:
                # Only one taken claims its names: one skipped hides nothing.
                seen.update(dict.fromkeys(said.names, entry.at))
                chosen[said.id] = one
    return Found(
        tuple(sorted(chosen.values(), key=lambda one: one.id)),
        tuple(shadowed),
        tuple(skipped),
    )


def named(name: str) -> Package | None:
    """The package a name is answered by, or None for one no place holds."""
    return harnesses().find(name)


def installed(id_: str, verse: str = "") -> list[Path]:
    """Every directory an install put a harness of an id in, nearest first.

    The user's, then each flowverse's: found by its place and its record, whether or not the
    search takes what is there now -- one that no longer reads is still installed, and still
    to be removed.

    Args:
      id_: The harness.
      verse: The flowverse whose copy alone is wanted, or "" for every one.
    """
    found = [] if verse else [user() / id_]
    try:
        held = sorted(
            one / DIRECTORIES["harness-driver"] / id_
            for one in verses().iterdir()
            if one.is_dir()
            and not one.name.startswith(".")
            and (not verse or one.name == verse)
        )
    except OSError:
        held = []
    found.extend(held)
    return [at for at in found if (kept := record(at)) is not None and kept.id == id_]
