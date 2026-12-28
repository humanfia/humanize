"""What a ref names, and bringing its module in, over flows written to a temporary directory."""

from __future__ import annotations

import importlib
import sys
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import (
    FlowDefinitionError,
    FlowLoadConflict,
    FlowNotFound,
    FlowParams,
    FlowRefError,
    ParamsError,
)
from hmz.flows._internal.flows import FlowImpl
from hmz.flows._internal.loading import Remote, load
from hmz.flows._internal.modules import module_of
from hmz.flows._internal.refs import parse
from tests.support.core.doubles_callback import package
from tests.support.core.doubles_drivers import Stated, stated

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path


@pytest.fixture(autouse=True)
def daemon() -> Iterator[Stated]:
    """What answers where a flow is."""
    yield from stated()


def source(*names: str) -> str:
    """Flows that each answer the task they were given."""
    return "".join(
        f"\n\n@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)\n"
        f"async def {one}(task, *, agents, envs, params, ctx):\n"
        f"    return task\n"
        for one in names
    )


def home(at: Path, *names: str) -> Path:
    """A flow's directory, with an entry point for each of the flows it defines."""
    entries: dict[str, Any] = {one: f"__init__:{one}" for one in names}
    return package(at, source(*names), **entries)


def loaded(ref: str, asking: Mapping[str, Any] | None = None) -> FlowImpl:
    found = load(ref, {} if asking is None else asking)
    assert isinstance(found, FlowImpl)
    return found


@pytest.mark.parametrize(
    ("ref", "url", "rev", "where", "sub"),
    [
        (":review", None, None, "", "review"),
        ("humanize1", None, None, "humanize1", ""),
        ("humanize1:gen-plan", None, None, "humanize1", "gen-plan"),
        ("@local/x-y", None, None, "@local/x-y", ""),
        ("@local/x:y", None, None, "@local/x", "y"),
        ("./flows/x", None, None, "./flows/x", ""),
        ("/abs/x:sub", None, None, "/abs/x", "sub"),
        ("~/x/y/z", None, None, "~/x/y/z", ""),
        ("/c#/x:sub", None, None, "/c#/x", "sub"),
        ("./x#y", None, None, "./x#y", ""),
        ("~/git+https://h/r#x", None, None, "~/git+https://h/r#x", ""),
        (
            "git+https://github.com/o/r@v0.1.0#humanize1:rlcr",
            "https://github.com/o/r",
            "v0.1.0",
            "humanize1",
            "rlcr",
        ),
        ("git+https://github.com/o/r", "https://github.com/o/r", None, "", ""),
        ("git+https://github.com/o/r:sub", "https://github.com/o/r", None, "", "sub"),
        ("git+https://host:8443/o/r", "https://host:8443/o/r", None, "", ""),
        ("git+file:///srv/r#a/b/", "file:///srv/r", None, "a/b", ""),
        ("git+ssh://git@host/r@main#:x", "ssh://git@host/r", "main", "", "x"),
        (
            "git+https://github.com/o/r@feat/x#humanize1:rlcr",
            "https://github.com/o/r",
            "feat/x",
            "humanize1",
            "rlcr",
        ),
        ("git+https://h.com/o/r@feat/x:go", "https://h.com/o/r", "feat/x", "", "go"),
    ],
)
def test_parse_reads_a_ref(
    ref: str, url: str | None, rev: str | None, where: str, sub: str
) -> None:
    said = parse(ref)
    assert (said.url, said.rev, said.where, said.sub) == (url, rev, where, sub)
    assert repr(said).startswith("Ref(")


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "  ",
        ":",
        ":a b",
        "x:a b",
        ":x:y",
        "a/b",
        "@local/a/b",
        "https://github.com/o/r#x",
        "x#y",
        "git+ftp://host/r",
        "git+https:///r",
        "git+https://host/",
        "git+https://host/r#../up",
        "git+https://host/r#.hidden",
        "git+https://host/r#x:a b",
    ],
)
def test_parse_refuses_what_is_no_ref(ref: str) -> None:
    with pytest.raises(FlowRefError):
        parse(ref)


