"""`load` in a process that is no flow's worker."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from hmz.flows import (
    AgentCollection,
    FlowDefinitionError,
    FlowNotFound,
    FlowParams,
    FlowRefError,
    FlowRuntimeError,
    load,
)
from hmz.flows._internal import link
from hmz.flows._internal.flowrefs import parse
from tests.support.core.doubles_callback import package


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The working directory of a script, and a home of its own, with no daemon to ask."""
    at = tmp_path / "project"
    at.mkdir()
    link.joined(None)
    monkeypatch.chdir(at)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return at


#: Two flows, the first of which says where it is by the default of its param.
SOURCE = """
class Params(FlowParams):
    at: str = {said!r}

@flow
async def main(task, *, agents: AgentCollection, envs: EnvCollection, params: Params):
    "What it does."

@flow
async def other(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
    "What the other does."
"""


def kept_at(at: Path, *, said: str = "", both: bool = False) -> Path:
    """A package of one entry, `main`, or of two."""
    entries: dict[str, Any] = {"main": "__init__:main"}
    if both:
        entries["other"] = "__init__:other"
    return package(at, SOURCE.format(said=said or at.name), **entries)


def said(ref: str) -> str:
    """What the flow a reference names says of itself."""
    return load(ref).expected_params().model_dump()["at"]


def test_an_id_is_held_as_it_is_written_and_nothing_is_looked_for(
    project: Path,
) -> None:
    for ref in ("github.com/o/r/goal@v1:main", "git.test/team/flows//check"):
        loaded: Any = load(f" {ref} ")
        assert loaded.asked_as == ref
        assert repr(loaded) == f"<flow {ref}>"
    assert list(project.iterdir()) == []


@pytest.mark.parametrize(
    ("ref", "held"),
    [
        ("./flows/goal", "{project}/flows/goal"),
        (".:main", "{project}:main"),
        ("../goal:main", "{project}/../goal:main"),
        ("~/goal", "{home}/goal"),
        ("/flows/goal", "/flows/goal"),
        ("./of:two/", "{project}/of:two/"),
        ("./spaced /", "{project}/spaced /"),
        ("./c#/goal", "{project}/c#/goal"),
        ("./a b/@x/git+y", "{project}/a b/@x/git+y"),
    ],
)
def test_a_path_is_made_absolute_where_it_is_loaded(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ref: str, held: str
) -> None:
    """What it is relative to may change before the flow is run."""
    loaded: Any = load(ref)
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    assert loaded.asked_as == held.format(project=project, home=home)


@pytest.mark.parametrize("above", ["c#", "of:two", "@at", "git+x", "spaced "])
@pytest.mark.parametrize("name", ["goal", "goal#1", "goal:1", "goal@v1", "goal "])
def test_a_path_made_absolute_names_the_same_flow(
    project: Path, monkeypatch: pytest.MonkeyPatch, above: str, name: str
) -> None:
    """Whatever the directories are called, the reference it is held as reads back to it."""
    at = kept_at(project / above / "made", said="that one")
    at = at.rename(at.with_name(name))
    monkeypatch.chdir(at.parent)
    held: Any = load(f"./{name}/")
    monkeypatch.chdir(project)
    read = parse(held.asked_as)
    assert (read.kind, Path(read.path or ""), read.entry) == ("path", at, None)
    assert held.expected_params().at == "that one"


@pytest.mark.parametrize(
    "ref",
    ["@local/x", "", "a/b", "git+https://example.com/x", "goal", "~"],
)
def test_text_that_is_no_reference_is_refused_at_once(project: Path, ref: str) -> None:
    del project
    with pytest.raises(FlowRefError, match=r"write a path"):
        load(ref)


def test_an_entry_alone_is_refused_in_a_script(project: Path) -> None:
    del project
    with pytest.raises(FlowRefError, match="of no loaded package"):
        load(":main")


@pytest.mark.parametrize("ref", ["./uncalled", "git.test/team/flows"])
def test_one_called_with_no_run_is_refused_and_not_imported(
    project: Path, ref: str
) -> None:
    at = kept_at(project / "uncalled")
    (at / "__init__.py").write_text("raise SystemExit('imported')", "utf-8")
    called = load(ref)("task", agents={}, envs={}, params=FlowParams())
    with pytest.raises(FlowRuntimeError, match="called from inside a run") as refused:
        asyncio.run(called)
    assert type(refused.value) is FlowRuntimeError


def test_what_a_path_declares_is_read_of_this_machine(
    project: Path,
) -> None:
    kept_at(project / "deep" / "declared", both=True)
    loaded = load("./deep/declared:main")
    params = loaded.expected_params
    assert issubclass(params, FlowParams)
    assert params().model_dump() == {"at": "declared"}
    assert loaded.expected_params is params
    assert loaded.description == "What it does."
    assert loaded.expected_agents is AgentCollection
    assert loaded.expected_pools is None
    assert loaded.resumable is False
    assert load("./deep/declared:other").expected_params is FlowParams
    # With no entry named, it is `main`.
    assert said("./deep/declared") == "declared"


def test_a_path_is_read_where_it_leads(project: Path) -> None:
    kept_at(project / "flows" / "pathed", both=True)
    assert said("./flows/pathed:main") == "pathed"
    with pytest.raises(FlowNotFound, match="has main, other"):
        _ = load("./flows/pathed:none").expected_params
    with pytest.raises(FlowNotFound, match="there is no flow package"):
        _ = load("./flows/none").expected_params
    with pytest.raises(FlowNotFound, match="there is no flow package"):
        _ = load("./flows").expected_params


def test_a_flow_of_an_id_is_not_fetched(project: Path) -> None:
    del project
    with pytest.raises(RuntimeError, match="only the daemon fetches"):
        _ = load("git.test/team/flows//check").expected_params


def test_a_package_loads_a_path_from_its_own_directory(
    project: Path,
) -> None:
    kept_at(project / "flows" / "beside", said="near")
    kept_at(project / "beside", said="far")
    at = kept_at(project / "flows" / "asks") / "__init__.py"
    at.write_text(at.read_text("utf-8") + "\nNEAR = load('../beside')\n", "utf-8")
    module = sys.modules[load("./flows/asks").expected_params.__module__]
    assert module.NEAR.expected_params().model_dump()["at"] == "near"
    assert module.NEAR.asked_as == os.fspath(
        project / "flows" / "asks" / ".." / "beside"
    )


def test_a_ref_is_refused_where_a_script_reads_it(project: Path) -> None:
    at = project / "ref"
    at.mkdir()
    (at / "hmz.toml").write_text(
        'format = "1"\ntype = "ref"\n[ref]\nof = "flow"\nid = "github.com/o/r/goal"\n',
        "utf-8",
    )
    with pytest.raises(FlowDefinitionError, match=r"github\.com/o/r/goal"):
        _ = load("./ref").expected_params
