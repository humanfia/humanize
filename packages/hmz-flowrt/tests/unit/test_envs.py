"""`hmz.flows.envs`: where an environment is, and how its protocols build on one another."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import (
    AcceleratedEnvMixin,
    AcceleratedEnvPoolMixin,
    AppleContainerEnv,
    AppleContainerEnvPool,
    BashEnvMixin,
    ComputeEnvMixin,
    ComputeEnvPoolMixin,
    CPUEnvMixin,
    CPUEnvPoolMixin,
    DockerEnv,
    DockerEnvPool,
    DriverEnv,
    DriverEnvPool,
    Env,
    EnvDriverKind,
    EnvPool,
    FilesEnvMixin,
    GitEnvMixin,
    GitWorktreeEnvMixin,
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


# ------------------------------------------------------- common sets and driver types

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


@pytest.mark.parametrize(
    "mixin", [ScratchDirEnvMixin, TemporaryClonedDirEnvMixin, GitWorktreeEnvMixin]
)
def test_what_makes_a_directory_makes_those_in_it_too(mixin: object) -> None:
    assert SubdirEnvMixin in _mro(mixin)


#: Each of Humanize's own drivers' environment types.
OWN_ENVS: tuple[Any, ...] = (
    LocalEnv,
    SshEnv,
    DockerEnv,
    SwarmEnv,
    AppleContainerEnv,
    SlurmEnv,
)

#: Each of Humanize's own drivers' pool types: every one but local's.
OWN_POOLS: tuple[Any, ...] = (
    SshEnvPool,
    DockerEnvPool,
    SwarmEnvPool,
    AppleContainerEnvPool,
    SlurmEnvPool,
)


def test_a_driver_environment_is_bound_to_none_until_a_flow_says_which() -> None:
    assert DriverEnv.driver == ""
    assert DriverEnvPool.driver == ""
    assert set(_mro(DriverEnv)) >= {Env, *EVERY_MACHINE}
    assert EnvPool in _mro(DriverEnvPool)


def test_every_own_driver_has_its_own_environment_type() -> None:
    assert [env.driver for env in OWN_ENVS] == [
        "",
        *(one for one in EnvDriverKind if one is not EnvDriverKind.LOCAL),
    ]
    for env in OWN_ENVS:
        mro = set(_mro(env))
        assert DriverEnv in mro
        assert mro >= EVERY_MACHINE
        assert (ImageEnvMixin in mro) == (
            env.driver
            in {
                EnvDriverKind.DOCKER,
                EnvDriverKind.SWARM,
                EnvDriverKind.APPLE_CONTAINER,
            }
        )
        assert not {GitEnvMixin, BashEnvMixin, CPUEnvMixin, GPUEnvMixin} & mro


def test_every_own_driver_but_local_has_its_own_pool_type() -> None:
    assert [pool.driver for pool in OWN_POOLS] == [
        one for one in EnvDriverKind if one is not EnvDriverKind.LOCAL
    ]
    for pool in OWN_POOLS:
        mro = set(_mro(pool))
        assert {DriverEnvPool, EnvPool, CPUEnvPoolMixin, MemoryEnvPoolMixin} <= mro
        assert (GPUEnvPoolMixin in mro) == (
            pool.driver != EnvDriverKind.APPLE_CONTAINER
        )


def test_a_flows_own_driver_type_sets_its_id() -> None:
    class Box(DriverEnv, GPUEnvMixin):
        driver = "toy"

    assert Box.driver == "toy"
    assert LocalEnv.driver == ""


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


def test_the_drivers_are_hmz_models_own_class() -> None:
    from hmz.flows._internal import kinds

    assert EnvDriverKind is kinds.EnvDriverKind