def test_a_flow_the_daemon_finds_is_asked_for_once(
    daemon: Stated, tmp_path: Path
) -> None:
    at = home(tmp_path / "zz_alpha", "zz_alpha")
    daemon.flows["zz_alpha"] = daemon.flows["./there"] = at, "zz_alpha"
    flow = loaded("zz_alpha")
    assert (flow.name, flow.ref) == ("zz_alpha", "zz_alpha:zz_alpha")
    assert flow.home is not None
    assert flow.home.at == at
    assert loaded("zz_alpha") is flow
    assert loaded("./there") is flow
    assert daemon.asked == [("zz_alpha", None), ("./there", None)]


def test_a_flow_is_asked_for_from_the_directory_of_the_one_asking(
    daemon: Stated, tmp_path: Path
) -> None:
    left = home(tmp_path / "zz_left", "zz_left", "zz_inner")
    right = home(tmp_path / "zz_right", "zz_right")
    daemon.flows |= {"zz_left": (left, "zz_left"), "zz_right": (right, "zz_right")}
    asking = loaded("zz_left").globals
    assert loaded(":zz_inner", asking).name == "zz_inner"
    with pytest.raises(FlowNotFound, match="no entry point 'zz_none'"):
        load(":zz_none", asking)
    assert loaded("zz_right", asking).name == "zz_right"
    assert daemon.asked == [("zz_left", None), ("zz_right", str(left))]


def test_a_ref_nothing_answers_to_is_not_found() -> None:
    with pytest.raises(FlowNotFound, match="no flow is called 'zz_nothing'"):
        load("zz_nothing", {})


def test_a_relative_ref_needs_a_flow_asking() -> None:
    with pytest.raises(FlowRefError, match="no flow is asking"):
        load(":x", {})


def test_a_relative_ref_finds_what_a_module_of_no_flow_defines() -> None:
    from hmz.flows import AgentCollection, EnvCollection, flow

    @flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
    async def zz_beside(task: str, **_: Any) -> str:
        return task

    asking = globals()
    asking["zz_beside"] = zz_beside
    try:
        assert load(":zz_beside", asking) is zz_beside
        with pytest.raises(FlowNotFound, match="there are zz_beside"):
            load(":zz_gone", asking)
    finally:
        del asking["zz_beside"]


def test_an_entry_point_is_named_by_its_key(tmp_path: Path) -> None:
    entries: dict[str, Any] = {
        "main": "__init__:zz_multi",
        "other-one": "__init__:zz_other",
    }
    flows = source("zz_multi", "zz_other", "zz_third")
    at = package(tmp_path / "zz_multi", flows, **entries)
    held = module_of(at)
    assert held.pick("main", "x").name == "zz_multi"
    other = held.pick("other-one", "x")
    assert (other.name, other.ref) == ("zz_other", "zz_multi:other-one")
    with pytest.raises(FlowNotFound, match="it has main, other-one"):
        held.pick("zz_third", "x")


def test_two_entry_points_of_one_function_are_each_a_flow(tmp_path: Path) -> None:
    entries: dict[str, Any] = {"one": "__init__:zz_same", "two": "__init__:zz_same"}
    held = module_of(package(tmp_path / "zz_twice", source("zz_same"), **entries))
    one, two = held.pick("one", "x"), held.pick("two", "x")
    assert (one.ref, two.ref) == ("zz_twice:one", "zz_twice:two")
    assert one.fn is two.fn
    assert held.pick("one", "x") is one
    assert held.pick("two", "x") is two


