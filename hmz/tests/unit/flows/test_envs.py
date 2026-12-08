"""`hmz.flows.envs`: where an environment is, and how its protocols build on one another."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import (
    AcceleratedEnvMixin,
    AcceleratedEnvPoolMixin,
    AppleContainerEnv,
    AppleContainerEnvPool,
    BackendEnv,
    BackendEnvPool,
    BashEnvMixin,
    ComputeEnvMixin,
    ComputeEnvPoolMixin,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    DockerEnv,
    DockerEnvPool,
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
    SlurmEnv,
    SlurmEnvPool,
    SshEnv,
    SshEnvPool,
    SubdirEnvMixin,
    SwarmEnv,
    SwarmEnvPool,
    TemporaryClonedDirEnvMixin,
    WorkspaceEnvMixin,
    current_env,
)

if TYPE_CHECKING:
    from unittest import mock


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


def _mro(protocol: object) -> tuple[type, ...]:
    """A protocol class's bases, which a type checker does not let it be asked for."""
    assert isinstance(protocol, type)
    return protocol.__mro__


#: Each of Humanize's own backends' environment types.
OWN_ENVS: tuple[Any, ...] = (
    LocalEnv,
    SshEnv,
    DockerEnv,
    SwarmEnv,
    AppleContainerEnv,
    SlurmEnv,
)

#: Each of Humanize's own backends' pool types: every one but local's.
OWN_POOLS: tuple[Any, ...] = (
    SshEnvPool,
    DockerEnvPool,
    SwarmEnvPool,
    AppleContainerEnvPool,
    SlurmEnvPool,
)


def test_a_backend_environment_is_bound_to_none_until_a_flow_says_which() -> None:
    assert BackendEnv.backend == ""
    assert BackendEnvPool.backend == ""
    assert set(_mro(BackendEnv)) >= {Env, *EVERY_MACHINE}
    assert EnvPool in _mro(BackendEnvPool)


def test_every_own_backend_has_its_own_environment_type() -> None:
    assert [env.backend for env in OWN_ENVS] == list(EnvBackendKind)
    for env in OWN_ENVS:
        mro = set(_mro(env))
        assert BackendEnv in mro
        assert mro >= EVERY_MACHINE
        assert (ImageEnvMixin in mro) == (
            env.backend
            in {
                EnvBackendKind.DOCKER,
                EnvBackendKind.SWARM,
                EnvBackendKind.APPLE_CONTAINER,
            }
        )
        assert not {GitEnvMixin, BashEnvMixin, CPUEnvMixin, GPUEnvMixin} & mro


def test_every_own_backend_but_local_has_its_own_pool_type() -> None:
    assert [pool.backend for pool in OWN_POOLS] == [
        one for one in EnvBackendKind if one is not EnvBackendKind.LOCAL
    ]
    for pool in OWN_POOLS:
        mro = set(_mro(pool))
        assert {BackendEnvPool, EnvPool, CPUEnvPoolMixin, MemoryEnvPoolMixin} <= mro
        assert (GPUEnvPoolMixin in mro) == (
            pool.backend != EnvBackendKind.APPLE_CONTAINER
        )


def test_a_flows_own_backend_type_sets_its_id() -> None:
    class Box(BackendEnv, GPUEnvMixin):
        backend = "toy"

    assert Box.backend == "toy"
    assert LocalEnv.backend == "local"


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


def test_the_backends_are_hmz_models_own_class() -> None:
    import hmz.model.kinds

    assert EnvBackendKind is hmz.model.kinds.EnvBackendKind
