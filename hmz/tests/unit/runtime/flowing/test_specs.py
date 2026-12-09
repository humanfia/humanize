"""What `-a` and `-e` say: `hmz.runtime.flowing.specs`, with coganchor's store mocked."""

from __future__ import annotations

from pathlib import PurePosixPath
from types import SimpleNamespace
from typing import Any

import pytest

from hmz.coganchor import backends, nous
from hmz.coganchor.machines import store
from hmz.flows import EnvDriverKind, HarnessKind
from hmz.model import AgentSpecError, EnvSpecError
from hmz.runtime.envdriving import Found, known
from hmz.runtime.flowing.specs import (
    AgentSpec,
    EnvSpec,
    fallbacks,
    parse_agents,
    parse_envs,
    spelled,
    where,
)


class Saved:
    """The runtimes coganchor's store holds, as a test writes them down."""

    def __init__(self) -> None:
        self.runtimes: dict[tuple[str, str], Any] = {}
        self.lists: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {}

    def save(self, driver: str, name: str, workdir: str = "") -> None:
        self.runtimes[driver, name] = SimpleNamespace(workdir=workdir)


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> Saved:
    held = Saved()

    def is_saved(driver: str, name: str) -> bool:
        if name.startswith("!"):
            raise ValueError(name)
        return (driver, name) in held.runtimes

    monkeypatch.setattr(store, "saved", is_saved)

    def find(driver: str, name: str) -> Any:
        return held.runtimes.get((driver, name))

    def fallbacks(driver: str, name: str) -> tuple[tuple[str, str], ...]:
        return held.lists.get((driver, name), ())

    def respelled(spec: str) -> str:
        return f"<{spec}>"

    def workdir_of(driver: str, name: str) -> str:
        found = held.runtimes.get((driver, name))
        return found.workdir if found is not None else ""

    monkeypatch.setattr(store, "find", find)
    monkeypatch.setattr(store, "fallbacks", fallbacks)
    monkeypatch.setattr(store, "respelled", respelled)
    monkeypatch.setattr(store, "workdir_of", workdir_of)
    return held


def package(
    id_: str, *, here: bool = False, address: str | None = None
) -> SimpleNamespace:
    """An env driver found as a package, as far as what it serves."""
    return SimpleNamespace(
        id=id_,
        manifest=SimpleNamespace(
            driver=SimpleNamespace(
                env_mixins=("cpu",), pool="none", here_default=here, address=address
            )
        ),
    )


#: The ssh driver, as its package says what it takes in brackets.
SSH = package(
    "ssh",
    address=r"(?:[A-Za-z0-9_][A-Za-z0-9._%+-]*@)?[A-Za-z0-9_][A-Za-z0-9._-]*(?::[0-9]{1,5})?",
)


#: The slurm driver: a job asked of the cluster's defaults where no runtime is named.
SLURM = package("slurm", here=True)

#: Humanize's own other drivers, each with a default here: this machine, docker's daemon
#: here and the swarm this machine manages.
HERE = (
    package("local", here=True),
    package("docker", here=True),
    package("swarm", here=True),
)


@pytest.fixture(autouse=True)
def ssh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Humanize's own drivers, the packages found."""
    found = Found((SSH, SLURM, *HERE))  # pyright: ignore[reportArgumentType]
    monkeypatch.setattr(known, "drivers", lambda: found)


