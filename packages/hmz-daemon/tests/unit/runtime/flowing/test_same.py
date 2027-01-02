"""Whether a directory of another machine may be the one at its path on this machine."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from hmz.runtime.flowing import same

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("said", "is_another"),
    [
        ("8 ef53\n", True),
        ("  8  6969\n", True),
        ("8 local\n", True),
        ("7 ef53\n", False),
        ("7 6969\n", False),
        # sshfs, cifs and 9p, and what is not known.
        ("8 65735546\n", False),
        ("8 ff534d42\n", False),
        ("8 1021997\n", False),
        ("8 \n", False),
        ("8 ?\n", False),
        ("", False),
        ("what ef53\n", False),
    ],
)
def test_a_directory_is_another_only_where_its_number_is_and_can_be_relied_on(
    said: str,
    is_another: bool,
) -> None:
    assert same.is_another(7, said) is is_another


def test_what_is_kept_in_a_directory_is_told_by_any_path_of_it(tmp_path: Path) -> None:
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    link.symlink_to(real)

    for root, path in [(real, link), (link, real), (real, real)]:
        assert same.holds(str(root), f"{path}/state/not/yet"), root
    assert same.holds("/no", "/no/state/not/yet")
    assert not same.holds(str(real), str(tmp_path))
    assert not same.holds(str(real), f"{real}beside")
    assert not same.holds("/no", str(real))


@pytest.mark.skipif(sys.platform != "linux", reason="no mirror is made elsewhere")
def test_a_path_is_looked_at_as_far_as_it_is_there(tmp_path: Path) -> None:
    at = str(tmp_path)
    seen = same.looks(at)
    # What cannot be told by here is told by nothing.
    if not isinstance(seen, same.Seen):
        pytest.skip(f"{at} is on a file system whose numbers are not known")
    assert seen == same.Seen(at, tmp_path.stat().st_ino)
    # Nothing there on a disk here; on a server's, what is above it may yet be seen late.
    assert same.looks(f"{at}/none/below") in (same.Another(), seen)

    (tmp_path / "file").write_text("")
    assert same.looks(f"{at}/file") == same.Another()
    assert same.looks(f"{at}/file/below") == same.Another()
