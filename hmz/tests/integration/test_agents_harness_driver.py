"""A harness driver found in a project, and driving its stand-in CLI as Humanize's own are driven.

The driver is the worked example of `docs/builder/harness-drivers.md`,
`e2e/harnessdrivers/echo-cli/`, copied into the project's `.hmz/harnessdrivers/` as a
person would put one there; the CLI it drives is a stand-in on PATH. Everything that asks
which harness is which -- `driver`, the profiles, the flow API's tables, the model lister --
answers it from the driver, and nothing of Humanize's own tables names it.

And the invariant every harness moved into a driver of Humanize's own relies on: no id is
both a builtin harness driver and an entry of any legacy table.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import backends, harnessed, models
from hmz.coganchor.agents import DRIVEN, driver
from hmz.flows import (
    HARNESS_AGENTS,
    REFLECTIVE_MODES,
    ForkInPlaceAgentMixin,
    HarnessKind,
)
from hmz.runtime import harnessdriving
from hmz.runtime.flowing.manifest import scan
from hmz.runtime.flowing.spi import HARNESS_CAPABILITIES, harness_of, nowhere
from tests.integration.doubles_agents import kinds, standins

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.integration.doubles_agents import Standins

#: The worked example, as the guide prints it.
EXAMPLE = Path(__file__).resolve().parents[3] / "e2e" / "harnessdrivers" / "echo-cli"

#: The stand-in `echo-cli`: a prompt on stdin, one JSON line out.
ECHO = r"""
args = sys.argv[1:]
if "--list-models" in args:
    note()
    print("echo-small")
    print("echo-large")
    sys.exit(0)
said = sys.stdin.read()
note(said)
session = args[args.index("--resume") + 1] if "--resume" in args else "echo-0001"
out({"session": session, "answer": said.strip(), "tokens": 3})
"""


@pytest.fixture
def echo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Standins]:
    """The example in this project's `.hmz/harnessdrivers/`, and `echo-cli` on PATH."""
    held = standins(tmp_path, monkeypatch)
    held.install("echo-cli", ECHO)
    project = tmp_path / "project"
    shutil.copytree(EXAMPLE, project / ".hmz" / "harnessdrivers" / "echo-cli")
    monkeypatch.chdir(project)
    for name in (
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "XDG_CONFIG_HOME",
    ):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    harnessdriving.forget()
    yield held
    harnessdriving.forget()
    sys.modules.pop("echo_cli_driver", None)


def test_the_driver_is_found_by_its_id_and_its_alias(echo: Standins) -> None:
    del echo
    # Beside Humanize's own, which are found wherever a driver is looked for.
    (found,) = [
        one for one in harnessdriving.found().harnesses if one.origin != "builtin"
    ]
    assert (found.id, found.origin) == ("echo-cli", "local")
    assert harnessed.find("echo") == harnessed.find("echo-cli")
    agent, config = driver("echo")
    assert agent.__name__ == "EchoCliAgent"
    assert config.__name__ == "EchoCliConfig"


def test_its_profile_is_one_of_the_backends(echo: Standins) -> None:
    del echo
    profile = backends.named("echo")
    assert profile is not None
    assert profile.name == "echo-cli"
    assert [one.name for one in backends.profiles()][-1] == "echo-cli"
    assert "echo-cli" not in DRIVEN


def test_a_session_is_driven_turn_after_turn(echo: Standins) -> None:
    agent_class, config_class = driver("echo-cli")
    agent = agent_class(config_class(model="echo-small", effort="high"))
    session = agent.new()

    said = list(session.stream("hello"))
    assert kinds(said) == ["result"]
    assert said[-1].text == "hello"
    assert session("again") == "again"

    first, second = echo.calls("echo-cli")
    assert first.flag("--model") == "echo-small"
    assert first.flag("--resume") is None
    assert second.flag("--resume") == "echo-0001"
    assert agent.backend == "echo-cli"


def test_it_says_which_models_it_runs(echo: Standins) -> None:
    del echo
    # The suite starts no CLI through `models.ask`: what it asks with is the driver's.
    lister = harnessed.capable("echo", harnessed.CanListModels)
    profile = backends.named("echo")
    assert lister is not None
    assert profile is not None
    asked = lister.listing().read(profile, lambda *_, **__: "echo-small\necho-large\n")
    assert [one.name for one in asked] == ["echo-small", "echo-large"]
    assert asked[0].efforts == ("high", "low")
    assert models.offered("echo") == ()


