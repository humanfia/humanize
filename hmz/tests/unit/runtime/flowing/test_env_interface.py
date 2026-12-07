"""What a flow does with an environment: run, derive, release -- and what it may not."""

from __future__ import annotations

import collections.abc
from typing import Any, cast

import pytest

from hmz.flows import (
    BashEnvMixin,
    CapabilityMissing,
    CapabilityNotGranted,
    Env,
    EnvCommandFailed,
    ExecResult,
    FilesEnvMixin,
    GitWorktreeEnvMixin,
    LocalEnv,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
    flow,
)
from hmz.runtime.flowing.fakes import run_fake


class Repo(
    LocalEnv,
    BashEnvMixin,
    FilesEnvMixin,
    GitWorktreeEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
): ...


class Notes(Env, FilesEnvMixin, SubdirEnvMixin): ...


class Plain(LocalEnv, ShellEnvMixin): ...


class Shell(Env, ShellEnvMixin): ...


async def test_a_command_answers_a_result_that_reads_as_a_tuple() -> None:
    @flow
    async def ran(task: str, repo: Repo) -> list[Any]:
        result = await repo.exec(["echo", "hi"])
        code, out, _ = result
        failed = await repo.exec(["false"])
        with pytest.raises(EnvCommandFailed) as raised:
            await repo.exec(["false"], check=True)
        shelled = await repo.shell("echo there")
        return [
            type(result) is ExecResult,
            code,
            out == result.stdout,
            failed.returncode,
            raised.value.returncode,
            type(shelled) is ExecResult,
        ]

    assert await run_fake(ran) == [True, 0, True, 1, 1, True]


async def test_a_derive_is_a_coroutine_or_a_block_that_releases() -> None:
    @flow
    async def derived(task: str, repo: Repo) -> list[Any]:
        pending = repo.derive_scratch("s")
        assert isinstance(pending, collections.abc.Coroutine)
        pending.close()
        driver = cast("Any", repo).driver
        before = list(driver.scratches)
        async with repo.derive_scratch("t") as scratch:
            await scratch.write("x", b"1")
            inside = list(driver.scratches)
        after = list(driver.scratches)
        tree = await repo.derive_worktree(ref="main")
        await tree.release()
        return [before, inside, after, await tree.snapshots() == []]

    before, inside, after, _ = await run_fake(derived)
    assert before == after == []
    assert inside == ["t"]


async def test_a_scratch_directory_is_typed_as_asked_and_never_as_git() -> None:
    @flow
    async def typed(task: str, repo: Repo) -> list[Any]:
        notes = await repo.derive_scratch("n", as_=Notes)
        sub = await notes.derive_subdir(subdir="deeper")
        await sub.write("x", b"1")
        with pytest.raises(CapabilityNotGranted):
            await cast("Any", notes).exec(["true"])
        with pytest.raises(CapabilityMissing, match="no git repository"):
            await repo.derive_scratch("g", as_=Repo)
        return [type(notes).__name__]

    assert await run_fake(typed) == ["EnvView"]


async def test_derive_subdir_needs_its_mixin() -> None:
    @flow
    async def bare(task: str, repo: Repo) -> None:
        shell = await repo.derive_scratch("b", as_=Shell)
        with pytest.raises(CapabilityNotGranted, match="SubdirEnvMixin"):
            await cast("Any", shell).derive_subdir(subdir="x")

    await run_fake(bare)


async def test_the_workspace_is_granted_what_every_machine_serves() -> None:
    @flow
    async def plain(task: str, here: Plain) -> bool:
        async with here.derive_subdir(subdir="x") as sub:
            await sub.write("y", b"1")
        return True

    assert await run_fake(plain)


def test_the_mixins_that_derive_a_directory_derive_subdirectories_too() -> None:
    for mixin in (ScratchDirEnvMixin, TemporaryClonedDirEnvMixin, GitWorktreeEnvMixin):
        assert SubdirEnvMixin in cast("type", mixin).__mro__
