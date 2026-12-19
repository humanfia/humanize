"""Files a flow registers as results of the run, kept beside the run itself.

A flow hands over a name and the bytes; this keeps the bytes once, under their SHA-256, and
the record of the call that registered them says what was registered. The name is what a
person reads -- it is carried in the manifest and shown by whatever lists a run's artifacts --
while the bytes are found by digest, so the same file registered twice is one file on disk and
two lines in the record, and either of them may be the one a reader follows.

What is kept is bounded, and the bound is held where the bytes are registered rather than where
they are exported: a run that could register without limit would fill the disk it runs on before
anybody asked it to export anything. The bound is counted over the run's record, under the same
lock the registration line is written under, so that two registrations at once cannot both pass
a count neither of them alone would, and a file left half written by a run that died is not
counted as one the run registered.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable

from .epic import records as epic_records

__all__ = [
    "ARTIFACTS",
    "MAX_BYTES",
    "MAX_COUNT",
    "MAX_TOTAL",
    "Artifact",
    "ArtifactRefused",
    "directory",
    "listed",
    "named",
    "stored",
]

#: Where a run's artifact bytes are kept, inside the run's own directory.
ARTIFACTS = "artifacts"

#: The largest single file a flow may register, in bytes.
MAX_BYTES = 64 * 1024 * 1024

#: How many registrations one run may take, the same bytes registered twice counting twice.
MAX_COUNT = 256

#: How many bytes of distinct files one run may register.
MAX_TOTAL = 256 * 1024 * 1024

#: The longest name a registration may be given.
_NAME = 255

#: Characters a name may not hold: the ones that are not drawn, as a control character or a
#: direction override is not, so that what a reader is shown is the name the flow gave.
_UNPRINTABLE = frozenset({"Cc", "Cf", "Cs", "Co", "Zl", "Zp"})

#: One lock per run directory, so that two threads registering at once count what the other
#: kept before deciding whether there is room for one more.
_LOCKS: dict[Path, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class ArtifactRefused(ValueError):  # noqa: N818 -- named for what happened, as Refused is
    """A registration the run cannot take: too large, too many, or not named a file."""


@dataclass(frozen=True, slots=True)
class Artifact:
    """One file a run registered.

    Attributes:
      name: What the flow called it, as a reader is shown it.
      size: Its size in bytes.
      digest: Its SHA-256, hex, which is the name it is kept under.
    """

    name: str
    size: int
    digest: str

    @property
    def member(self) -> str:
        """The name this file goes under in a bundle that carries it."""
        return f"{ARTIFACTS}/{self.digest}"


def named(name: str) -> str:
    """A registration name, checked and as it is kept.

    A name is what a reader is shown, never a path: it is not joined to anything and the bytes
    are found by digest. So a separator is no danger and is kept -- a flow naming
    `plots/throughput.png` is naming a file the way the tool that made it does -- while what is
    not drawn is refused, so that a name cannot hide what it says behind a control character or
    a direction override.

    Args:
      name: What the flow called the file.

    Returns:
      The name without surrounding space.

    Raises:
      ArtifactRefused: If it is not a string, is empty, is longer than 255 characters, or holds
        a character that is not drawn.
    """
    if not isinstance(name, str):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ArtifactRefused("an artifact's name is a string")
    shown = name.strip()
    if not shown:
        raise ArtifactRefused("an artifact needs a name")
    if len(shown) > _NAME:
        raise ArtifactRefused(f"an artifact's name is at most {_NAME} characters")
    if any(unicodedata.category(one) in _UNPRINTABLE for one in shown):
        raise ArtifactRefused("an artifact's name is made of characters that are drawn")
    segments = shown.split("/")
    if shown.startswith("/") or any(one in {"", ".", ".."} for one in segments):
        raise ArtifactRefused("an artifact's name is a name, not a path")
    return shown


def directory(epic: Path) -> Path:
    """Where one run's artifact bytes are kept.

    Args:
      epic: The run, by the directory it is written in.

    Returns:
      The directory, which may not exist yet.
    """
    return epic / ARTIFACTS


def listed(epic: Path) -> list[Artifact]:
    """What one run recorded as registered, in the order it recorded it.

    Every record of the epic is read, the run's own first and then a record per flow it called:
    a flow called by the run registers its files in the record of that call, and what the run
    holds is everything any of them registered. A line that cannot be read is left to whoever
    reads the record whole, which is where a record that is not whole is said to be so.

    Args:
      epic: The run, by the directory it is written in.

    Returns:
      One entry per registration line, across every record of the run.
    """
    kept: list[Artifact] = []
    for record in epic_records(epic):
        try:
            lines = record.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in lines.splitlines():
            try:
                told: object = json.loads(line)
            except ValueError:
                continue
            if not isinstance(told, dict):
                continue
            said = cast("dict[str, Any]", told)
            if said.get("event") != "artifact":
                continue
            name = said.get("name")
            size = said.get("size")
            digest = said.get("digest")
            if (
                isinstance(name, str)
                and isinstance(size, int)
                and isinstance(digest, str)
            ):
                kept.append(Artifact(name=name, size=size, digest=digest))
    return kept


def stored(
    epic: Path,
    name: str,
    data: bytes,
    *,
    record: Callable[[Artifact], None] | None = None,
) -> Artifact:
    """Keeps one file's bytes for a run, records that it was registered, and says what was.

    The bytes go under their digest, once, however many times they are registered. What counts
    against the run's bounds is its registrations, not its files: the same bytes registered
    twice take two of the 256 registrations but one file's worth of the 256 MiB. A registration
    whose bytes are already kept is still a registration, and is written down.

    The count and the registration line are taken under one lock, over the records as they are:
    a run that dies after writing the bytes but before writing the line leaves a file nothing
    counts, and a file that is there but whose line is not is no registration.

    Args:
      epic: The run, by the directory it is written in.
      name: What the flow calls the file.
      data: Its bytes.
      record: What writes the registration down, given what was registered; called under the
        same lock the bounds are counted under, so that the line is in the record before another
        registration counts it. None for a run with no record to write to.

    Returns:
      What was registered.

    Raises:
      ArtifactRefused: If the file is more than :data:`MAX_BYTES`, if the run already took
        :data:`MAX_COUNT` registrations, if keeping a new file would take the run past
        :data:`MAX_TOTAL` bytes of distinct files, or if a file already kept under this digest
        says another size.
      OSError: If it cannot be written.
    """
    shown = named(name)
    blob = bytes(data)
    size = len(blob)
    if size > MAX_BYTES:
        raise ArtifactRefused(
            f"an artifact is at most {MAX_BYTES} bytes, and {shown} is {size}"
        )
    digest = hashlib.sha256(blob).hexdigest()
    lock = _lock_for(epic)
    with lock:
        registered = listed(epic)
        if len(registered) >= MAX_COUNT:
            raise ArtifactRefused(
                f"a run takes at most {MAX_COUNT} artifact registrations, and took "
                f"{len(registered)}"
            )
        sizes: dict[str, int] = {}
        for one in registered:
            if one.digest in sizes and sizes[one.digest] != one.size:
                raise ArtifactRefused(
                    f"the artifact {one.digest} is recorded at two sizes"
                )
            sizes[one.digest] = one.size
        if digest in sizes:
            if sizes[digest] != size:
                raise ArtifactRefused(
                    f"the artifact {digest} is already kept at {sizes[digest]} bytes, and "
                    f"{shown} is {size}"
                )
        elif sum(sizes.values()) + size > MAX_TOTAL:
            raise ArtifactRefused(
                f"a run keeps at most {MAX_TOTAL} bytes of artifacts, and {shown} would "
                f"take it past that"
            )
        root = directory(epic)
        root.mkdir(parents=True, exist_ok=True)
        target = root / digest
        if not _kept(target, blob):
            _write(target, blob)
        kept = Artifact(name=shown, size=size, digest=digest)
        if record is not None:
            record(kept)
    return kept


def _kept(target: Path, blob: bytes) -> bool:
    """Whether what is at `target` is already these bytes, whole."""
    try:
        if target.stat().st_size != len(blob):
            return False
        return target.read_bytes() == blob
    except OSError:
        return False


def _lock_for(epic: Path) -> threading.Lock:
    """The lock guarding one run's artifact directory."""
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(epic, threading.Lock())


def _write(target: Path, blob: bytes) -> None:
    """Writes bytes where nothing can read them half written."""
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(handle, "wb") as writing:
            writing.write(blob)
            writing.flush()
            os.fsync(writing.fileno())
        Path(temporary).replace(target)
    finally:
        with contextlib.suppress(OSError):
            Path(temporary).unlink(missing_ok=True)
