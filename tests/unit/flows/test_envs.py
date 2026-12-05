"""`hmz.flows.envs`: where an environment is, and how its protocols build on one another."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.flows import (
    ENV_BACKENDS,
    ENV_POOL_BACKENDS,
    AcceleratedEnvMixin,
    AcceleratedEnvPoolMixin,
    BashEnvMixin,
    ComputeEnvMixin,
    ComputeEnvPoolMixin,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    Env,
    EnvBackendKind,
    EnvPool,
    FilesEnvMixin,
    GitEnvMixin,
    GPUEnvMixin,
    GPUEnvPoolMixin,
    ImageEnvMixin,
    LocalEnv,
    MemoryEnvMixin,
    MemoryEnvPoolMixin,
    RepoEnvMixin,
    RewindableEnvMixin,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
    WorkspaceEnvMixin,
    current_env,
)

if TYPE_CHECKING:
    from unittest import mock


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        (EnvBackendKind.LOCAL, "local"),
        (EnvBackendKind.SSH, "ssh"),
        (EnvBackendKind.DOCKER, "docker"),
        (EnvBackendKind.SWARM, "swarm"),
        (EnvBackendKind.APPLE_CONTAINER, "apple-container"),
        (EnvBackendKind.SLURM, "slurm"),
    ],
)
def test_a_backend_is_named_as_dash_e_names_it(kind: EnvBackendKind, name: str) -> None:
    assert kind == name
    assert EnvBackendKind(name) is kind


def test_there_are_six_backends() -> None:
    assert len(EnvBackendKind) == 6


def test_an_unknown_backend_is_refused() -> None:
    with pytest.raises(ValueError, match="apple_container"):
        EnvBackendKind("apple_container")


@pytest.mark.parametrize(
    ("protocol", "base"),
    [
        (LocalEnv, Env),
        (BashEnvMixin, ShellEnvMixin),
        (GitEnvMixin, RewindableEnvMixin),
    ],
)
def test_a_protocol_builds_on_what_it_widens(protocol: type, base: type) -> None:
    assert base in protocol.__mro__


def test_the_default_environment_is_the_runtimes(engine: mock.Mock) -> None:
    assert current_env() is engine.current_env.return_value
    engine.current_env.assert_called_once_with()


def test_an_environment_is_a_context_manager() -> None:
    assert {"__enter__", "__exit__"} <= set(dir(Env))


# ------------------------------------------------------- common sets and backend types

EVERY_MACHINE = {
    ShellEnvMixin,
    FilesEnvMixin,
    SubdirEnvMixin,
    TemporaryClonedDirEnvMixin,
    ScratchDirEnvMixin,
}


def test_every_backend_has_its_own_environment_type() -> None:
    assert set(ENV_BACKENDS) == set(EnvBackendKind)
    for kind, env in ENV_BACKENDS.items():
        mro = set(env.__mro__)
        assert Env in mro
        assert mro >= EVERY_MACHINE
        assert (ImageEnvMixin in mro) == (
            kind
            in {
                EnvBackendKind.DOCKER,
                EnvBackendKind.SWARM,
                EnvBackendKind.APPLE_CONTAINER,
            }
        )
        assert not {GitEnvMixin, BashEnvMixin, CPUEnvMixin, GPUEnvMixin} & mro
    assert ENV_BACKENDS[EnvBackendKind.LOCAL] is LocalEnv


def test_every_backend_but_local_has_its_own_pool_type() -> None:
    assert set(ENV_POOL_BACKENDS) == set(EnvBackendKind) - {EnvBackendKind.LOCAL}
    for kind, pool in ENV_POOL_BACKENDS.items():
        mro = set(pool.__mro__)
        assert {EnvPool, CPUEnvPoolMixin, MemoryEnvPoolMixin} <= mro
        assert (GPUEnvPoolMixin in mro) == (kind is not EnvBackendKind.APPLE_CONTAINER)


@pytest.mark.parametrize(
    ("common", "parts"),
    [
        (WorkspaceEnvMixin, {ShellEnvMixin, FilesEnvMixin}),
        (RepoEnvMixin, {ShellEnvMixin, FilesEnvMixin, GitEnvMixin}),
        (ComputeEnvMixin, {CPUEnvMixin, MemoryEnvMixin}),
        (AcceleratedEnvMixin, {CPUEnvMixin, MemoryEnvMixin, GPUEnvMixin}),
        (ComputeEnvPoolMixin, {CPUEnvPoolMixin, MemoryEnvPoolMixin}),
        (
            AcceleratedEnvPoolMixin,
            {CPUEnvPoolMixin, MemoryEnvPoolMixin, GPUEnvPoolMixin},
        ),
    ],
)
def test_a_common_set_is_its_parts(common: type, parts: set[type]) -> None:
    assert parts <= set(common.__mro__)
