"""`load` in a process that is no flow's worker, over flows kept in a machine of the test's own."""

from __future__ import annotations

import asyncio
import io
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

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
from hmz.flows._internal.refs import parse
from tests.support.core.doubles_callback import package

if TYPE_CHECKING:
    from collections.abc import Callable


class Kept:
    """The places flows are kept in: the workspace, which is the working directory, and the data."""

    def __init__(self, root: Path) -> None:
        self.project = root / "project"
        self.own = self.project / ".hmz/flows"
        self.user = root / "data/hmz/flows"
        self.verses = root / "data/hmz/flowverses"
        self.project.mkdir()

    def installed(self, verse: str) -> Path:
        return self.verses / verse / "installed"


@pytest.fixture
def kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Kept:
    kept = Kept(tmp_path)
    link.joined(None)
    monkeypatch.chdir(kept.project)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return kept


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
    """A flow in a directory of its id, of one entry point or of two."""
    entries: dict[str, Any] = {"main": "__init__:main"}
    if both:
        entries["other"] = "__init__:other"
    return package(at, SOURCE.format(said=said or at.name), **entries)


def said(ref: str) -> str:
    """What the flow a ref names says of itself."""
    return load(ref).expected_params().model_dump()["at"]


def refers(at: Path) -> None:
    """Writes a ref to a flowverse, which is what names one."""
    at.mkdir(parents=True)
    of = 'ref = {of = "flowverse", url = "git+https://example.com/flows"}'
    (at / "hmz.toml").write_text(f'format = "0"\ntype = "ref"\n{of}\n', "utf-8")


def test_what_is_loaded_holds_its_ref_and_nothing_is_looked_for(kept: Kept) -> None:
    """REQ-FLOW-035."""
    for ref in ("@local/none", "none:main", "git+https://example.com/flows#check"):
        loaded: Any = load(f" {ref} ")
        assert loaded.asked_as == ref
        assert repr(loaded) == f"<flow {ref}>"
    assert not (kept.verses).exists()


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
def test_a_path_is_made_whole_where_it_is_loaded(
    kept: Kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ref: str, held: str
) -> None:
    """REQ-FLOW-035: what it is relative to may change before the flow is run."""
    loaded: Any = load(ref)
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    assert loaded.asked_as == held.format(project=kept.project, home=home)


@pytest.mark.parametrize("above", ["c#", "of:two", "@at", "git+x", "spaced "])
@pytest.mark.parametrize("name", ["goal", "goal#1", "goal:1", "goal@v1", "goal "])
def test_a_path_that_was_made_whole_names_the_same_flow(
    kept: Kept, monkeypatch: pytest.MonkeyPatch, above: str, name: str
) -> None:
    """REQ-FLOW-035, REQ-FLOW-036: whatever the directories are called."""
    at = kept_at(kept.project / above / "made", said="that one")
    at = at.rename(at.with_name(name))
    monkeypatch.chdir(at.parent)
    held: Any = load(f"./{name}/")
    monkeypatch.chdir(kept.project)
    read = parse(held.asked_as)
    assert (read.url, Path(read.where), read.sub) == (None, at, "")
    assert held.expected_params().at == "that one"


def test_a_ref_that_is_none_is_refused_at_once(kept: Kept) -> None:
    """REQ-FLOW-035."""
    del kept
    for ref in ("@local/", "", "a/b", "git+ftp://example.com/x", ":main"):
        with pytest.raises(FlowRefError):
            load(ref)


@pytest.mark.parametrize(
    "ref", ["@local/uncalled", "@local/none", "git+https://example.com/x"]
)
def test_one_that_is_called_with_no_run_is_refused_and_not_imported(
    kept: Kept, ref: str
) -> None:
    """REQ-FLOW-035."""
    at = kept_at(kept.own / "uncalled")
    (at / "__init__.py").write_text("raise SystemExit('imported')", "utf-8")
    called = load(ref)("task", agents={}, envs={}, params=FlowParams())
    with pytest.raises(FlowRuntimeError, match="called from inside a run") as refused:
        asyncio.run(called)
    assert type(refused.value) is FlowRuntimeError


def test_what_it_declares_is_read_of_the_flow_imported_once(kept: Kept) -> None:
    """REQ-FLOW-036."""
    kept_at(kept.installed("official") / "deep/declared", both=True)
    loaded = load("declared:main")
    params = loaded.expected_params
    assert issubclass(params, FlowParams)
    assert params().model_dump() == {"at": "declared"}
    assert loaded.expected_params is params
    assert load("declared:main").expected_params is params
    assert loaded.description == "What it does."
    assert loaded.expected_agents is AgentCollection
    assert loaded.expected_pools is None
    assert loaded.resumable is False
    assert load("declared:other").expected_params is FlowParams


def test_a_name_is_looked_for_in_the_order_load_states(kept: Kept) -> None:
    """REQ-FLOW-036: the user's own, then `official`, then those a ref names, then others."""
    refers(kept.own / "zeta")
    places = {
        "user": kept.user,
        "official": kept.installed("official"),
        "zeta": kept.installed("zeta"),
        "alpha": kept.installed("alpha"),
        "beta": kept.installed("beta"),
    }
    for n, name in enumerate(places):
        for m in range(n + 1):
            kept_at(places[name] / f"order{m}", said=name)
    kept_at(kept.own / "order4", said="local")
    assert [said(f"order{n}") for n in range(5)] == [
        "user",
        *("official", "zeta", "alpha", "beta"),
    ]


