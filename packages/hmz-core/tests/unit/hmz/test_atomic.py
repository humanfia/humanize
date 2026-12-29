"""Writing a file whole: what it holds after, its mode, and nothing left beside it on failure.

And making one only one writer may make: whole, or not at all where one is there already.
"""

from __future__ import annotations

import errno
import os
import stat
from typing import TYPE_CHECKING

import pytest

from hmz.atomic import appended, creates, writes

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path


@pytest.fixture
def umask() -> Iterator[int]:
    """A known umask for the test, put back after."""
    was = os.umask(0o022)
    try:
        yield 0o022
    finally:
        os.umask(was)


def listed(directory: Path) -> list[str]:
    return sorted(one.name for one in directory.iterdir())


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize(
    ("said", "held"),
    [
        ("text — in UTF-8", "text — in UTF-8".encode()),
        (b"\x00bytes\xff", b"\x00bytes\xff"),
        ([b"one ", b"piece ", b"at a time"], b"one piece at a time"),
        (iter([b"a", b"b"]), b"ab"),
        ("", b""),
    ],
)
def test_writes_holds_what_was_given(
    tmp_path: Path, said: str | bytes | Iterable[bytes], held: bytes
) -> None:
    at = tmp_path / "file"

    writes(at, said)

    assert at.read_bytes() == held
    assert listed(tmp_path) == ["file"]


def test_writes_replaces_what_was_there(tmp_path: Path) -> None:
    at = tmp_path / "file"
    at.write_text("old and longer")

    writes(at, "new")

    assert at.read_text() == "new"


def test_a_new_file_gets_what_the_umask_leaves(tmp_path: Path, umask: int) -> None:
    at = tmp_path / "file"

    writes(at, "x")

    assert mode(at) == 0o666 & ~umask


def test_a_file_keeps_its_own_mode(tmp_path: Path, umask: int) -> None:
    at = tmp_path / "file"
    at.write_text("x")
    at.chmod(0o604)

    writes(at, "y")

    assert mode(at) == 0o604


@pytest.mark.parametrize("asked", [0o600, 0o640, 0o777])
def test_a_mode_given_is_had_exactly(tmp_path: Path, umask: int, asked: int) -> None:
    at = tmp_path / "file"
    at.write_text("x")
    at.chmod(0o644)

    writes(at, "y", mode=asked)

    assert mode(at) == asked


def test_a_failure_leaves_the_old_file_and_nothing_beside_it(tmp_path: Path) -> None:
    at = tmp_path / "file"
    at.write_text("old")

    def pieces() -> Iterator[bytes]:
        yield b"half"
        raise RuntimeError("stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        writes(at, pieces())

    assert at.read_text() == "old"
    assert listed(tmp_path) == ["file"]


def test_a_missing_directory_is_an_os_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        writes(tmp_path / "missing" / "file", "x")

    assert listed(tmp_path) == []


def test_creates_makes_a_file_whole_with_the_mode_given(
    tmp_path: Path, umask: int
) -> None:
    made, given = tmp_path / "made", tmp_path / "given"

    creates(made, [b"one ", b"piece"])
    creates(given, "x", mode=0o640)

    assert made.read_bytes() == b"one piece"
    assert (mode(made), mode(given)) == (0o666 & ~umask, 0o640)
    assert listed(tmp_path) == ["given", "made"]


def test_creates_leaves_a_file_already_there_as_it_was(tmp_path: Path) -> None:
    at = tmp_path / "file"
    at.write_text("first")
    at.chmod(0o600)

    with pytest.raises(FileExistsError):
        creates(at, "second", mode=0o644)

    assert (at.read_text(), mode(at)) == ("first", 0o600)
    assert listed(tmp_path) == ["file"]


def test_creates_that_failed_leaves_nothing(tmp_path: Path) -> None:
    def pieces() -> Iterator[bytes]:
        yield b"half"
        raise RuntimeError("stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        creates(tmp_path / "file", pieces())

    assert listed(tmp_path) == []


def test_creates_links_a_link_put_in_the_way_as_a_link(tmp_path: Path) -> None:
    """A link put in place of what is being written is linked as itself, never followed.

    So what is made is what was written, or that link, and never a second name for a file the
    writer was not given.
    """
    secret = tmp_path / "secret"
    secret.write_text("not the writer's\n")
    into = tmp_path / "into"
    into.mkdir()
    planted = tmp_path / "planted"
    planted.symlink_to(secret)

    def said() -> Iterator[bytes]:
        (beside,) = into.glob(".copy.*.new")
        planted.rename(beside)
        yield b"what was said\n"

    held = os.open(into, os.O_RDONLY | os.O_DIRECTORY)
    try:
        creates("copy", said(), dir_fd=held)
    except OSError as refused:
        # A file system that makes no hard link to a symbolic link, as a Mac's HFS+, refuses
        # it: then nothing is made.
        if refused.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
        assert not os.path.lexists(into / "copy")
    else:
        assert (into / "copy").is_symlink()
    finally:
        os.close(held)

    assert secret.stat().st_nlink == 1
    assert list(into.glob(".copy.*.new")) == []


def test_a_new_record_is_its_users_alone_and_one_there_keeps_its_mode(
    tmp_path: Path,
) -> None:
    """What a run was asked and did is nobody else's to read, whatever the umask leaves."""
    new, there = tmp_path / "new.jsonl", tmp_path / "there.jsonl"
    there.touch()
    there.chmod(0o640)

    was = os.umask(0)
    try:
        for record in (new, there):
            appended(record, {"event": "began"})
            appended(record, {"event": "ended"}, synced=True)
    finally:
        os.umask(was)

    said = b'{"event": "began"}\n{"event": "ended"}\n'
    assert (new.read_bytes(), there.read_bytes()) == (said, said)
    assert (mode(new), mode(there)) == (0o600, 0o640)
