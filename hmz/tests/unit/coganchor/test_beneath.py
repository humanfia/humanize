"""Paths Humanize acts on outside a fence, reached from `/` through no link."""

from __future__ import annotations

import contextlib
import errno
import os
from dataclasses import replace
from pathlib import Path

import pytest

from hmz import places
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
