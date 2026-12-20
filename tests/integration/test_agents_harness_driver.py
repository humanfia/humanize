"""A harness driver installed from a project, driving a stand-in CLI.

The driver is the worked example of `docs/builder/harness-drivers.md`,
`e2e/harnessdrivers/echo-cli/`, installed from the project's `.hmz/harnessdrivers/`.
The CLI it drives is a stand-in on PATH. Everything that asks
which harness is which -- `driver`, the profiles, the flow API's tables, the model lister --
answers it from the driver, and nothing of Humanize's own tables names it.

And what every harness of Humanize's own is held to: it is a built-in harness driver, which
the flow API's constants and protocols for it agree with.
"""

from __future__ import annotations

import dataclasses
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import backends, harnessed, models, statepaths
from hmz.coganchor.agents import AgentConfig, driver
from hmz.coganchor.agents.base import identifying
from hmz.flows import (
    HARNESS_AGENTS,
    REFLECTIVE_MODES,
    ForkInPlaceAgentMixin,
    HarnessKind,
)
from hmz.runtime import harnessdriving
from hmz.runtime.flowing.manifest import HarnessDriver, scan
from hmz.runtime.flowing.spi import (
    AGENT_MIXINS,
    HARNESS_CAPABILITIES,
    harness_of,
    nowhere,
)
from tests.support.doubles_agents import kinds, standins

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.support.doubles_agents import Standins

#: The worked example, as the guide prints it.
EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "e2e"
    / "harnessdrivers"
    / "echo-cli"
)

#: Humanize's own harness drivers, one directory apiece.
BUILTIN = Path(harnessdriving.builtin())

#: What each of them says of itself, by its id.
MANIFESTS: dict[str, HarnessDriver] = {
    one.manifest.id: one.manifest
    for one in scan(BUILTIN, ("harness-driver",))[0]
    if isinstance(one.manifest, HarnessDriver)
}

#: Their ids.
BUILTIN_IDS = sorted(MANIFESTS)

#: Every module of every one of them, by its whole dotted name.
BUILTIN_MODULES = sorted(
    "hmz.harnessdrivers.builtin."
    + ".".join(one.relative_to(BUILTIN).with_suffix("").parts)
    for one in BUILTIN.glob("*/*.py")
    if one.name != "__init__.py"
)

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
    harnessdriving.install(str(project / ".hmz" / "harnessdrivers" / "echo-cli"))
    yield held
    harnessdriving.forget()
    sys.modules.pop("echo_cli_driver", None)


def test_backend_queries_use_only_the_installed_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / ".hmz" / "harnessdrivers" / "echo-cli"
    shutil.copytree(EXAMPLE, source)
    module = source / "echo_cli_driver.py"
    marker = tmp_path / "imported"
    with module.open("a") as out:
        out.write(
            f"\nfrom pathlib import Path\nPath({str(marker)!r}).write_text('first')\n"
        )

    assert backends.named("echo") is None
    assert not marker.exists()
    with pytest.raises(ValueError, match="driver harness install"):
        backends.read("worker=echo/echo-small")

    harnessdriving.install(str(source))
    module.write_text(module.read_text().replace("'first'", "'edited'"))

    # Fresh processes so the per-process cache cannot mask a reference to the source.
    def query() -> str:
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from hmz.coganchor.backends import named; assert named('echo')",
            ],
            check=True,
            timeout=30,
        )
        return marker.read_text()

    assert query() == "first"
    harnessdriving.install(str(source))
    assert query() == "edited"


def test_the_driver_is_found_by_its_id_and_its_alias(echo: Standins) -> None:
    del echo
    (found,) = [
        one for one in harnessdriving.found().harnesses if one.origin != "builtin"
    ]
    assert (found.id, found.origin) == ("echo-cli", "user")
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
    harnessdriving.install(str(broken))
    with pytest.raises(ValueError, match="broken"):
        driver("broken")
    assert backends.named("broken") is None
    assert backends.named("echo") is not None


def test_every_constant_of_harness_kind_is_a_builtin_driver_and_each_driver_one() -> (
    None
):
    """`HarnessKind`'s constants are the flow API's names for the built-in drivers, no more."""
    assert {str(one) for one in HarnessKind} == set(BUILTIN_IDS)
    for one in HarnessKind:
        assert harness_of(str(one)) is one


@pytest.mark.parametrize("kind", list(HarnessKind), ids=str)
def test_each_harness_protocol_serves_what_its_driver_says(kind: HarnessKind) -> None:
    """A protocol of `hmz.flows` written for a built-in is its `hmz.toml`, not a second say."""
    said = MANIFESTS[str(kind)]
    protocol = HARNESS_AGENTS[kind]
    assert getattr(protocol, "driver", "") == str(kind)
    mixins = set(AGENT_MIXINS.values())
    # A mixin named brings every mixin it is made of: `fork` is a `fork-in-place` too.
    assert {one for one in protocol.__mro__ if one in mixins} == {
        each
        for one in said.driver.agent_mixins
        for each in AGENT_MIXINS[one].__mro__
        if each in mixins
    }
    assert REFLECTIVE_MODES[kind] == frozenset(said.driver.reflective)
    assert nowhere(str(kind)) is not said.driver.environment


