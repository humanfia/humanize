"""Where env drivers are, and which one an id is.

Three places hold active drivers, each searched as :func:`manifest.scan` searches -- every directory
holding an `hmz.toml`, and every archive holding one, is an entry -- for entries of
`type = "env-driver"`:

1. `user`: the user's, `envdrivers/` in Humanize's data directory, where `hmz driver env install`
   puts one given by a path or a URL;
2. `flowverse`: those installed out of a flowverse, `flowverses/<verse>/envdrivers/` in the data
   directory;
3. `builtin`: Humanize's own, a directory each beside this package's `_kit`.

One id is answered by the nearest place in that order, and what a nearer one hides is kept
apart as shadowed. Within one place, the first entry of an id in the order searched is taken
and any later one skipped. An entry that cannot be read, is of another type, cannot be
unpacked or does not run on this Python is skipped too, with why: one bad entry is no reason
the others cannot be used.

Project manifests are listed separately as skipped. Nothing here imports a driver.
"""

from __future__ import annotations

import json
import platform
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple, cast

from hmz.drivers._internal.checked import Checked
from hmz.drivers._internal.places import data, here
from hmz.drivers.manifest import (
    EnvDriver,
    HarnessDriver,
    ManifestError,
    Skipped,
    opened,
    own,
    scan,
)
from hmz.drivers.manifest import Found as Entry

__all__ = [
    "DIRECTORIES",
    "RECORD",
    "Driver",
    "Found",
    "Installed",
    "Origin",
    "builtin",
    "check_copy",
    "check_storage",
    "drivers",
    "installed",
    "named",
    "package_root",
    "places",
    "project",
    "record",
    "searched",
    "user",
    "verses",
]

type Origin = Literal["user", "flowverse", "builtin"]
type DriverType = Literal["env-driver", "harness-driver"]

#: The directory for each manifest type in a workspace, user data, a flowverse and the cache.
DIRECTORIES: dict[DriverType, str] = {
    "env-driver": "envdrivers",
    "harness-driver": "harnessdrivers",
}

#: What an installed driver's directory carries to say what it was installed from: hidden, as
#: an installed flow's is.
RECORD = ".installed.json"


@dataclass(frozen=True, slots=True)
class Installed:
    """What one installed driver's record says it was installed from.

    Attributes:
      id: The driver.
      verse: The flowverse it was installed out of, or "" for one given by a path or a URL.
      version: The version installed: a tag, a ref, or `current`.
      commit: The commit it was copied out of, or "" for what is no repository.
      url: Where it came from: a URL, a path, or the flowverse's URL.
      path: The directory it was copied out of, inside the repository or the flowverse.
    """

    id: str
    verse: str = ""
    version: str = "current"
    commit: str = ""
    url: str = ""
    path: str = ""


@dataclass(frozen=True, slots=True)
class Driver:
    """One env driver found.

    Attributes:
      id: What it is called by, the driver of `-e <id>@<runtime>/<path>`.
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
    manifest: EnvDriver
    verse: str = ""
    installed: Installed | None = None


class Found(NamedTuple):
    """Every driver there is, and what could not be taken.

    Attributes:
      drivers: The driver each id is answered by, by id.
      shadowed: Every one a nearer place hides, nearest first.
      skipped: Every entry that could not be taken, with why.
    """

    drivers: tuple[Driver, ...] = ()
    shadowed: tuple[Driver, ...] = ()
    skipped: tuple[Skipped, ...] = ()

    def find(self, id_: str) -> Driver | None:
        """The driver an id is answered by, or None."""
        return next((one for one in self.drivers if one.id == id_), None)


def user(kind: DriverType = "env-driver") -> Path:
    """The user's drivers, and where one given by a path or a URL is installed."""
    return data() / DIRECTORIES[kind]


def verses() -> Path:
    """Where the flowverses are kept: each one's installed drivers are in `envdrivers/`."""
    from hmz.drivers._internal.model.verses import KEPT

    return data() / KEPT


def builtin() -> Path:
    """Where Humanize's own drivers are, of either type: a directory not there holds none.

    Beside the `_kit` this package is in. Installed as a wheel it is in none, and has none.
    """
    kit = Path(__file__).parents[3]
    return kit.parent if kit.name == "_kit" else kit / "_kit"