def test_the_flow_api_reads_what_its_manifest_serves(echo: Standins) -> None:
    del echo
    kind = harness_of("echo")
    assert kind == HarnessKind("echo-cli")
    assert kind not in tuple(HarnessKind)
    assert HARNESS_CAPABILITIES[kind] == frozenset({ForkInPlaceAgentMixin})
    assert REFLECTIVE_MODES[kind] == frozenset({"cli", "mcp"})
    assert getattr(HARNESS_AGENTS[kind], "driver", "") == "echo-cli"
    assert not nowhere("echo-cli")
    assert harness_of("my-added-cli") is HarnessKind.ACP


def test_a_driver_that_will_not_load_is_said_and_left_out(
    echo: Standins, tmp_path: Path
) -> None:
    del echo
    broken = tmp_path / "project" / ".hmz" / "harnessdrivers" / "broken"
    broken.mkdir(parents=True)
    (broken / "hmz.toml").write_text(
        'format = "0"\ntype = "harness-driver"\nid = "broken"\nname = "Broken"\n'
        '[driver]\nobject = "broken_driver_nowhere:Nothing"\n',
        encoding="utf-8",
    )
    harnessdriving.forget()
    with pytest.raises(ValueError, match="broken"):
        driver("broken")
    assert backends.named("broken") is None
    assert backends.named("echo") is not None


def test_no_harness_is_both_a_builtin_driver_and_a_legacy_entry() -> None:
    """The invariant a harness moved into a driver of Humanize's own relies on.

    Moving one is adding its driver under `hmz/src/hmz/harnessdrivers/builtin/` and deleting
    every entry it had in these tables; one left behind would answer nothing, the driver
    being asked first, and would rot there.
    """
    from hmz.coganchor import gateway, statepaths
    from hmz.runtime.doing import adopting, installed
    from hmz.runtime.flowing import harnesses, spi
    from hmz.runtime.tracing import collector
    from hmz.runtime.watching import tally

    found, _ = scan(harnessdriving.builtin(), ("harness-driver",))
    builtin = {name for one in found for name in getattr(one.manifest, "names", ())}
    legacy: dict[str, set[str]] = {
        "agents.DRIVEN": set(DRIVEN),
        "backends.PROFILES": {
            name for one in backends.PROFILES for name in one.aliases
        },
        "collector._READERS": set(vars(collector)["_READERS"]),
        "models._READING": set(vars(models)["_READING"]),
        "models._ADVISORY": set(vars(models)["_ADVISORY"]),
        "models._UNLADDERED": set(vars(models)["_UNLADDERED"]),
        "tally._KINDS": set(vars(tally)["_KINDS"]),
        "tally._EVERYWHERE": set(vars(tally)["_EVERYWHERE"]),
        "adopting.HARNESSES": set(adopting.HARNESSES),
        "adopting.CARRIED": set(adopting.CARRIED),
        "adopting._LAID": set(vars(adopting)["_LAID"]),
        "adopting._STORED": set(vars(adopting)["_STORED"]),
        "adopting._PLACED": set(vars(adopting)["_PLACED"]),
        "adopting._PACKAGES": set(vars(adopting)["_PACKAGES"]),
        "installed._EXTRAS": set(vars(installed)["_EXTRAS"]),
        "installed._LINES": set(vars(installed)["_LINES"]),
        "statepaths.PROFILES": {one.name for one in statepaths.PROFILES},
        "gateway._VERSIONED_FOR": set(vars(gateway)["_VERSIONED_FOR"]),
        "harnesses._PACKAGES": set(vars(harnesses)["_PACKAGES"]),
        "harnesses._REASONLESS": {str(one) for one in vars(harnesses)["_REASONLESS"]},
        "spi._NOWHERE": {str(one) for one in vars(spi)["_NOWHERE"]},
    }
    both = {
        table: sorted(names & builtin)
        for table, names in legacy.items()
        if names & builtin
    }
    assert not both, (
        f"these harnesses are builtin drivers and still in legacy tables: {both}"
    )


@pytest.mark.parametrize("example", ["hmz.toml", "echo_cli_driver.py"])
def test_the_guide_prints_the_example_as_it_runs(example: str) -> None:
    guide = EXAMPLE.parents[2] / "docs" / "builder" / "harness-drivers.md"
    assert (EXAMPLE / example).read_text().rstrip("\n") in guide.read_text()