@pytest.mark.parametrize("name", BUILTIN_IDS)
def test_a_builtin_agent_is_built_as_a_flow_session_builds_it(name: str) -> None:
    """`FlowHarness` builds every session's agent as `kind(config, name=...)`."""
    built = harnessed.driven(name)
    assert built is not None
    config = built.config(
        model="", effort="", provider="", nous="", **identifying(built.config, name)
    )
    assert built.agent(config, name="coder").id == "coder"


@pytest.mark.parametrize("kind", list(HarnessKind), ids=str)
def test_no_builtin_drivers_config_takes_a_setting_every_agent_has_for_its_own(
    kind: HarnessKind,
) -> None:
    """A driver's own option never shares its name with a setting of every agent's.

    What a driver's option is set to would be read as the common setting, and the common
    setting as the driver's option: Grok Build's `sandbox` profile once read the backend
    Ai-chan's fence is pinned to.
    """
    _, made = driver(str(kind))
    own = {one.name: one for one in dataclasses.fields(made)}
    assert [
        one.name for one in dataclasses.fields(AgentConfig) if own[one.name] is not one
    ] == []


def test_the_harnesses_are_offered_in_the_order_their_drivers_give() -> None:
    by_order = sorted(MANIFESTS.values(), key=lambda one: (one.driver.order, one.id))
    assert [one.name for one in backends.harnesses()] == [one.id for one in by_order]
    assert backends.harnesses()[0].name == "claude"


@pytest.mark.parametrize("name", BUILTIN_IDS)
def test_what_a_builtin_keeps_on_this_machine_is_under_the_home(name: str) -> None:
    mirrored = harnessed.capable(name, harnessed.CanMirror)
    if mirrored is None:
        return
    paths = mirrored.mirroring().state_paths
    assert all(one.startswith("~/") for one in paths)
    assert statepaths.profile_for(name).state_paths == paths


@pytest.mark.parametrize("example", ["hmz.toml", "echo_cli_driver.py"])
def test_the_guide_prints_the_example_as_it_runs(example: str) -> None:
    guide = EXAMPLE.parents[3] / "docs" / "builder" / "harness-drivers.md"
    assert (EXAMPLE / example).read_text().rstrip("\n") in guide.read_text()


def test_every_harness_humanize_ships_is_a_builtin_driver() -> None:
    builtin = [one for one in backends.harnesses() if one.name in MANIFESTS]
    assert sorted(one.name for one in builtin) == BUILTIN_IDS


@pytest.mark.parametrize("module", BUILTIN_MODULES)
def test_every_builtin_harness_is_listed_after_one_of_their_modules_is_imported_first(
    module: str, tmp_path: Path
) -> None:
    """Importing a driver's own module first imports the engine against no driver loaded yet.

    Nothing the engine imports may load the drivers while it is half there -- a driver loaded
    then is refused, and the refusal kept -- so every harness is still listed afterwards.
    """
    env = {
        **os.environ,
        **{
            name: str(tmp_path / name.lower())
            for name in (
                "XDG_CONFIG_HOME",
                "XDG_DATA_HOME",
                "XDG_STATE_HOME",
                "XDG_CACHE_HOME",
            )
        },
    }
    said = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                f"import {module}\n"
                "from hmz.coganchor import backends\n"
                "print(' '.join(sorted(one.name for one in backends.profiles())))\n"
            ),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert said.returncode == 0, said.stderr
    assert "will not load" not in said.stderr
    assert set(said.stdout.split()) >= set(BUILTIN_IDS)


@pytest.mark.parametrize("name", BUILTIN_IDS)
def test_every_builtin_profile_is_well_formed_and_takes_its_own_ladder(
    name: str,
) -> None:
    profile = backends.named(name)
    assert profile is not None
    assert profile.name == name
    assert name in profile.aliases
    assert profile.home_dir or name == "acp"
    assert not profile.home_dir.startswith(("/", "~"))
    assert len(set(profile.efforts)) == len(profile.efforts)
    assert set(profile.beyond) <= set(profile.efforts)
    assert profile.silence > 0
    assert all("{ident}" in one for one in profile.logs)
    assert not profile.endpoint or profile.endpoint in profile.accounts()
    assert all(one.fault in backends.FAULTS for one in profile.signs)
    for way in profile.ways:
        assert way.name
        assert way.about
    for rung in profile.efforts:
        assert profile.takes(rung)
