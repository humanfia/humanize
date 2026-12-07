"""`hmz.model.kinds`: a harness and a backend, each named as `-a` and `-e` name it."""

from __future__ import annotations

import pytest

from hmz.model.kinds import EnvBackendKind, HarnessKind

# ---------------------------------------------------------------------------- HarnessKind


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        (HarnessKind.CLAUDE, "claude"),
        (HarnessKind.CODEX, "codex"),
        (HarnessKind.CURSOR_AGENT, "cursor-agent"),
        (HarnessKind.OPENCODE, "opencode"),
        (HarnessKind.MIMO, "mimo"),
        (HarnessKind.MCODE, "mcode"),
        (HarnessKind.QWEN, "qwen"),
        (HarnessKind.KIMI, "kimi"),
        (HarnessKind.GROK, "grok"),
        (HarnessKind.PI, "pi"),
        (HarnessKind.OMP, "omp"),
        (HarnessKind.AGY, "agy"),
        (HarnessKind.DSH, "dsh"),
        (HarnessKind.LITELLM, "litellm"),
        (HarnessKind.ACP, "acp"),
    ],
)
def test_a_harness_is_named_as_dash_a_names_it(kind: HarnessKind, name: str) -> None:
    assert kind == name
    assert HarnessKind(name) is kind


def test_an_unknown_harness_is_refused() -> None:
    with pytest.raises(ValueError, match="nope"):
        HarnessKind("nope")


# ------------------------------------------------------------------------- EnvBackendKind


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
