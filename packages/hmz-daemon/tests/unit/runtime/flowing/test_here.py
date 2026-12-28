"""This machine, as an environment driver does its work on it: files, holds and what it has.

Its commands are subprocesses, which unit tests do not start; the integration tests run them.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import (
    EnvDriverKind,
    EnvError,
    EnvFileNotFound,
    EnvPermissionDenied,
    EnvUnavailable,
    TempCloneBusy,
)
from hmz.places import state
from hmz.runtime.flowing.here import Here
from hmz.runtime.flowing.spi import EnvEntry, Placement

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


def _at(path: Path) -> PurePosixPath:
    return PurePosixPath(path)


@pytest.fixture(autouse=True)
def _no_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    """A machine with no `nvidia-smi`, so that nothing is run to ask for its GPUs."""
    which = shutil.which

    def found(name: str, *args: Any, **kwargs: Any) -> str | None:
        return None if name == "nvidia-smi" else which(name, *args, **kwargs)

    monkeypatch.setattr(shutil, "which", found)


@pytest.fixture
def umask() -> Iterator[int]:
    """A known umask for the test, put back after."""
    was = os.umask(0o022)
    try:
        yield 0o022
    finally:
        os.umask(was)


class _Seen(bytes):
    """What is to be written, which calls `looks` as it is read to be written."""

    looks: Callable[[], None]

    def __buffer__(self, flags: int, /) -> memoryview:
        self.looks()
        return super().__buffer__(flags)


# ------------------------------------------------------------------------ what it says


def test_this_machine_is_local_and_named_by_nothing() -> None:
    machine = Here()

    assert (machine.driver, machine.provider, machine.identity) == (
        EnvDriverKind.LOCAL,
        "",
        "local",
    )
    assert machine.placement(PurePosixPath("/w")) == Placement(
        EnvDriverKind.LOCAL, "", PurePosixPath("/w"), None
    )


async def test_it_has_at_least_one_cpu_and_some_memory() -> None:
    machine = Here()
    await machine.probe()

    said = machine.resources(gpus=False)

    assert said.cpu_count >= 1
    assert said.memory > 0
    assert (said.gpu_count, said.gpu_memory) == (0, 0)
    assert machine.resources(gpus=True).cpu_count == said.cpu_count


def test_a_program_is_looked_for_on_its_path_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = Here()
    asked: list[str] = []

    def which(name: str, *_: Any, **__: Any) -> str | None:
        asked.append(name)
        return "/usr/bin/git" if name == "git" else None

    monkeypatch.setattr(shutil, "which", which)

    assert (machine.has("git"), machine.has("git"), machine.has("bash")) == (
        True,
        True,
        False,
    )
    assert asked == ["git", "bash"]


def test_a_workdir_is_available_while_it_is_a_directory_here(tmp_path: Path) -> None:
    machine = Here()
    (tmp_path / "file").write_text("x")

    assert machine.available(_at(tmp_path), seen=False)
    assert not machine.available(_at(tmp_path / "gone"), seen=True)
    assert not machine.available(_at(tmp_path / "file"), seen=True)


async def test_home_is_this_users_and_state_is_humanizes_own() -> None:
    machine = Here()

    assert await machine.absolute(PurePosixPath("~/x")) == PurePosixPath(
        Path.home(), "x"
    )
    assert await machine.absolute(PurePosixPath("/x")) == PurePosixPath("/x")
    assert await machine.state() == PurePosixPath(state().absolute())


# ------------------------------------------------------------------------------- files


async def test_a_file_is_written_whole_and_read_back(tmp_path: Path) -> None:
    machine = Here()
    path = tmp_path / "a" / "b" / "c.txt"

    await machine.write(_at(path), b"one")
    path.chmod(0o640)
    await machine.write(_at(path), b"two")

    assert await machine.read(_at(path)) == b"two"
    assert stat.S_IMODE(path.stat().st_mode) == 0o640, "its mode is kept"
    assert sorted(one.name for one in path.parent.iterdir()) == ["c.txt"]


@pytest.mark.parametrize("beneath", [False, True])
async def test_a_new_file_gets_what_the_umask_leaves(
    tmp_path: Path, umask: int, *, beneath: bool
) -> None:
    path = tmp_path / "new.txt"

    await Here().write(_at(path), b"one", beneath=_at(tmp_path) if beneath else None)

    assert stat.S_IMODE(path.stat().st_mode) == 0o666 & ~umask


@pytest.mark.parametrize("beneath", [False, True])
async def test_a_program_replaced_still_runs_as_its_owner(
    tmp_path: Path, *, beneath: bool
) -> None:
    """Its set-user-ID bit is kept, which writing into a file takes off it."""
    path = tmp_path / "program"
    path.write_bytes(b"old")
    path.chmod(0o4755)

    await Here().write(_at(path), b"new", beneath=_at(tmp_path) if beneath else None)

    assert stat.S_IMODE(path.stat().st_mode) == 0o4755


@pytest.mark.parametrize("kept", [0o600, 0o640])
@pytest.mark.parametrize("beneath", [False, True])
@pytest.mark.usefixtures("umask")
async def test_a_file_replaced_has_its_mode_before_anything_is_written(
    tmp_path: Path, *, beneath: bool, kept: int
) -> None:
    """So what goes into a private file is never readable by others, not for a moment."""
    path = tmp_path / ".env"
    path.write_bytes(b"old")
    path.chmod(kept)
    seen: list[int] = []
    said = _Seen(b"new")
    said.looks = lambda: seen.extend(
        stat.S_IMODE(one.stat().st_mode) for one in tmp_path.iterdir() if one != path
    )

    await Here().write(_at(path), said, beneath=_at(tmp_path) if beneath else None)

    assert set(seen) == {kept}
    assert (path.read_bytes(), stat.S_IMODE(path.stat().st_mode)) == (b"new", kept)
    assert os.listdir(tmp_path) == [path.name]  # noqa: PTH208


async def test_a_file_written_through_a_link_is_written_where_it_points(
    tmp_path: Path,
) -> None:
    machine = Here()
    real = tmp_path / "real.txt"
    real.write_bytes(b"old")
    (tmp_path / "link.txt").symlink_to(real)

    await machine.write(_at(tmp_path / "link.txt"), b"new")

    assert (tmp_path / "link.txt").is_symlink()
    assert real.read_bytes() == b"new"


async def test_a_directory_is_listed_and_a_path_looked_at_without_following_links(
    tmp_path: Path,
) -> None:
    machine = Here()
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_bytes(b"abc")
    (tmp_path / "to-a").symlink_to("a.txt")
    os.utime(tmp_path / "a.txt", ns=(0, 1_500_000_000))

    listed = {one.name: one for one in await machine.list(_at(tmp_path))}

    assert {name: one.kind for name, one in listed.items()} == {
        "sub": "dir",
        "a.txt": "file",
        "to-a": "link",
    }
    assert listed["a.txt"] == EnvEntry("a.txt", "file", 3, 1.5)
    assert listed["to-a"].target == "a.txt"
    assert await machine.stat(_at(tmp_path / "to-a")) == listed["to-a"]
    with pytest.raises(EnvFileNotFound):
        await machine.list(_at(tmp_path / "missing"))
    with pytest.raises(EnvFileNotFound):
        await machine.stat(_at(tmp_path / "missing"))
    with pytest.raises(EnvError):
        await machine.list(_at(tmp_path / "a.txt"))


async def test_a_path_is_moved_here(tmp_path: Path) -> None:
    machine = Here()
    (tmp_path / "a.txt").write_bytes(b"a")

    await machine.rename(_at(tmp_path / "a.txt"), _at(tmp_path / "b.txt"))

    assert (tmp_path / "b.txt").read_bytes() == b"a"
    with pytest.raises(EnvFileNotFound):
        await machine.rename(_at(tmp_path / "a.txt"), _at(tmp_path / "c.txt"))


async def test_a_terminal_in_a_missing_directory_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(EnvUnavailable):
        await Here().pty(["sh"], _at(tmp_path / "missing"), cols=80, rows=24)


async def test_what_cannot_be_read_says_why(tmp_path: Path) -> None:
    machine = Here()
    (tmp_path / "file").write_text("x")

    with pytest.raises(EnvFileNotFound):
        await machine.read(_at(tmp_path / "missing"))
    with pytest.raises(EnvFileNotFound):
        await machine.read(_at(tmp_path / "file" / "under"))
    with pytest.raises(EnvError):
        await machine.read(_at(tmp_path))


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anywhere")
async def test_what_may_not_be_written_is_permission_denied(tmp_path: Path) -> None:
    machine = Here()
    locked = tmp_path / "locked"
    locked.mkdir(mode=0o500)
    try:
        with pytest.raises(EnvPermissionDenied):
            await machine.write(_at(locked / "x"), b"")
    finally:
        locked.chmod(0o700)


async def test_a_directory_is_made_with_those_above_it(tmp_path: Path) -> None:
    machine = Here()
    (tmp_path / "file").write_text("x")

    await machine.mkdir(_at(tmp_path / "a" / "b"))
    await machine.mkdir(_at(tmp_path / "a" / "b"))

    assert await machine.is_dir(_at(tmp_path / "a" / "b"))
    assert not await machine.is_dir(_at(tmp_path / "file"))
    with pytest.raises(EnvError):
        await machine.mkdir(_at(tmp_path / "file" / "under"))


async def test_a_tree_is_removed_even_where_nobody_may_write_in_it(
    tmp_path: Path,
) -> None:
    machine = Here()
    tree = tmp_path / "tree"
    (tree / "cache").mkdir(parents=True)
    (tree / "cache" / "module.py").write_text("x")
    (tree / "cache").chmod(0o500)
    (tmp_path / "file").write_text("x")

    await machine.remove(_at(tree))
    await machine.remove(_at(tmp_path / "file"))
    await machine.remove(_at(tmp_path / "never"))

    assert not await machine.is_dir(_at(tree))
    with pytest.raises(EnvFileNotFound):
        await machine.read(_at(tmp_path / "file"))


# ------------------------------------------------------------------------------- holds


async def test_a_copy_is_held_against_every_other_holder_until_let_go(
    tmp_path: Path,
) -> None:
    copy = _at(tmp_path / "clones" / "a")
    lock = tmp_path / "clones" / "a.lock"

    held = await Here().claim(copy)
    with pytest.raises(TempCloneBusy):
        await Here().claim(copy)
    held.release(forget=False)
    again = await Here().claim(copy)

    assert lock.exists()
    again.release(forget=True)
    again.release(forget=True)
    assert not lock.exists()
    (await Here().claim(copy)).release(forget=False)


async def test_the_lock_of_a_copy_is_its_users_alone(tmp_path: Path) -> None:
    """Whoever can open it can hold it, and so keep the copy from everybody."""
    was = os.umask(0)
    try:
        held = await Here().claim(_at(tmp_path / "a"))
    finally:
        os.umask(was)

    assert stat.S_IMODE((tmp_path / "a.lock").stat().st_mode) == 0o600
    with pytest.raises(TempCloneBusy):
        await Here().claim(_at(tmp_path / "a"))
    held.release(forget=True)


async def test_a_hold_that_cannot_be_taken_is_an_env_error(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("x")

    with pytest.raises(EnvError, match="could not hold"):
        await Here().claim(_at(tmp_path / "file" / "a"))
