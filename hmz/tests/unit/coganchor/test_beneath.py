"""Paths Humanize acts on outside a fence, reached from `/` through no link."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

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