def record(at: Path) -> Installed | None:
    """What an installed driver's directory says it is, or None where it says nothing readable."""
    try:
        held: object = json.loads((at / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(held, dict):
        return None
    said = Checked(cast("dict[str, Any]", held))
    installed = Installed(
        id=said.required("id"),
        verse=said.text("verse"),
        version=said.text("version", "current"),
        commit=said.text("commit"),
        url=said.text("url"),
        path=said.text("path"),
    )
    return None if said.wrong else installed


def places(kind: DriverType, shipped: Path) -> list[tuple[Origin, Path, str]]:
    """Every directory searched, nearest first, each with its place and flowverse."""
    places: list[tuple[Origin, Path, str]] = [("user", user(kind), "")]
    try:
        held = sorted(
            one
            for one in verses().iterdir()
            if one.is_dir() and not one.name.startswith(".")
        )
    except OSError:
        held = []
    places.extend(("flowverse", one / DIRECTORIES[kind], one.name) for one in held)
    places.append(("builtin", shipped, ""))
    return places


def project(kind: DriverType, name: str | None = None) -> list[Skipped]:
    """Describe project sources by manifest alone, optionally just those answering a name."""
    directory = here() / DIRECTORIES[kind]
    found, skipped = scan(directory.absolute(), (kind,))
    if name is not None:
        skipped = []
    for entry in found:
        said = entry.manifest
        if not isinstance(said, EnvDriver | HarnessDriver):
            continue
        names = said.names if isinstance(said, HarnessDriver) else (said.id,)
        if name is None or name in names:
            skipped.append(
                Skipped(
                    entry.at,
                    f"{said.id} runs only from an installed copy. Install or refresh it with "
                    f"hmz driver {kind.removesuffix('-driver')} install "
                    f"{shlex.quote(str(entry.at))}",
                )
            )
    return skipped


def check_storage(at: Path) -> None:
    """Require the path under the user data directory to be free of redirects."""
    base = data()
    if at.resolve() != base.resolve() / at.relative_to(base):
        raise ManifestError(f"{at} is reached through a symbolic link")


def check_copy(root: Path) -> None:
    """Reject links in staged copies and in drivers left by older installs."""

    def failed(error: OSError) -> None:
        raise error

    for folder, _, files in root.walk(on_error=failed):
        # Path.walk puts symlinked directories in files and never descends into them.
        for name in files:
            if (folder / name).is_symlink():
                raise ManifestError(f"driver contains a symbolic link: {folder / name}")


def package_root(at: Path, origin: Origin) -> Path:
    """Open an active driver only from its own storage, before it can claim a name."""
    if origin == "builtin":
        return opened(at)
    check_storage(at)
    root = opened(at)
    check_copy(root)
    return root


def searched(
    origin: Origin, place: Path, kind: DriverType
) -> tuple[list[Entry], list[Skipped]]:
    """The drivers of a type in a place, and what of it could not be taken."""
    return own(place, kind) if origin == "builtin" else scan(place, (kind,))


def drivers() -> Found:
    """Every driver in every place, the one each id is answered by, and what was skipped."""
    python = platform.python_version()
    chosen: dict[str, Driver] = {}
    shadowed: list[Driver] = []
    skipped: list[Skipped] = []
    for origin, place, verse in places("env-driver", builtin()):
        seen: dict[str, Path] = {}
        found, passed = searched(origin, place, "env-driver")
        skipped.extend(passed)
        for entry in found:
            said = entry.manifest
            if not isinstance(
                said, EnvDriver
            ):  # pragma: no cover -- scan takes only it
                continue
            if said.id in seen:
                skipped.append(
                    Skipped(
                        entry.at,
                        f"{seen[said.id]} is an env driver called {said.id} already",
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
            # Only one that can be used claims its id: one skipped hides nothing.
            seen[said.id] = entry.at
            one = Driver(
                said.id,
                origin,
                entry.at,
                root,
                said,
                verse,
                None if origin == "builtin" else record(entry.at),
            )
            if said.id in chosen:
                shadowed.append(one)
            else:
                chosen[said.id] = one
    return Found(
        tuple(sorted(chosen.values(), key=lambda one: one.id)),
        tuple(shadowed),
        tuple(skipped),
    )


def named(id_: str) -> Driver | None:
    """The driver an id is answered by, or None for one no place holds."""
    return drivers().find(id_)


def installed(id_: str, verse: str = "") -> list[Path]:
    """Every directory an install put a driver of an id in, nearest first.

    The user's, then each flowverse's: found by its place and its record, whether or not the
    search takes what is there now -- one that no longer reads, or no longer runs on this
    Python, is still installed, and still to be removed.

    Args:
      id_: The driver.
      verse: The flowverse whose copy alone is wanted, or "" for every one.
    """
    places = [] if verse else [user() / id_]
    try:
        held = sorted(
            one / DIRECTORIES["env-driver"] / id_
            for one in verses().iterdir()
            if one.is_dir()
            and not one.name.startswith(".")
            and (not verse or one.name == verse)
        )
    except OSError:
        held = []
    places.extend(held)
    return [at for at in places if (kept := record(at)) is not None and kept.id == id_]
