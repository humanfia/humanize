"""Where `coganchor` is: the anchor, as one program built from `coganchor/`.

Every layer that launches the anchor -- the `coganchor controller` the daemon side reaches, the
`coganchor cog` a turn is, the anchor shipped to a target, the `cred` and `fence` wrappers --
starts this program, and nothing of the anchor runs as Python: a target needs no interpreter
at all.

A release has a build for every platform a target can be, as `bin/<os>-<arch>/coganchor` among its
programs, which `hmz` keeps by their version in the data directory: `programs/<version>/`.
:func:`found` is what reaches this machine's: that build, else one in this checkout's Cargo
`target/`. The setting `coganchor` naming a build overrides both, for running one built elsewhere.
"""

from __future__ import annotations

import functools
import hashlib
import os
import platform
import re
from pathlib import Path

from hmz.coganchor._internal.places import data

__all__ = [
    "VARIABLE",
    "chosen",
    "controller",
    "digest",
    "found",
    "here",
    "hint",
    "kept",
    "named",
    "release",
    "shelf",
    "shipped",
    "translated",
]

#: The setting naming a built `coganchor` to run instead of the one of this release.
VARIABLE = "coganchor"

#: The version a checkout's packages say.
_UNRELEASED = "0.0.0"

#: The Rust target each `<os>-<arch>` is built for: static against musl, on Linux.
_TRIPLES = {
    "linux-x86_64": "x86_64-unknown-linux-musl",
    "linux-aarch64": "aarch64-unknown-linux-musl",
    "darwin-x86_64": "x86_64-apple-darwin",
    "darwin-aarch64": "aarch64-apple-darwin",
}

#: How many hex digits of a build's SHA-256 name it on a target.
_DIGEST = 16

#: The spellings `uname -m` and `platform.machine()` give for the two architectures built.
_MACHINES = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
}


def named(system: str, machine: str) -> str | None:
    """The directory under `bin/` holding the build for a machine, as `uname -sm` names it.

    Args:
      system: `uname -s`, or `platform.system()`: `Linux` or `Darwin`, in any case.
      machine: `uname -m`, or `platform.machine()`.

    Returns:
      `<os>-<arch>`, such as `linux-x86_64`, or None for a machine nothing is built for.
    """
    os_name = system.strip().lower()
    arch = _MACHINES.get(machine.strip().lower())
    if os_name not in ("linux", "darwin") or arch is None:
        return None
    return f"{os_name}-{arch}"


@functools.cache
def release() -> str:
    """The release this package is of, as its tag says it: `0.6.0-beta.1` for PyPI's `0.6.0b1`.

    Asked once in a process: an update leaves what runs looking for the programs it is of.

    Returns:
      It, or `0.0.0` for a checkout, and for a package installed nowhere.
    """
    # As the daemon fetched it, `drivers/<version>/_kit/hmz/coganchor/`: no package is installed.
    kept = Path(__file__).resolve().parents[3]
    if kept.parent.name == "drivers" and kept.name[:1].isdigit():
        return kept.name
    import importlib.metadata

    try:
        said = importlib.metadata.version("hmz-drivers")
    except importlib.metadata.PackageNotFoundError:
        return _UNRELEASED
    said = re.sub(r"(?<=\d)a(?=\d+$)", "-alpha.", said)
    return re.sub(r"(?<=\d)b(?=\d+$)", "-beta.", said)


def hint() -> str:
    """What gives this machine a build where there is none, as whoever needs one is told."""
    gives = (
        f"build it in the checkout: cargo build --locked -p {VARIABLE}"
        if release() == _UNRELEASED
        else "run `hmz update --programs`"
    )
    return f"{gives}, or name one in the setting {VARIABLE}"


def kept(system: str, machine: str) -> Path | None:
    """The build this release has for a machine, if its programs are on this one.

    Args:
      system: As :func:`named` takes it.
      machine: As :func:`named` takes it.

    Returns:
      Its path, or None.
    """
    where = named(system, machine)
    if where is None:
        return None
    path = shelf() / where / "coganchor"
    # Not `Path.is_file`, which raises on Python 3.13 where nobody may look.
    return path if os.path.isfile(path) else None  # noqa: PTH113


def found() -> Path | None:
    """The `coganchor` this machine runs.

    The one the setting `coganchor` names, else this release's build for this machine, else a
    build in this checkout's Cargo `target/`.

    Returns:
      Its path, or None where there is none.
    """
    if (path := chosen()) is not None:
        return path
    if (path := kept(platform.system(), platform.machine())) is not None:
        return path
    target = _target()
    for profile in ("release", "debug"):
        if (path := target / profile / "coganchor").is_file():
            return path
    return None


