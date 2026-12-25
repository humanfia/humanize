"""`hmz.model.kinds`: a harness and a driver, each named as `-a` and `-e` name it."""

from __future__ import annotations

import pytest

from hmz.daemon._internal.model.kinds import (
    AgentSpec,
    EnvDriverKind,
    HarnessKind,
    where,
)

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
        (HarnessKind.DEVIN, "devin"),
        (HarnessKind.LITELLM, "litellm"),
        (HarnessKind.ACP, "acp"),
    ],
)
def test_a_harness_is_named_as_dash_a_names_it(kind: HarnessKind, name: str) -> None:
    assert kind == name
    assert HarnessKind(name) is kind


def test_what_is_no_harness_id_is_refused() -> None:
    with pytest.raises(ValueError, match="no_pe"):
        HarnessKind("no_pe")


def test_any_harness_drivers_id_is_a_harness() -> None:
    kind = HarnessKind("my-cli")
    assert kind == "my-cli"
    assert kind.value == "my-cli"
    assert kind not in tuple(HarnessKind)
    assert len(HarnessKind) == 16
    assert HarnessKind.CURSOR_AGENT.name == "CURSOR_AGENT"
    assert repr(HarnessKind.CLAUDE) == "<HarnessKind.CLAUDE: 'claude'>"


# ------------------------------------------------------------------------- EnvDriverKind


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        (EnvDriverKind.LOCAL, "local"),
        (EnvDriverKind.SSH, "ssh"),
        (EnvDriverKind.DOCKER, "docker"),
        (EnvDriverKind.SWARM, "swarm"),
        (EnvDriverKind.APPLE_CONTAINER, "apple-container"),
        (EnvDriverKind.SLURM, "slurm"),
    ],
)
def test_a_driver_is_named_as_dash_e_names_it(kind: EnvDriverKind, name: str) -> None:
    assert kind == name
    assert EnvDriverKind(name) is kind


def test_there_are_six_drivers() -> None:
    assert len(EnvDriverKind) == 6


def test_an_unknown_driver_is_refused() -> None:
    with pytest.raises(ValueError, match="apple_container"):
        EnvDriverKind("apple_container")


@pytest.mark.parametrize("name", ["toy", "e2b", "my-cloud"])
def test_any_id_a_driver_package_may_have_is_a_driver(name: str) -> None:
    kind = EnvDriverKind(name)
    assert kind == name
    assert kind.value == name
    assert type(kind.value) is str
    assert kind not in list(EnvDriverKind)


@pytest.mark.parametrize("name", ["", "Toy", "1x", "a b", "apple_container"])
def test_what_no_driver_may_be_called_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="not an env driver id"):
        EnvDriverKind(name)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("local", "", "/x"), "local/x"),
        (("ssh", "[h]", "~/r"), "ssh@[h]/~/r"),
        (("docker", "box", ""), "docker@box"),
        (("docker", "", ""), "docker"),
    ],
)
def test_where_spells_a_place(args: tuple[str, str, str], expected: str) -> None:
    assert where(*args) == expected


@pytest.mark.parametrize(
    ("spec", "written"),
    [
        (
            AgentSpec("a", HarnessKind.CLAUDE, "", "opus", "high", "claude"),
            "a=claude/opus:high",
        ),
        (
            AgentSpec("a", HarnessKind.CODEX, "w", "gpt", "", "codex"),
            "a=codex@w/gpt:auto",
        ),
    ],
)
def test_an_agent_spec_is_written_back(spec: AgentSpec, written: str) -> None:
    assert str(spec) == written