def test_an_entry_point_may_be_in_any_module(tmp_path: Path) -> None:
    at = package(
        tmp_path / "zz_mods",
        files={
            "zz_pkg/__init__.py": "",
            "zz_pkg/shared.py": "ANSWER = 42\n",
            "zz_pkg/loop.py": "from .shared import ANSWER\nfrom .. import zz_top\n"
            "from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow\n"
            + source("zz_loop"),
            "zz_top.py": "NAME = 'top'\n",
        },
        x="zz_pkg.loop:zz_loop",
    )
    flow = module_of(at).pick("x", "x")
    assert flow.globals["ANSWER"] == 42
    assert flow.globals["zz_top"].NAME == "top"
    assert importlib.import_module("zz_top") is flow.globals["zz_top"]


@pytest.mark.parametrize(
    ("function", "says"),
    [
        ("__init__:zz_none", "is not there"),
        ("__init__:FlowParams", "is not a flow: decorate it with @flow"),
        ("nowhere:zz_e", "importing nowhere"),
        (None, "names no function to call"),
    ],
)
def test_an_entry_point_that_names_no_flow_is_a_definition_error(
    daemon: Stated, tmp_path: Path, function: str | None, says: str
) -> None:
    at = package(tmp_path / "zz_e", source("zz_e"), zz_e=function)
    daemon.flows["zz_e"] = at, "zz_e"
    with pytest.raises(FlowDefinitionError, match=says):
        load("zz_e", {})


def test_a_directory_with_no_manifest_says_so(tmp_path: Path) -> None:
    (tmp_path / "zz_bare").mkdir()
    with pytest.raises(FlowDefinitionError, match=r"hmz\.toml"):
        module_of(tmp_path / "zz_bare")


def test_a_module_that_will_not_import_is_a_definition_error(tmp_path: Path) -> None:
    at = package(tmp_path / "zz_broken", "raise RuntimeError('broken')\n")
    with pytest.raises(FlowDefinitionError, match="broken"):
        module_of(at)
    assert "zz_broken" not in sys.modules


def test_a_flow_exception_at_import_is_raised_as_it_is(tmp_path: Path) -> None:
    at = package(
        tmp_path / "zz_raises",
        "from hmz.flows import ParamsError\nraise ParamsError('no')\n",
    )
    with pytest.raises(ParamsError, match="no"):
        module_of(at)


def test_a_module_that_would_replace_another_is_refused(tmp_path: Path) -> None:
    at = package(tmp_path / "zz_shadow", source("main"), files={"json.py": "x = 1\n"})
    with pytest.raises(FlowLoadConflict, match="'json'"):
        module_of(at)


def test_two_flows_that_keep_a_module_of_one_name_conflict(tmp_path: Path) -> None:
    files = {"zz_shared_name.py": ""}
    module_of(package(tmp_path / "zz_first", source("main"), files=files))
    with pytest.raises(FlowLoadConflict, match="both import 'zz_shared_name'"):
        module_of(package(tmp_path / "zz_second", source("main"), files=files))


def test_what_a_flow_keeps_beside_it_is_one_module_by_either_name(
    tmp_path: Path,
) -> None:
    at = package(
        tmp_path / "zz_parent",
        "from zz_helper import ANSWER\nfrom . import zz_helper as RELATIVE\n"
        + source("main"),
        files={
            "zz_helper.py": "ANSWER = 42\n",
            "zz_lazy.py": "from . import zz_helper\n",
        },
    )
    flow = module_of(at).pick("main", "x")
    assert flow.globals["ANSWER"] == 42
    assert sys.modules["zz_helper"] is flow.globals["RELATIVE"]
    assert sys.modules["zz_helper"] is sys.modules["zz_parent.zz_helper"]
    assert importlib.import_module("zz_lazy").zz_helper is flow.globals["RELATIVE"]
    # What is written there once it is imported answers no import made of another's.
    (at / "zz_later.py").touch()
    importlib.invalidate_caches()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("zz_later")


