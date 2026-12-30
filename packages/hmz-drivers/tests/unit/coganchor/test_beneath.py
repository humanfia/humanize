"""Paths Humanize acts on outside a fence, reached from `/` through no link."""

from __future__ import annotations

import contextlib
import errno
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from hmz.coganchor import beneath
from hmz.coganchor._internal import places
from hmz.coganchor.beneath import Resolved, unlinked


def test_a_walk_from_the_root_passes_through_no_link(tmp_path: Path) -> None:
    (tmp_path / "real" / "inner").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    root = os.path.realpath(tmp_path)

    os.close(unlinked(f"{root}/real/inner"))
    with pytest.raises(OSError) as raised:  # noqa: PT011 -- told apart by errno below
        unlinked(f"{root}/link/inner")

    assert raised.value.errno in (errno.ELOOP, errno.ENOTDIR)


def test_what_procfs_holds_open_is_never_acted_on() -> None:
    if not Path("/proc/self/status").is_file():
        pytest.skip("this machine has no procfs")
    held = os.open("/proc/self", os.O_RDONLY | os.O_DIRECTORY)
    try:
        # A path that is not under /proc, held where procfs is mounted elsewhere.
        found = Resolved(at="/elsewhere/status", dir=held, name="status")
        assert not found.allowed(lambda _path: True, found.entry())
    finally:
        os.close(held)


def _under(path: str, root: Path) -> bool:
    return Path(os.path.realpath(path)).is_relative_to(root)


