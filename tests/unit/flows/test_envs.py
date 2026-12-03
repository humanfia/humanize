"""`hmz.flows.envs`: where an environment is, and how its protocols build on one another."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.flows import (
    BashEnvMixin,
    Env,
    EnvBackendKind,
    GitEnvMixin,
    LocalEnv,
    RewindableEnvMixin,
    ShellEnvMixin,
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
