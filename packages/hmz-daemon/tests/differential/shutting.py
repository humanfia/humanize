"""Places that take no more: a disk that is full, and files nobody may write or read."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING

from sides import Elsewhere

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sides import Side

#: How large a disk may be that is filled here: one made for it, and no other.
_SMALL = 1 << 30
#: And how many files one may take that is crowded here.
_FEW = 1 << 16
#: What the disk is given by in pieces, the last of a file among them.
_PAGE = 4096
_TRIES = 200
#: How many looks in a row, a tenth of a second apart, find a disk full that stays so.
_STAYS = 10
#: How long the clone that a daemon begins with is waited for, in seconds.
_CLONES = 30


def small(on: Side) -> os.statvfs_result:
    """The disk the homes are on, where it is one that was made to be filled.

    A tmpfs: its room is counted to the page, and one with none has none for the next file either.
    Others keep back what they have yet to write down, so that which file fails is a matter of
    chance.
    """
    root = on.root.resolve()
    kinds = {}
    with contextlib.suppress(FileNotFoundError):
        for line in Path("/proc/self/mounts").read_text().splitlines():
            _, at, kind, *_ = line.split()
            kinds[Path(at)] = kind
    under = next((kinds[one] for one in (root, *root.parents) if one in kinds), "")
    disk = os.statvfs(root)
    if under != "tmpfs" or disk.f_blocks * disk.f_frsize > _SMALL:
        raise Elsewhere("the homes are on no small tmpfs of their own")
    return disk


class Shut:
    """Has some places take no more, and gives them back as they were."""

    def __init__(self, on: Side) -> None:
        self.on = on

    @contextlib.contextmanager
    def at(self, *places: Path, mode: int | None = None) -> Iterator[None]:
        """Nobody writes there, or may do what `mode` leaves."""
        if os.geteuid() == 0:
            raise Elsewhere("root writes everywhere")
        was = {one: one.stat().st_mode & 0o7777 for one in places}
        for one, had in was.items():
            one.chmod(had & 0o555 if mode is None else mode)
        try:
            yield
        finally:
            for one, had in was.items():
                # What was asked for may have taken it away.
                with contextlib.suppress(FileNotFoundError):
                    one.chmod(had)

    @contextlib.contextmanager
    def full(self, *records: Path) -> Iterator[None]:
        """The disk is full, to the end of the last piece of it these records have."""
        small(self.on)
        filler = self.on.root / "filler"
        for one in records:
            left = -one.stat().st_size % _PAGE
            line = json.dumps({"event": "none", "of": ""}) + "\n"
            left += _PAGE if left < len(line) else 0
            with one.open("a") as record:
                record.write(line.replace('""', f'"{"-" * (left - len(line))}"'))
        with filler.open("wb") as file:
            stayed = 0
            # Again where something else took of it meanwhile, or a process that goes gave back.
            for _ in range(_TRIES):
                left = os.statvfs(self.on.root)
                if left.f_bavail:
                    stayed = 0
                    with contextlib.suppress(OSError):
                        more = left.f_bavail * left.f_frsize
                        os.posix_fallocate(file.fileno(), file.tell(), more)
                    file.seek(0, os.SEEK_END)
                    continue
                stayed += 1
                if stayed == _STAYS:
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("the disk is not to be filled")
        try:
            yield
        finally:
            filler.unlink()

    @contextlib.contextmanager
    def crowded(self) -> Iterator[None]:
        """The disk takes no file more, though there is room for bytes in those there are."""
        disk = os.statvfs(self.on.root)
        if disk.f_blocks * disk.f_frsize > _SMALL or not 0 < disk.f_files <= _FEW:
            raise Elsewhere(
                "the homes are on no small disk of their own that takes few files"
            )
        crowd = self.on.root / "crowd"
        crowd.mkdir()
        made = stayed = 0
        try:
            while stayed < _STAYS:
                try:
                    (crowd / str(made)).touch()
                except OSError:
                    stayed += 1
                    time.sleep(0.1)
                else:
                    made, stayed = made + 1, 0
            yield
        finally:
            shutil.rmtree(crowd)


#: What a file is called beside the one it is to be, before it is moved there, and a directory
#: beside those it is to be one of.
_ASIDE = (
    (r"/\.([\w.-]+?)\.[0-9a-f]+\.(?:new|hmz-tmp)'", r"/.\1.<which>'"),
    (r"/\.([0-9a-f]{64})\.\w{8}'", r"/.\1.<which>'"),
    (r"/hmz\.\w{8}'", "/hmz.<which>'"),
    (r"(/chats/[^/']+)/\.[^/']+'", r"\1'"),
    (r"(/epics/[^/']+/\.[\dT.]+Z-\w+)\.\w{8}'", r"\1.<which>'"),
    (r"PosixPath\(('[^']+')\)", r"\1"),
)


def ends(on: Side) -> None:
    """Has what is only beside something for a moment go by no name of its own."""
    beside(on)
    for one in on.data.rglob("*.jsonl"):
        said = one.read_text()
        if said != (short := re.sub("-{30,}", "-", said)):
            one.write_text(short)
    for one in on.data.rglob("resume.lost"):
        # How much more there was room for is the disk's.
        whole, _, more = one.read_text().rpartition("\n")
        one.write_text(f"{whole}\n" + ("<cut>" if more else ""))
    unprinted(on)
    said = json.dumps(on.kept)
    for pattern, put in _ASIDE:
        said = re.sub(pattern, put, said)
    on.kept[:] = json.loads(said)


def unprinted(on: Side) -> None:
    """Leaves out what the runner printed, and counts what is told without it.

    hmz-daemon(1) has it in the `host.log` of the run, in whatever words the runner has.
    """
    gone: dict[str, int] = {}
    kept = []
    for one in on.kept:
        told = one.get("told", {})
        sub = one.get("sub", "")
        if told.get("type") == "printed":
            gone[sub] = gone.get(sub, 0) + 1
            continue
        if isinstance(told.get("seq"), int) and gone.get(sub):
            kept.append({**one, "told": {**told, "seq": told["seq"] - gone[sub]}})
            continue
        kept.append(one)
    on.kept[:] = kept


def beside(on: Side) -> None:
    """Says what is left beside any file, by a name of nobody's choosing.

    The clone of Humanize's own flowverse, begun as the daemon starts, has such a place too for as
    long as it goes on, which is no longer than this waits for it: one that is left is said.
    """
    clones = on.data / "hmz/flowverses/official/clones"
    over = time.monotonic() + _CLONES
    while any(clones.glob(".*")) and time.monotonic() < over:
        time.sleep(0.05)
    found = {
        re.sub(r"[0-9a-f]{8,}|\d{8}T\S*?Z", "<which>", str(at.relative_to(on.root)))
        for base in (on.config, on.data, on.root / "cache", on.root / "state")
        for at in base.rglob(".*")
        if at.name.endswith((".new", ".hmz-tmp", ".tmp")) or at.is_dir()
    }
    on.says("left beside", sorted(found))