@pytest.fixture
def toys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two env drivers found as packages: `toy`, with a default here, and `far`, without."""
    found = Found((package("toy", here=True), package("far"), SSH, SLURM, *HERE))  # pyright: ignore[reportArgumentType]
    monkeypatch.setattr(known, "drivers", lambda: found)


# ------------------------------------------------------------------------------- -e


@pytest.mark.parametrize(
    ("value", "driver", "provider", "workdir"),
    [
        ("repo=local/tmp/x", EnvDriverKind.LOCAL, "", "/tmp/x"),
        ("box=docker/srv/x", EnvDriverKind.DOCKER, "", "/srv/x"),
        ("job=slurm/lustre/x", EnvDriverKind.SLURM, "", "/lustre/x"),
        (
            "far=ssh@[me@far.host:2222]/srv/x",
            EnvDriverKind.SSH,
            "[me@far.host:2222]",
            "/srv/x",
        ),
        ("far=ssh@[alias]/~/repo", EnvDriverKind.SSH, "[alias]", "~/repo"),
        (" r = local/x ", EnvDriverKind.LOCAL, "", "/x"),
    ],
)
def test_parse_envs_reads_places_nobody_saved(
    saved: Saved, value: str, driver: EnvDriverKind, provider: str, workdir: str
) -> None:
    del saved
    (spec,) = parse_envs([value])
    assert (spec.driver, spec.provider, spec.workdir) == (
        driver,
        provider,
        PurePosixPath(workdir),
    )


def test_parse_envs_reads_a_saved_runtime_and_its_workdir(saved: Saved) -> None:
    saved.save("ssh", "gpu", "/home/me/repo")
    saved.save("docker", "box", "srv")
    saved.save("slurm", "hpc", "/lustre/me")
    specs = parse_envs(["a=ssh@gpu", "b=ssh@gpu/elsewhere,c=docker@box", "d=slurm@hpc"])
    assert [(one.role, one.provider, str(one.workdir)) for one in specs] == [
        ("a", "gpu", "/home/me/repo"),
        ("b", "gpu", "/elsewhere"),
        ("c", "box", "/srv"),
        ("d", "hpc", "/lustre/me"),
    ]


def test_an_env_spec_is_written_back_as_it_was_read(saved: Saved) -> None:
    del saved
    (spec,) = parse_envs(["far=ssh@[me@host]/srv/x"])
    assert str(spec) == "far=ssh@[me@host]/srv/x"
    assert str(EnvSpec("r", EnvDriverKind.LOCAL, "", PurePosixPath("/x"))) == (
        "r=local/x"
    )


@pytest.mark.parametrize(
    ("value", "says"),
    [
        ("nothing", "expected"),
        ("1x=local/x", "not an identifier"),
        ("r=cloud/x", "not a driver"),
        ("r=local@/x", "local takes no provider"),
        ("r=docker@/x", "only before a provider"),
        ("r=docker@[host]/x", "docker takes no machine nobody saved"),
        ("r=ssh@[-oProxy]/x", "not an address ssh takes"),
        ("r=ssh/x", r"ssh has nothing on this machine.*ssh@\[<address>\]"),
        ("r=ssh@gpu/x", r"no ssh runtime is saved as 'gpu'; write r=ssh@\[gpu\]/x"),
        ("r=ssh@!bad/x", "no ssh runtime is saved"),
        ("r=docker@local/x", "names no provider"),
        ("r=slurm@local/x", "names no provider"),
        ("r=slurm@[host]/x", "slurm takes no machine nobody saved"),
        ("r=docker@other/x", "no docker runtime is saved"),
        ("r=docker@a]b/x", "expected"),
        ("r=local", "may be left off"),
        ("r=local/x,r=local/y", "given twice"),
    ],
)
def test_parse_envs_refuses(saved: Saved, value: str, says: str) -> None:
    del saved
    with pytest.raises(EnvSpecError, match=says):
        parse_envs([value])


def test_parse_envs_takes_any_driver_there_is(saved: Saved, toys: None) -> None:
    del toys
    saved.save("far", "box", "/srv")
    here, far = parse_envs(["a=toy/x", "b=far@box"])
    assert (here.driver, here.provider, here.workdir) == (
        "toy",
        "",
        PurePosixPath("/x"),
    )
    assert (far.driver, far.provider, far.workdir) == (
        "far",
        "box",
        PurePosixPath("/srv"),
    )
    assert type(here.driver) is EnvDriverKind


@pytest.mark.parametrize(
    ("value", "says"),
    [
        ("r=nope/x", r"'nope' is not a driver; one of docker, far, "),
        ("r=far/x", "far has nothing on this machine; name a runtime"),
        (
            "r=far@box/x",
            (
                "no far runtime is saved as 'box'; save one on the runtimes page "
                "of /settings$"
            ),
        ),
        ("r=toy@local/x", "toy on this machine names no provider"),
    ],
)
def test_parse_envs_refuses_what_a_driver_found_does_not_take(
    saved: Saved, toys: None, value: str, says: str
) -> None:
    del saved, toys
    with pytest.raises(EnvSpecError, match=says):
        parse_envs([value])


def test_fallbacks_skip_a_driver_there_is_none_of(saved: Saved, toys: None) -> None:
    del toys
    saved.lists["docker", "box"] = (("gone", "x"), ("toy", "local"), ("far", "y"))
    saved.save("docker", "box")
    (spec,) = parse_envs(["r=docker@box/w"])
    assert [(one.driver, one.provider) for one in fallbacks(spec)] == [
        ("toy", ""),
        ("far", "y"),
    ]


def test_parse_envs_refuses_an_empty_item(saved: Saved) -> None:
    del saved
    with pytest.raises(EnvSpecError, match="empty"):
        parse_envs([""])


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


def test_spelled_is_where_as_the_store_respells_it(saved: Saved) -> None:
    del saved
    assert spelled("docker", "local", "/x") == "<docker@local/x>"


def test_fallbacks_follow_the_saved_list(saved: Saved) -> None:
    saved.save("ssh", "gpu", "/w")
    saved.save("docker", "box", "/box")
    saved.lists["ssh", "gpu"] = (
        ("docker", "box"),
        ("docker", "local"),
        ("nonsense", "x"),
        ("ssh", "spare"),
    )
    spec = EnvSpec("r", EnvDriverKind.SSH, "gpu", PurePosixPath("/given"))
    assert fallbacks(spec) == [
        EnvSpec("r", EnvDriverKind.DOCKER, "box", PurePosixPath("/box")),
        EnvSpec("r", EnvDriverKind.DOCKER, "", PurePosixPath("/given")),
        EnvSpec("r", EnvDriverKind.SSH, "spare", PurePosixPath("/given")),
    ]


def test_fallbacks_are_none_for_a_place_nobody_saved(saved: Saved) -> None:
    del saved
    spec = EnvSpec("r", EnvDriverKind.LOCAL, "", PurePosixPath("/x"))
    assert fallbacks(spec) == []


# ------------------------------------------------------------------------------- -a


@pytest.fixture
def read(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """`backends.read` as a stand-in: `<role>=<cli>[@<account>]/<model>[:<effort>]`."""
    asked: list[str] = []

    def stand_in(said: str) -> tuple[str, Any, str, str, str]:
        asked.append(said)
        role, _, rest = said.partition("=")
        cli, _, rest = rest.partition("/")
        cli, _, account = cli.partition("@")
        model, _, effort = rest.partition(":")
        if not model:
            raise ValueError("no model")
        return role.strip(), SimpleNamespace(name=cli), model, effort, account

    monkeypatch.setattr(backends, "read", stand_in)
    return asked


def test_parse_agents_reads_each_agent(read: list[str]) -> None:
    specs = parse_agents(["coder=claude/opus:high,reviewer=codex@work/gpt"])
    assert specs == [
        AgentSpec("coder", HarnessKind.CLAUDE, "", "opus", "high", "claude"),
        AgentSpec("reviewer", HarnessKind.CODEX, "work", "gpt", "", "codex"),
    ]
    assert read == ["coder=claude/opus:high", "reviewer=codex@work/gpt"]


def test_parse_agents_keeps_a_comma_inside_brackets(read: list[str]) -> None:
    specs = parse_agents(
        ["a=cursor-agent/g[context=1m,reasoning_effort=high],b=codex/gpt"]
    )
    assert [spec.model for spec in specs] == [
        "g[context=1m,reasoning_effort=high]",
        "gpt",
    ]
    assert read == ["a=cursor-agent/g[context=1m,reasoning_effort=high]", "b=codex/gpt"]


def test_parse_agents_takes_a_cli_added_by_hand_as_acp(read: list[str]) -> None:
    del read
    (spec,) = parse_agents(["x=mine/m"])
    assert (spec.harness, spec.cli) == (HarnessKind.ACP, "mine")


def test_parse_agents_reads_a_virtual_nous_at_where_it_starts(
    read: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def virtual(name: str) -> bool:
        return name in named

    named = {"smart"}
    monkeypatch.setattr(nous, "virtual", virtual)

    def entry(name: str) -> str:
        if name != "smart":
            raise ValueError(f"{name!r} is no nous written down")
        return "codex@work/gpt:high"

    monkeypatch.setattr(nous, "entry", entry)

    (spec,) = parse_agents(["coder=smart"])

    assert spec == AgentSpec(
        "coder", HarnessKind.CODEX, "work", "gpt", "high", "codex", "smart"
    )
    assert read == ["coder=codex@work/gpt:high"]
    assert str(spec) == "coder=smart"
    named.add("ghost")
    with pytest.raises(AgentSpecError, match="'ghost' is no nous written down"):
        parse_agents(["coder=ghost"])


@pytest.mark.parametrize(
    ("values", "says"),
    [
        (["claude/opus"], "expected <role>="),
        (["=claude/opus"], "expected <role>="),
        (["a=claude"], "no model"),
        (["a=claude/x", "a=codex/y"], "given twice"),
    ],
)
def test_parse_agents_refuses(read: list[str], values: list[str], says: str) -> None:
    del read
    with pytest.raises(AgentSpecError, match=says):
        parse_agents(values)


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