def _target() -> Path:
    """The checkout's Cargo workspace `target/`, which `cargo build` at its root fills."""
    return Path(__file__).resolve().parents[5] / "target"


def shelf() -> Path:
    """The directory this release has a build for each platform in, as `<os>-<arch>/coganchor`.

    Returns:
      Its path, whether or not the programs of this release are there.
    """
    return data() / "programs" / release() / "bin"


def here() -> Path:
    """The `coganchor` this machine runs, for a line started here.

    Returns:
      Its path, as :func:`found` says it.

    Raises:
      FileNotFoundError: Where there is no build for this machine.
    """
    path = found()
    if path is None:
        raise FileNotFoundError(
            f"no coganchor is built for this machine "
            f"({named(platform.system(), platform.machine()) or platform.machine()}); {hint()}"
        )
    return path


def shipped(system: str, machine: str) -> Path | None:
    """The build to put on a machine, as its `uname -sm` names it.

    This release's build for it, wherever there is one: what is copied to another machine is the
    release's, whatever the setting `coganchor` names to run here. Where there is none -- in a
    checkout -- this machine's own where the target is the same OS and
    architecture, which is the one :func:`found` reaches, and otherwise one cross-built in this
    checkout's Cargo `target/` for that machine's Rust target, as `cargo zigbuild
    --target` leaves it.

    Args:
      system: As :func:`named` takes it.
      machine: As :func:`named` takes it.

    Returns:
      Its path, or None where there is no build for that machine.
    """
    where = named(system, machine)
    if where is None:
        return None
    if (path := kept(system, machine)) is not None:
        return path
    if where == named(platform.system(), platform.machine()):
        return found()
    target = _target()
    for profile in ("release", "debug"):
        if (path := target / _TRIPLES[where] / profile / "coganchor").is_file():
            return path
    return None


def digest(path: Path) -> str:
    """What a build is named by on a target: the start of its SHA-256, in hex.

    Read once per version of the file in a process, a build being megabytes and the question
    being asked for every line that ships it.

    Args:
      path: The build.

    Returns:
      Its first 16 hex digits.

    Raises:
      OSError: If it cannot be read.
    """
    held = path.stat()
    key = (str(path), held.st_size, held.st_mtime_ns)
    if (known := _DIGESTS.get(key)) is not None:
        return known
    with path.open("rb") as reading:
        said = hashlib.file_digest(reading, "sha256").hexdigest()[:_DIGEST]
    _DIGESTS[key] = said
    return said


#: What each build read was found to be, by its path, size and modification time.
_DIGESTS: dict[tuple[str, int, int], str] = {}


def chosen() -> Path | None:
    """The `coganchor` the setting `coganchor` names, where it names a file.

    Returns:
      Its path, or None where the setting is unset, empty or names nothing.
    """
    from hmz.coganchor._internal import settings

    said = settings.text(VARIABLE)
    if not said:
        return None
    path = Path(os.path.expanduser(said))  # noqa: PTH111 -- a `~` of nobody stays as it is
    # Not `Path.is_file`, which raises on Python 3.13 where nobody may look.
    return path if os.path.isfile(path) else None  # noqa: PTH113


def controller(
    socket: Path, record: Path, *, idle: float | None = None, ssh_reuse: bool = True
) -> list[str]:
    """The line that starts this machine's `coganchor controller`, its program first.

    The controller detaches itself, holds `record` locked for as long as it runs, serves the
    daemon side on `socket` alone, and says `listening <pid>` on its standard output once it
    does (:mod:`hmz.coganchor.controller`).

    Args:
      socket: The Unix socket it is to listen on.
      record: The record it keeps, beside its lock `<record>.lock`.
      idle: How many seconds it goes on with no client and no node before it exits, or None
        for its own default.
      ssh_reuse: Whether the ssh connections it opens are shared; `--no-ssh-reuse` where not.

    Returns:
      The whole line.

    Raises:
      FileNotFoundError: Where there is no build for this machine.
    """
    line = [str(here())]
    if not ssh_reuse:
        line.append("--no-ssh-reuse")
    line += ["controller", "--socket", str(socket), "--record", str(record)]
    if idle is not None:
        line += ["--idle", f"{idle:g}"]
    return line


def translated(command: str, argv: list[str]) -> list[str]:
    """The `coganchor` line that runs one of its internal commands.

    Args:
      command: `fence`.
      argv: What follows the command's name.

    Returns:
      The arguments to give `coganchor`, without its own name.

    Raises:
      ValueError: For a command `coganchor` does not carry out.
    """
    if command == "fence":
        return ["internal", command, *argv]
    raise ValueError(f"coganchor does not run `internal {command}`")