def test_a_module_is_imported_once_however_its_directory_is_spelled(
    tmp_path: Path,
) -> None:
    at = home(tmp_path / "zz_mod", "zz_mod")
    held = module_of(at)
    assert (held.at, held.name, held.stem) == (at, "zz_mod", "zz_mod")
    assert repr(held) == f"<flow zz_mod at {at}>"
    (tmp_path / "linked").symlink_to(at)
    assert module_of(tmp_path / "linked") is held
    assert module_of(at / ".." / "zz_mod") is held


def test_a_flow_with_no_init_of_its_own_is_a_package_all_the_same(
    tmp_path: Path,
) -> None:
    at = package(
        tmp_path / "zz_single",
        files={
            "zz_single_run.py": "from hmz.flows import AgentCollection, EnvCollection, "
            "FlowParams, flow\n" + source("zz_single")
        },
        main="zz_single_run:zz_single",
    )
    (at / "__init__.py").unlink()
    flow = module_of(at).pick("main", "x")
    assert (flow.name, flow.ref) == ("zz_single", "zz_single:main")


def test_a_flow_whose_init_is_a_link_is_still_its_directory(tmp_path: Path) -> None:
    kept = home(tmp_path / "elsewhere", "zz_linked") / "__init__.py"
    at = home(tmp_path / "zz_linked", "zz_linked")
    (at / "__init__.py").unlink()
    (at / "__init__.py").symlink_to(kept.rename(kept.with_name("kept.py")))
    flow = module_of(at).pick("zz_linked", "x")
    assert flow.ref == "zz_linked:zz_linked"
    assert flow.home is not None
    assert flow.home.at == at


def test_a_flow_loading_another_as_it_is_imported(
    daemon: Stated, tmp_path: Path
) -> None:
    lender = home(tmp_path / "zz_lender", "zz_lender")
    daemon.flows["zz_lender"] = lender, "zz_lender"
    at = package(
        tmp_path / "zz_borrower",
        "from hmz.flows import load\nlent = load('zz_lender')\n" + source("main"),
    )
    held = module_of(at)
    assert held.module.lent.name == "zz_lender"
    assert held.pick("main", "x").name == "main"
    assert daemon.asked == [("zz_lender", str(at))]


@pytest.mark.parametrize("id_", ["typing_tutor", "typingx", "hmzflows"])
def test_what_a_role_declares_is_read_whatever_its_flow_is_called(
    tmp_path: Path, id_: str
) -> None:
    at = package(
        tmp_path / id_,
        """
class Reviewer(Agent):
    permission = Permission(preset="read-only")
    skills = ("review",)
@flow
async def main(task: str, reviewer: Reviewer): ...
""",
    )
    (reviewer,) = module_of(at).pick("main", "x").roles().agents
    assert reviewer.type.permission.preset == "read-only"
    assert reviewer.type.skills == ("review",)


def test_a_repository_ref_is_not_fetched_until_it_is_used(
    daemon: Stated, tmp_path: Path
) -> None:
    ref = "git+file:///srv/nowhere@v1#tools/zz_tool"
    remote = load(ref, {})
    assert isinstance(remote, Remote)
    assert repr(remote) == f"<flow {ref} (not fetched)>"
    assert daemon.asked == []
    daemon.flows[ref] = home(tmp_path / "zz_tool", "zz_tool"), "zz_tool"
    assert remote.name == "zz_tool"
    flow = load(ref, {})
    assert isinstance(flow, FlowImpl)
    assert repr(flow) == f"<flow {flow.ref}>"
    assert remote.description is None
    assert remote.resumable is False
    assert remote.expected_params is flow.expected_params
    assert remote.expected_agents is flow.expected_agents
    assert remote.expected_envs is flow.expected_envs
    assert remote.expected_pools is None
    assert remote.expected_flow_env is None
    assert repr(remote) == f"<flow {ref}>"
    assert daemon.asked == [(ref, None)]


def test_a_repository_with_no_flow_where_it_says_says_so() -> None:
    remote = load("git+file:///srv/r#zz_old", {})
    with pytest.raises(FlowNotFound, match="no flow is called"):
        _ = remote.name