def test_a_directory_standing_for_dev_fd_is_never_acted_on_however_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Told by what the directory is, held on the way or holding the file, however it is named.

    A directory here stands in for a Mac's `/dev/fd` and `/.vol`.
    """
    own = tmp_path / "own"
    (own / "inner").mkdir(parents=True)
    (own / "inner" / "file").write_text("held")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "file").write_text("held")
    monkeypatch.setattr(beneath, "_OWN", (str(own),))

    with Resolved.of(os.path.realpath(own / "inner" / "file")) as found:
        assert not found.allowed(lambda _path: True, found.entry())
    held = os.open(own, os.O_RDONLY | os.O_DIRECTORY)
    try:
        found = Resolved(at="/elsewhere/inner", dir=held, name="inner")
        assert not found.allowed(lambda _path: True, found.entry())
    finally:
        os.close(held)
    with Resolved.of(os.path.realpath(tmp_path / "other" / "file")) as found:
        assert found.allowed(lambda _path: True, found.entry())


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's /dev/fd and /.vol")
def test_a_mac_descriptor_or_inode_path_is_never_acted_on(tmp_path: Path) -> None:
    """Neither `/dev/fd/N` nor `/.vol/<device>/<inode>` is acted on for an agent."""
    mine = tmp_path / "mine"
    mine.write_text("held")
    seen = mine.stat()
    with mine.open() as held:
        named = f"/dev/fd/{held.fileno()}"
        through = os.open(named, os.O_RDONLY)
        try:
            assert os.pread(through, 4, 0) == b"held"  # it names the file here
        finally:
            os.close(through)
        with Resolved.of(named) as found:
            assert not found.allowed(lambda _path: True, found.entry())
    by_inode = f"/.vol/{seen.st_dev}/{seen.st_ino}"
    # The system resolves it as a whole path.
    resolved = Path(by_inode).stat()
    assert (resolved.st_dev, resolved.st_ino) == (seen.st_dev, seen.st_ino)
    try:
        found = Resolved.of(by_inode)
    except OSError as walked:
        failed = walked.errno
    else:
        with found:
            assert not found.allowed(lambda _path: True, found.entry())
        return
    # A walk one name at a time never meets it: no such directory under `/.vol` as named.
    assert failed in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP)
    # `/.vol` itself, where a walk does reach, is refused by what it is.
    with Resolved.of("/.vol/none") as found:
        assert not found.allowed(lambda _path: True, found.entry())


def test_a_store_named_otherwise_is_judged_as_it_names_itself(data_store: Path) -> None:
    # The check by identity itself, wherever it runs, against the stores Humanize lists. A
    # volume that folds case reaches a store's own directories under a name that is not the
    # store's, which no volume of a Linux runner does: so the walk here is the store's own,
    # given the name such a volume gives it.
    machine = Path(os.path.realpath(places.machine()))
    (data_store / "deeper" / "mine").mkdir(parents=True)

    def may(path: str) -> bool:
        # As a fence judges a path, by its name alone: the stores carved out of a grant of
        # everything, and one directory deeper in one granted again.
        return not (_under(path, data_store) or _under(path, machine)) or _under(
            path, data_store / "deeper" / "mine"
        )

    for store, under, refused in (
        (data_store, "secrets.json", True),
        (data_store, "deeper/new.json", True),
        (data_store, "deeper/mine/new.json", False),
        (machine, "new.json", True),
    ):
        with Resolved.of(store / under) as found:
            other = replace(found, at=f"{store.parent}/{store.name.upper()}/{under}")
            assert may(other.at)
            assert found.allowed(may, found.entry()) is not refused, under
            assert other.allowed(may, other.entry()) is not refused, under


def test_a_store_that_cannot_be_looked_at_could_be_what_is_held(
    tmp_path: Path, data_store: Path
) -> None:
    # The stores Humanize lists, the test's data directory among them, one locked away.
    locked = data_store.parent
    (tmp_path / "work").mkdir()

    def keeping(path: str) -> bool:
        return not _under(path, locked)

    locked.chmod(0)
    try:
        # Looked at anyway by whom no mode holds, as root.
        unseen = not os.access(locked, os.X_OK)
        with Resolved.of(tmp_path / "work" / "new.json") as found:
            kept = found.allowed(keeping, found.entry())
            unfenced = found.allowed(lambda _path: True, found.entry())
        with (
            contextlib.suppress(FileNotFoundError),
            Resolved.of(tmp_path / "work" / "made" / "new.json", make=keeping),
        ):
            pass
    finally:
        locked.chmod(0o700)

    assert unfenced
    assert kept is not unseen
    assert (tmp_path / "work" / "made").is_dir() is not unseen


def test_judging_a_path_makes_no_store(tmp_path: Path) -> None:
    machine = places.machine_path()
    assert not machine.exists(), "no machine directory before the judgement"

    with Resolved.of(tmp_path / "made" / "new.json", make=lambda _at: True) as found:
        assert found.allowed(lambda _path: True, found.entry())

    assert not machine.exists()


def test_a_copy_goes_nowhere_a_link_on_its_way_leads_out_of_what_may_be_written(
    tmp_path: Path,
) -> None:
    """Where an agent may write, a link it left on the way to a copy leads the copy nowhere.

    Refused as `writable` judges where it leads, and nothing is written there.
    """
    root = Path(os.path.realpath(tmp_path))
    (root / "sessions").mkdir()
    (root / "elsewhere").mkdir()
    (root / "sessions" / "projects").symlink_to(root / "elsewhere")
    source = root / "told.jsonl"
    source.write_text("what was said\n")
    sessions = f"{root}/sessions"

    def writable(path: str) -> bool:
        return path == sessions or path.startswith(f"{sessions}/")

    with pytest.raises(PermissionError):
        beneath.brought(
            source,
            root / "sessions" / "projects" / "told.jsonl",
            lambda _: True,
            writable,
        )

    assert list((root / "elsewhere").iterdir()) == []


def test_a_file_is_read_only_where_no_link_leads_to_it(tmp_path: Path) -> None:
    """Neither a link at its name nor one on the way is followed, nor is a FIFO opened."""
    root = Path(os.path.realpath(tmp_path))
    (root / "home" / "projects").mkdir(parents=True)
    (root / "home" / "projects" / "own.jsonl").write_text("its own\n")
    (root / "secret").write_text("not for the agent\n")
    (root / "elsewhere").mkdir()
    (root / "elsewhere" / "log.jsonl").write_text("not for the agent\n")
    (root / "home" / "projects" / "left.jsonl").symlink_to(root / "secret")
    (root / "home" / "linked").symlink_to(root / "elsewhere")
    os.mkfifo(root / "home" / "projects" / "pipe.jsonl")

    with os.fdopen(beneath.opened(root / "home" / "projects" / "own.jsonl")) as said:
        assert said.read() == "its own\n"
    for path, why in (
        (root / "home" / "projects" / "left.jsonl", errno.ELOOP),
        (root / "home" / "linked" / "log.jsonl", errno.ELOOP),
        (root / "home" / "projects" / "pipe.jsonl", errno.EINVAL),
        (root / "home" / "projects" / ".." / "projects" / "own.jsonl", errno.ELOOP),
    ):
        with pytest.raises(OSError) as raised:  # noqa: PT011 -- told apart by errno
            beneath.opened(path)
        assert raised.value.errno == why, path
        assert not beneath.reached(path)
    assert beneath.reached(root / "home" / "projects" / "own.jsonl")
