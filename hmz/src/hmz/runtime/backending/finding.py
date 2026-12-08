"""Where env backends are, and which one an id is.

Four places hold them, each searched as :func:`manifest.scan` searches -- every directory
holding an `hmz.toml`, and every archive holding one, is an entry -- for entries of
`type = "env-backend"`:

1. `local`: this project's, `.hmz/backends/` in the workspace;
2. `user`: the user's, `backends/` in Humanize's data directory, where `hmz backends install`
   puts one given by a path or a URL;
3. `flowverse`: those installed out of a flowverse, `flowverses/<verse>/backends/` in the data
   directory;
4. `builtin`: Humanize's own, `envbackends/builtin/` inside the package.

One id is answered by the nearest place in that order, and what a nearer one hides is kept
apart as shadowed. Within one place, the first entry of an id in the order searched is taken
and any later one skipped. An entry that cannot be read, is of another type, cannot be
unpacked or does not run on this Python is skipped too, with why: one bad entry is no reason
the others cannot be used.

Nothing here imports a backend, and nothing but unpacking an archive writes anything.
"""

from __future__ import annotations

import json
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict

from hmz import data, here
from hmz.runtime.flowing.manifest import (
    EnvBackend,
    ManifestError,
    Skipped,
    opened,
    scan,
)

__all__ = [
    "ORIGINS",
    "RECORD",
    "Backend",
    "Found",
    "Installed",
    "backends",
    "builtin",
    "installed",
    "local",
    "named",
    "record",
    "user",
    "verses",
]

#: Every place a backend is found in, nearest first: the one an id is answered by.
ORIGINS = ("local", "user", "flowverse", "builtin")

type Origin = Literal["local", "user", "flowverse", "builtin"]

#: What an installed backend's directory carries to say what it was installed from: hidden, as
#: an installed flow's is.
RECORD = ".installed.json"


class Installed(BaseModel):
    """What one installed backend's record says it was installed from.

    Attributes:
      id: The backend.
      verse: The flowverse it was installed out of, or "" for one given by a path or a URL.
      version: The version installed: a tag, a ref, or `current`.
      commit: The commit it was copied out of, or "" for what is no repository.
      url: Where it came from: a URL, a path, or the flowverse's URL.
      path: The directory it was copied out of, inside the repository or the flowverse.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str
    verse: str = ""
    version: str = "current"
    commit: str = ""
    url: str = ""
    path: str = ""


@dataclass(frozen=True, slots=True)
class Backend:
    """One env backend found.

    Attributes:
      id: What it is called by, the backend of `-e <id>@<runtime>/<path>`.
      origin: The place it was found in: `local`, `user`, `flowverse` or `builtin`.
      at: Its directory, or the archive holding it, where it was found.
      root: The directory holding its `hmz.toml`: `at`, or the archive unpacked.
      manifest: What its `hmz.toml` says.
      verse: The flowverse it was installed out of, "" for any other place.
      installed: What its record says it was installed from, or None for one that was put
        there by hand -- and for every one of `local` and `builtin`.
    """

    id: str
    origin: Origin
    at: Path
    root: Path
    manifest: EnvBackend
    verse: str = ""
    installed: Installed | None = None


class Found(NamedTuple):
    """Every backend there is, and what could not be taken.

    Attributes:
      backends: The backend each id is answered by, by id.
      shadowed: Every one a nearer place hides, nearest first.
      skipped: Every entry that could not be taken, with why.
    """

    backends: tuple[Backend, ...] = ()
    shadowed: tuple[Backend, ...] = ()
    skipped: tuple[Skipped, ...] = ()

    def find(self, id_: str) -> Backend | None:
        """The backend an id is answered by, or None."""
        return next((one for one in self.backends if one.id == id_), None)


def local() -> Path:
    """This project's backends: `.hmz/backends/` of the workspace, as a whole path."""
    return (here() / "backends").absolute()


def user() -> Path:
    """The user's backends, and where one given by a path or a URL is installed."""
    return data() / "backends"


def verses() -> Path:
    """Where the flowverses are kept: each one's installed backends are in `backends/`."""
    return data() / "flowverses"


def builtin() -> Path:
    """Humanize's own backends, shipped in the package: one that is not there holds none."""
    import hmz

    return Path(hmz.__file__).parent / "envbackends" / "builtin"


def record(at: Path) -> Installed | None:
    """What an installed backend's directory says it is, or None where it says nothing readable."""
    try:
        return Installed.model_validate(
            json.loads((at / RECORD).read_text(encoding="utf-8"))
        )
    except (OSError, ValueError):
        return None


def _places() -> list[tuple[Origin, Path, str]]:
    """Every directory searched, nearest first, each with its place and flowverse."""
    places: list[tuple[Origin, Path, str]] = [
        ("local", local(), ""),
        ("user", user(), ""),
    ]
    try:
        held = sorted(
            one
            for one in verses().iterdir()
            if one.is_dir() and not one.name.startswith(".")
        )
    except OSError:
        held = []
    places.extend(("flowverse", one / "backends", one.name) for one in held)
    places.append(("builtin", builtin(), ""))
    return places


def backends() -> Found:
    """Every backend in every place, the one each id is answered by, and what was skipped."""
    python = platform.python_version()
    chosen: dict[str, Backend] = {}
    shadowed: list[Backend] = []
    skipped: list[Skipped] = []
    for origin, place, verse in _places():
        seen: dict[str, Path] = {}
        found, passed = scan(place, ("env-backend",))
        skipped.extend(passed)
        for entry in found:
            said = entry.manifest
            if not isinstance(
                said, EnvBackend
            ):  # pragma: no cover -- scan takes only it
                continue
            if said.id in seen:
                skipped.append(
                    Skipped(
                        entry.at,
                        f"{seen[said.id]} is an env backend called {said.id} already",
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
                root = opened(entry.at)
            except ManifestError as why:
                skipped.append(Skipped(entry.at, str(why)))
                continue
            # Only one that can be used claims its id: one skipped hides nothing.
            seen[said.id] = entry.at
            one = Backend(
                said.id,
                origin,
                entry.at,
                root,
                said,
                verse,
                record(entry.at) if origin in ("user", "flowverse") else None,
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


def named(id_: str) -> Backend | None:
    """The backend an id is answered by, or None for one no place holds."""
    return backends().find(id_)


def installed(id_: str, verse: str = "") -> list[Path]:
    """Every directory an install put a backend of an id in, nearest first.

    The user's, then each flowverse's: found by its place and its record, whether or not the
    search takes what is there now -- one that no longer reads, or no longer runs on this
    Python, is still installed, and still to be removed.

    Args:
      id_: The backend.
      verse: The flowverse whose copy alone is wanted, or "" for every one.
    """
    places = [] if verse else [user() / id_]
    try:
        held = sorted(
            one / "backends" / id_
            for one in verses().iterdir()
            if one.is_dir()
            and not one.name.startswith(".")
            and (not verse or one.name == verse)
        )
    except OSError:
        held = []
    places.extend(held)
    return [at for at in places if (kept := record(at)) is not None and kept.id == id_]