def test_a_flowverse_that_is_named_is_the_one_looked_in(kept: Kept) -> None:
    """REQ-FLOW-036."""
    for verse in ("user", "local", "theirs"):
        at = {"user": kept.user, "local": kept.own}.get(verse, kept.installed(verse))
        # One module of each name a process: they are ids of their own.
        kept_at(at / f"named-{verse}")
        assert said(f"@{verse}/named-{verse}") == f"named-{verse}"
    for ref in ("@local/named-user", "@none/named-user", "named-local"):
        with pytest.raises(FlowNotFound, match="no flow is called"):
            _ = load(ref).expected_params
    with pytest.raises(FlowNotFound, match="the workspace's own is @local/named-local"):
        _ = load("named-local").description


def test_what_is_kept_is_found_as_the_daemon_finds_it(
    kept: Kept, tmp_path: Path
) -> None:
    """REQ-FLOW-036: at any depth, no further than a flow, and past what is hidden or none."""
    kept_at(kept.own / "a/b/deepest")
    kept_at(kept.own / "a/b/deepest/below")
    kept_at(kept.own / "_private/unseen")
    kept_at(kept.own / ".hidden/unseen")
    kept_at(tmp_path / "out/linked")
    kept_at(tmp_path / "out/apart")
    (kept.own / "a/link").symlink_to(tmp_path / "out/linked")
    (kept.own / "a/out").symlink_to(tmp_path / "out")
    (kept.own / "a/loop").symlink_to(kept.own)
    broken = kept_at(kept.own / "a/a")
    (broken / "hmz.toml").write_text("id = 1", "utf-8")
    assert said("@local/deepest") == "deepest"
    assert said("@local/linked") == "linked"
    for ref in ("@local/below", "@local/unseen", "@local/a", "@local/apart"):
        with pytest.raises(FlowNotFound):
            _ = load(ref).expected_params


def test_a_path_is_read_where_it_leads(kept: Kept) -> None:
    """REQ-FLOW-036."""
    kept_at(kept.project / "flows/pathed", both=True)
    assert said("./flows/pathed:main") == "pathed"
    with pytest.raises(
        FlowNotFound, match="2 entry points, main, other; name one as pathed:<key>"
    ):
        _ = load("./flows/pathed").expected_params
    with pytest.raises(FlowNotFound, match="no entry point 'none'"):
        _ = load("./flows/pathed:none").expected_params
    with pytest.raises(FlowNotFound, match="there is no flow at"):
        _ = load("./flows/none").expected_params
    with pytest.raises(FlowDefinitionError, match=r"has no hmz\.toml"):
        _ = load("./flows").expected_params


def test_a_flow_of_a_repository_is_not_fetched(kept: Kept) -> None:
    """REQ-FLOW-036."""
    del kept
    with pytest.raises(RuntimeError, match="only the daemon fetches") as refused:
        _ = load("git+https://me:secret@example.com/flows#check").expected_params
    assert "secret" not in str(refused.value)


def zipped(at: Path, held: dict[str, bytes]) -> None:
    with zipfile.ZipFile(at, "w") as into:
        for name, data in held.items():
            into.writestr(name, data)


def tarred(at: Path, held: dict[str, bytes]) -> None:
    with tarfile.open(at, "w:gz") as into:
        for name, data in held.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            into.addfile(member, io.BytesIO(data))


@pytest.mark.parametrize(("name", "packs"), [("a.zip", zipped), ("a.TGZ", tarred)])
@pytest.mark.parametrize("top", ["", "packed-1/"])
def test_a_flow_in_an_archive_is_found_and_not_unpacked(
    kept: Kept, name: str, packs: Callable[[Path, dict[str, bytes]], None], top: str
) -> None:
    """REQ-FLOW-036: one further on that has its id is no answer for it."""
    at = kept_at(kept.installed("official") / "packed")
    kept.user.mkdir(parents=True)
    held = {
        f"{top}{one.name}": one.read_bytes() for one in at.iterdir() if one.is_file()
    }
    packs(kept.user / name, {"__MACOSX/x": b"", **held})
    (kept.user / "0.zip").write_bytes(b"no archive")
    for ref in ("packed", "@user/packed", str(kept.user / name)):
        with pytest.raises(RuntimeError, match="which only the daemon unpacks"):
            _ = load(ref).expected_params
    assert sorted(one.name for one in kept.user.iterdir()) == ["0.zip", name]


@pytest.mark.parametrize("asking", ["own/asks-own", "loose/asks-loose"])
def test_a_flow_that_asks_finds_the_one_beside_it_first(
    kept: Kept, asking: str
) -> None:
    """REQ-FLOW-036: in the place it is kept in, or in the directory of one kept in none."""
    place, _, name = asking.partition("/")
    under = kept.own if place == "own" else kept.project / place
    kept_at(kept.user / f"beside-{place}", said="user")
    kept_at(under / f"beside-{place}", said="near")
    kept_at(kept.user / f"apart-{place}", said="user")
    at = kept_at(under / name) / "__init__.py"
    asks = f"\nNEAR = load('beside-{place}')\nFAR = load('apart-{place}')\n"
    at.write_text(at.read_text("utf-8") + asks, "utf-8")

    module = sys.modules[load(str(at.parent)).expected_params.__module__]
    found = [
        one.expected_params().model_dump()["at"] for one in (module.NEAR, module.FAR)
    ]
    assert found == ["near", "user"]
