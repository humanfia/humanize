"""`load`: what a flow reference names in a worker, read from protocol/flow (the stub of `load`).

Each test names the approved clause it holds the flow API to.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import hmz.flows
from hmz.flows import (
    FlowDefinitionError,
    FlowNotFound,
    FlowParams,
    FlowRefError,
    ParamsError,
)
from hmz.flows._internal.flows import FlowImpl
from hmz.flows._internal.loading import Remote, load
from hmz.flows._internal.modules import module_of
from hmz.flows._internal.specs import spec_of
from tests.support.core.doubles_callback import package
from tests.support.core.doubles_drivers import Stated, stated

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

#: What the grammar's refusal names, whatever it refuses.
FORMS = r"write a path \(`\./DIR`"


@pytest.fixture(autouse=True)
def daemon() -> Iterator[Stated]:
    """The daemon of this worker: what answers `flow.fetch` and `driver.get`."""
    yield from stated()


def source(*names: str) -> str:
    """Flows that each answer the task they were given."""
    return "".join(
        f"\n\n@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)\n"
        f"async def {one}(task, *, agents, envs, params, ctx):\n"
        f"    return task\n"
        for one in names
    )


def home(at: Path, *names: str, **more: Any) -> Path:
    """A package with an entry for each flow it defines, the first of them `main`."""
    entries: dict[str, Any] = {
        ("main" if n == 0 else one): f"__init__:{one}" for n, one in enumerate(names)
    }
    return package(at, source(*names), **entries, **more)


def loaded(ref: str, asking: Mapping[str, Any] | None = None) -> FlowImpl:
    found = load(ref, {} if asking is None else asking)
    assert isinstance(found, FlowImpl)
    return found


def manifest(at: Path, text: str) -> Path:
    at.mkdir(parents=True, exist_ok=True)
    (at / "hmz.toml").write_text(text, "utf-8")
    return at


@pytest.mark.parametrize(
    "ref", ["", "  ", "a b", "x:a b", "https://github.com/o/r", "flows/mine", "~"]
)
def test_text_that_is_no_reference_is_refused_with_the_forms(
    ref: str,
) -> None:
    with pytest.raises(FlowRefError, match=FORMS):
        load(ref, {})


@pytest.mark.parametrize(
    ("ref", "now"),
    [
        ("git+https://github.com/o/r#x:main", "a repository is named by its id now"),
        ("git+file:///srv/r", "a repository is named by its id now"),
        ("@official/goal", "a flow of a flowverse is named by its id now"),
        ("@local/x:main", "`hmz flow list` shows the ids of the catalogue"),
        ("goal", "flows have no short names now"),
        ("humanize1:rlcr", "flows have no short names now"),
    ],
)
def test_a_reference_of_before_is_told_how_it_is_written_now(
    ref: str, now: str
) -> None:
    with pytest.raises(FlowRefError, match=FORMS) as refused:
        load(ref, {})
    assert now in str(refused.value)


def test_surrounding_whitespace_is_no_part_of_a_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home(tmp_path / "padded", "zz_padded")
    monkeypatch.chdir(tmp_path)
    assert loaded("  ./padded \n").name == "zz_padded"


def test_a_load_conflict_is_no_error_of_the_flow_api_any_more() -> None:
    assert "FlowLoadConflict" not in hmz.flows.__all__
    assert not hasattr(hmz.flows, "FlowLoadConflict")


def test_an_own_entry_is_of_the_package_the_module_was_imported_with(
    tmp_path: Path,
) -> None:
    at = home(tmp_path / "own", "zz_a", "zz_b")
    first = loaded(str(at))
    assert loaded(":zz_b", first.globals).name == "zz_b"
    # The same directory loaded again, changed meanwhile: each module keeps its own package.
    (at / "__init__.py").write_text(
        (at / "__init__.py").read_text().replace("return task", "return 'again'")
    )
    second = loaded(str(at))
    assert second.home is not first.home
    again = loaded(":zz_b", first.globals)
    assert again.home is first.home
    assert loaded(":zz_b", second.globals).home is second.home


def test_an_own_entry_at_the_top_of_a_module(tmp_path: Path) -> None:
    at = package(
        tmp_path / "top",
        source("zz_main", "zz_other") + "\nother = load(':zz_other')\n",
        main="__init__:zz_main",
        zz_other="__init__:zz_other",
    )
    flow = loaded(str(at))
    assert flow.globals["other"].name == "zz_other"
    assert flow.globals["other"].home is flow.home


def test_an_own_entry_in_a_module_of_no_package_is_refused() -> None:
    with pytest.raises(FlowRefError, match="of no loaded package"):
        load(":x", {})
    with pytest.raises(FlowRefError):
        load(":x", globals())


def test_a_relative_path_is_taken_from_the_package_asking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home(tmp_path / "flows" / "b", "zz_b")
    at = package(
        tmp_path / "flows" / "a",
        "b = load('../b')\n" + source("zz_a"),
        main="__init__:zz_a",
    )
    monkeypatch.chdir(tmp_path)
    flow = loaded("./flows/a")
    assert flow.globals["b"].name == "zz_b"
    assert flow.globals["b"].ref == f"{os.path.realpath(tmp_path / 'flows/b')}:main"
    assert flow.home is not None
    assert flow.home.at == Path(os.path.realpath(at))


def test_a_path_is_read_afresh_at_each_load(tmp_path: Path) -> None:
    at = package(
        tmp_path / "told",
        "from pathlib import Path\nSAID = (Path(__file__).parent / 'said.md').read_text()\n"
        + source("zz_told"),
        main="__init__:zz_told",
        files={"said.md": "first"},
    )
    assert loaded(str(at)).globals["SAID"] == "first"
    (at / "said.md").write_text("second")
    assert loaded(str(at)).globals["SAID"] == "second"


def test_a_package_a_loaded_one_loads_at_its_top_is_read_afresh(
    tmp_path: Path,
) -> None:
    b = package(tmp_path / "b", "WHICH = 1\n" + source("zz_b"), main="__init__:zz_b")
    a = package(
        tmp_path / "a", "b = load('../b')\n" + source("zz_a"), main="__init__:zz_a"
    )
    first = loaded(str(a)).globals["b"]
    assert first.globals["WHICH"] == 1
    (b / "__init__.py").write_text(
        (b / "__init__.py").read_text().replace("= 1", "= 2")
    )
    assert loaded(str(a)).globals["b"].globals["WHICH"] == 2


@pytest.mark.parametrize("where", ["missing", "bare", "file"])
def test_no_package_where_a_path_says_is_not_found(tmp_path: Path, where: str) -> None:
    (tmp_path / "bare").mkdir()
    (tmp_path / "file").write_text("x")
    # A package of that name elsewhere is looked for nowhere.
    home(tmp_path / "elsewhere" / where, "zz_elsewhere")
    ref = str(tmp_path / where)
    with pytest.raises(FlowNotFound, match="there is no flow package") as refused:
        load(ref, {})
    assert ref in str(refused.value)


def test_a_loaded_package_runs_the_sources_its_load_read(
    tmp_path: Path,
) -> None:
    at = package(
        tmp_path / "held",
        "def later():\n    from . import helper\n    return helper.WHICH\n"
        + source("zz_held"),
        main="__init__:zz_held",
        files={"helper.py": "WHICH = 'as loaded'\n"},
    )
    flow = loaded(str(at))
    (at / "helper.py").write_text("WHICH = 'edited'\n")
    (at / "new.py").write_text("X = 1\n")
    assert flow.globals["later"]() == "as loaded"
    name = flow.globals["__name__"]
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(f"{name}.new")


def test_packages_side_by_side_have_names_of_their_own(
    tmp_path: Path,
) -> None:
    left = home(tmp_path / "left" / "same", "zz_same")
    right = home(tmp_path / "right" / "same", "zz_same")
    path = list(sys.path)
    one, two, three = loaded(str(left)), loaded(str(right)), loaded(str(left))
    names = {flow.globals["__name__"] for flow in (one, two, three)}
    assert len(names) == 3
    assert all(name in sys.modules for name in names)
    assert "same" not in sys.modules
    assert sys.path == path


def test_a_plain_name_is_the_packages_own_module(tmp_path: Path) -> None:
    def written(at: Path, said: str) -> Path:
        return package(
            at,
            "import prompts\nfrom prompts import TEXT\n"
            "def later():\n    import prompts\n    return prompts.TEXT\n"
            + source("zz_p"),
            main="__init__:zz_p",
            files={
                "prompts.py": f"TEXT = {said!r}\n",
                "deep/__init__.py": "",
                "deep/below.py": "import prompts\nTEXT = prompts.TEXT\n",
            },
        )

    one = loaded(str(written(tmp_path / "one", "first")))
    two = loaded(str(written(tmp_path / "two", "second")))
    for flow, said in ((one, "first"), (two, "second")):
        assert flow.globals["TEXT"] == said
        assert said == flow.globals["prompts"].TEXT
        assert flow.globals["later"]() == said
        below = importlib.import_module(f"{flow.globals['__name__']}.deep.below")
        assert said == below.TEXT
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("prompts")


def test_the_packages_own_wins_over_an_installed_module_inside_it(
    tmp_path: Path,
) -> None:
    at = package(
        tmp_path / "shadow",
        "import json as mine\n" + source("zz_s"),
        main="__init__:zz_s",
        files={"json.py": "OWN = True\n"},
    )
    flow = loaded(str(at))
    assert flow.globals["mine"].OWN is True
    import json

    assert not hasattr(json, "OWN")


def test_an_entry_not_named_is_main(tmp_path: Path) -> None:
    at = package(
        tmp_path / "two",
        source("zz_first", "zz_second"),
        other="__init__:zz_first",
        main="__init__:zz_second",
    )
    assert loaded(str(at)).name == "zz_second"
    assert loaded(f"{at}:other").name == "zz_first"


def test_an_entry_that_is_not_there_lists_those_there_are(
    tmp_path: Path,
) -> None:
    at = package(
        tmp_path / "keys",
        source("zz_a", "zz_b"),
        alpha="__init__:zz_a",
        beta="__init__:zz_b",
    )
    with pytest.raises(FlowNotFound, match="has alpha, beta") as refused:
        load(str(at), {})
    assert "'main'" in str(refused.value)
    with pytest.raises(FlowNotFound, match="has alpha, beta"):
        load(f"{at}:gamma", {})


def test_the_ref_of_a_path_is_its_whole_path_links_resolved(
    tmp_path: Path,
) -> None:
    at = home(tmp_path / "real", "zz_r")
    (tmp_path / "link").symlink_to(at)
    flow = loaded(f"{tmp_path / 'link'}:main")
    assert flow.ref == f"{os.path.realpath(at)}:main"


def test_two_entries_of_one_function_are_each_a_flow(
    tmp_path: Path,
) -> None:
    entries: dict[str, Any] = {"one": "__init__:zz_same", "two": "__init__:zz_same"}
    at = package(tmp_path / "twice", source("zz_same"), **entries)
    held = module_of(at)
    one, two = held.pick("one", "x"), held.pick("two", "x")
    place = os.path.realpath(at)
    assert (one.ref, two.ref) == (f"{place}:one", f"{place}:two")
    assert one.fn is two.fn
    assert held.pick("one", "x") is one
    # Each load of a path reads it afresh, so each is a package of its own.
    assert loaded(f"{at}:one").fn is not loaded(f"{at}:one").fn


def checkout(root: Path) -> tuple[Path, Path]:
    """A checkout with a package at `tools/zz_tool` and one beside it at `tools/zz_near`."""
    tool = home(root / "tools" / "zz_tool", "zz_tool")
    near = home(root / "tools" / "zz_near", "zz_near")
    return tool, near


def test_an_id_is_fetched_when_it_is_first_needed_and_not_before(
    daemon: Stated, tmp_path: Path
) -> None:
    ref = "git.test/team/flows//tools/zz_tool@v1"
    remote = load(ref, {})
    assert isinstance(remote, Remote)
    assert repr(remote) == f"<flow {ref} (not fetched)>"
    assert daemon.asked == []
    tool, _ = checkout(tmp_path / "c")
    daemon.flows[ref] = tool, tmp_path / "c"
    assert remote.name == "zz_tool"
    assert remote.description is None
    assert remote.resumable is False
    flow = load(f"{ref}:main", {})
    assert isinstance(flow, Remote)
    assert flow.expected_params is remote.expected_params
    assert remote.expected_pools is None
    assert remote.expected_flow_env is None
    assert repr(remote) == f"<flow {ref}>"
    # One fetch of an id in a worker; asked without its entry.
    assert daemon.asked == [ref]


def test_the_ref_of_an_id_is_its_place_and_entry(
    daemon: Stated, tmp_path: Path
) -> None:
    tool, _ = checkout(tmp_path / "c")
    daemon.flows["github.com/o/r/tools/zz_tool@v1.2.0"] = tool, tmp_path / "c"
    remote = load("github.com/o/r/tools/zz_tool@v1.2.0", {})
    assert isinstance(remote, Remote)
    flow = remote._now()  # noqa: SLF001 -- what it came to
    assert flow.ref == "github.com/o/r/tools/zz_tool:main"
    # No `files` for a package in a checkout.
    assert "files" not in spec_of(flow)


def test_a_path_inside_a_checkout_is_known_by_the_id_of_its_directory(
    daemon: Stated, tmp_path: Path
) -> None:
    root = tmp_path / "c"
    _, near = checkout(root)
    tool = package(
        root / "tools" / "zz_tool",
        "near = load('../zz_near')\n" + source("zz_tool"),
        main="__init__:zz_tool",
    )
    daemon.flows["git.test/t/r//tools/zz_tool@v1"] = tool, root
    remote = load("git.test/t/r//tools/zz_tool@v1", {})
    assert isinstance(remote, Remote)
    flow = remote._now()  # noqa: SLF001 -- what it came to
    assert flow.ref == "git.test/t/r//tools/zz_tool:main"
    near_flow = flow.globals["near"]
    assert near_flow.ref == "git.test/t/r//tools/zz_near:main"
    assert near_flow.home is not None
    assert near_flow.home.at == Path(os.path.realpath(near))


def test_a_relative_path_out_of_a_checkout_is_refused(
    daemon: Stated, tmp_path: Path
) -> None:
    root = tmp_path / "c"
    home(tmp_path / "outside", "zz_out")
    (root / "tools").mkdir(parents=True)
    (root / "tools" / "linked").symlink_to(tmp_path / "outside")
    for n, ref in enumerate(("../../../outside", "../linked")):
        tool = package(
            root / "tools" / f"t{n}",
            f"out = load({ref!r})\n" + source("zz_t"),
            main="__init__:zz_t",
        )
        id_ = f"git.test/t/r//tools/t{n}"
        daemon.flows[id_] = tool, root
        remote = load(id_, {})
        assert isinstance(remote, Remote)
        with pytest.raises(FlowRefError, match="leads out of the checkout"):
            remote._now()  # noqa: SLF001 -- what it came to


def test_a_sibling_that_is_set_up_is_loaded_by_its_id(
    daemon: Stated, tmp_path: Path
) -> None:
    root = tmp_path / "c"
    built = home(root / "built", "zz_built")
    with (built / "hmz.toml").open("a") as written:
        written.write('[exec]\nsetup = ["make"]\n')
    tool = package(
        root / "tool",
        "built = load('../built')\n" + source("zz_tool"),
        main="__init__:zz_tool",
    )
    daemon.flows["git.test/t/r//tool@v2"] = tool, root
    remote = load("git.test/t/r//tool@v2", {})
    assert isinstance(remote, Remote)
    with pytest.raises(
        FlowDefinitionError, match=r"load it by its id, git\.test/t/r//built@v2"
    ):
        remote._now()  # noqa: SLF001 -- what it came to


def test_a_sibling_no_id_can_name_is_refused(daemon: Stated, tmp_path: Path) -> None:
    root = tmp_path / "c"
    home(root / "my flow", "zz_spaced")
    tool = package(
        root / "tool",
        "spaced = load('../my flow')\n" + source("zz_tool"),
        main="__init__:zz_tool",
    )
    daemon.flows["git.test/t/r//tool"] = tool, root
    remote = load("git.test/t/r//tool", {})
    assert isinstance(remote, Remote)
    with pytest.raises(FlowRefError, match="'my flow'"):
        remote._now()  # noqa: SLF001 -- what it came to


def test_a_colon_in_a_directory_is_said_how_it_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home(tmp_path / "x:y", "zz_colon")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(FlowNotFound, match=r"\./x:y/"):
        load("./x:y", {})
    assert loaded("./x:y/").name == "zz_colon"


def test_an_id_that_is_a_directory_here_is_said_as_a_path(
    daemon: Stated, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home(tmp_path / "my.flows" / "zz", "zz_dir")
    monkeypatch.chdir(tmp_path)
    remote = load("my.flows/zz", {})
    assert isinstance(remote, Remote)
    with pytest.raises(FlowNotFound, match=r"\./my\.flows/zz"):
        _ = remote.name
    assert daemon.asked == ["my.flows/zz"]


def test_an_id_without_its_slashes_is_told_where_they_go() -> None:
    remote = load("git.example/team/flows/goal", {})
    assert isinstance(remote, Remote)
    with pytest.raises(FlowNotFound, match="`//` ends the repository"):
        _ = remote.name
    remote = load("github.com/o/r/goal", {})
    assert isinstance(remote, Remote)
    with pytest.raises(FlowNotFound) as refused:
        _ = remote.name
    assert "`//` ends" not in str(refused.value)


@pytest.mark.parametrize("kind", ["tree", "blob"])
def test_an_address_of_a_browser_is_said_as_an_id(kind: str) -> None:
    remote = load(f"github.com/o/r/{kind}/v1.2/flows/goal", {})
    assert isinstance(remote, Remote)
    with pytest.raises(FlowNotFound, match=r"github\.com/o/r/flows/goal@v1\.2"):
        _ = remote.name


@pytest.mark.parametrize(
    ("table", "names"),
    [
        ('of = "flow"\nid = "github.com/o/r/goal"', "github.com/o/r/goal"),
        ('of = "env-driver"\nurl = "git+https://x.test/r"', "git+https://x.test/r"),
    ],
)
def test_a_ref_is_no_flow_and_is_followed_nowhere(
    daemon: Stated, tmp_path: Path, table: str, names: str
) -> None:
    at = manifest(tmp_path / "ref", f'format = "1"\ntype = "ref"\n[ref]\n{table}\n')
    with pytest.raises(FlowDefinitionError, match="is a ref") as refused:
        load(str(at), {})
    assert names in str(refused.value)
    assert daemon.asked == []


def depends(at: Path, *requirements: str) -> Path:
    home(at, "zz_dep")
    listed = ", ".join(repr(one) for one in requirements)
    text = (at / "hmz.toml").read_text()
    (at / "hmz.toml").write_text(
        text.replace('type = "flow"', f'type = "flow"\ndependencies = [{listed}]')
    )
    (at / "__init__.py").write_text(
        "raise RuntimeError('imported')\n" + (at / "__init__.py").read_text()
    )
    return at


@pytest.mark.parametrize(
    "requirement",
    [
        "zz-nothing-installed-by-this-name",
        "pydantic<1",
        "pydantic[zz-no-such-extra-of-it]>=2; python_version >= '3'",
        "pydantic[email]",
    ],
)
def test_a_dependency_nothing_meets_is_refused_before_any_import(
    tmp_path: Path, requirement: str
) -> None:
    at = depends(tmp_path / "dep", "packaging", requirement)
    if requirement == "pydantic[email]":
        try:
            importlib.import_module("email_validator")
        except ImportError:
            pass
        else:  # pragma: no cover - only where that extra is installed
            pytest.skip("email_validator is installed here")
    elif "zz-no-such-extra" in requirement:
        # An extra the distribution does not have adds nothing, so it is met.
        with pytest.raises(FlowDefinitionError, match="imported"):
            load(str(at), {})
        return
    with pytest.raises(
        FlowDefinitionError,
        match="nothing installed in the Python of this worker meets",
    ) as refused:
        load(str(at), {})
    assert repr(requirement) in str(refused.value)
    assert "imported" not in str(refused.value)


@pytest.mark.parametrize(
    "requirement",
    [
        "zz-nothing-installed; python_version < '3'",
        "pydantic>=2",
        "pydantic @ https://example.invalid/pydantic.whl",
        "typing-extensions>=4",
    ],
)
def test_a_dependency_met_is_imported(tmp_path: Path, requirement: str) -> None:
    at = depends(tmp_path / "dep", requirement)
    with pytest.raises(FlowDefinitionError, match="imported"):
        load(str(at), {})


# --------------------------------------------------------------- `files` of FlowSpec


def test_the_files_of_a_path_package_are_told_but_caches_and_dot_directories(
    tmp_path: Path,
) -> None:
    at = home(tmp_path / "told", "zz_told")
    first = spec_of(loaded(str(at)))["files"]
    assert len(first) == 32
    assert int(first, 16) >= 0
    for junk in ("__pycache__/x.pyc", ".git/HEAD", "deep/.venv/y"):
        (at / junk).parent.mkdir(parents=True, exist_ok=True)
        (at / junk).write_text("junk")
    assert spec_of(loaded(str(at)))["files"] == first
    (at / "notes.md").write_text("n")
    second = spec_of(loaded(str(at)))["files"]
    assert second != first
    (at / "notes.md").rename(at / "other.md")
    assert spec_of(loaded(str(at)))["files"] != second


# ------------------------------------------------------------- what a package holds


def test_an_entry_may_be_in_any_module(tmp_path: Path) -> None:
    at = package(
        tmp_path / "mods",
        files={
            "zz_pkg/__init__.py": "",
            "zz_pkg/shared.py": "ANSWER = 42\n",
            "zz_pkg/loop.py": "from .shared import ANSWER\nfrom .. import zz_top\n"
            "from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow\n"
            + source("zz_loop"),
            "zz_top.py": "NAME = 'top'\n",
        },
        main="zz_pkg.loop:zz_loop",
    )
    flow = loaded(str(at))
    assert flow.globals["ANSWER"] == 42
    assert flow.globals["zz_top"].NAME == "top"


@pytest.mark.parametrize(
    ("function", "says"),
    [
        ("__init__:zz_none", "is not there"),
        ("__init__:FlowParams", "is not a flow: decorate it with @flow"),
        ("nowhere:zz_e", "importing nowhere"),
        (None, "names no function to call"),
    ],
)
def test_an_entry_that_names_no_flow_is_a_definition_error(
    tmp_path: Path, function: str | None, says: str
) -> None:
    at = package(tmp_path / "e", source("zz_e"), main=function)
    with pytest.raises(FlowDefinitionError, match=says):
        load(str(at), {})


def test_a_module_that_will_not_import_is_a_definition_error(tmp_path: Path) -> None:
    at = package(tmp_path / "broken", "raise RuntimeError('broken')\n")
    before = set(sys.modules)
    with pytest.raises(FlowDefinitionError, match="broken"):
        load(str(at), {})
    assert not {one for one in sys.modules if one.startswith("_hmz_flow_")} - before


def test_a_flow_exception_at_import_is_raised_as_it_is(tmp_path: Path) -> None:
    at = package(
        tmp_path / "raises",
        "from hmz.flows import ParamsError\nraise ParamsError('no')\n",
    )
    with pytest.raises(ParamsError, match="no"):
        load(str(at), {})


def test_a_package_with_no_init_of_its_own_is_a_package_all_the_same(
    tmp_path: Path,
) -> None:
    at = package(
        tmp_path / "single",
        files={
            "zz_single_run.py": "from hmz.flows import AgentCollection, EnvCollection, "
            "FlowParams, flow\n" + source("zz_single")
        },
        main="zz_single_run:zz_single",
    )
    (at / "__init__.py").unlink()
    assert loaded(str(at)).name == "zz_single"


def test_what_a_role_declares_is_read(tmp_path: Path) -> None:
    at = package(
        tmp_path / "typing_tutor",
        """
class Reviewer(Agent):
    permission = Permission(preset="read-only")
    skills = ("review",)
@flow
async def main(task: str, reviewer: Reviewer): ...
""",
    )
    (reviewer,) = loaded(str(at)).roles().agents
    assert reviewer.type.permission.preset == "read-only"
    assert reviewer.type.skills == ("review",)


def test_the_package_the_daemon_names_is_read_once(tmp_path: Path) -> None:
    at = home(tmp_path / "top", "zz_top")
    held = module_of(at)
    assert module_of(at) is held
    assert held.pick("main", "x").ref == f"{os.path.realpath(at)}:main"
    assert held.files is not None
    assert (
        repr(held) == f"<flow package {os.path.realpath(at)} at {os.path.realpath(at)}>"
    )


def test_params_are_read_by_the_flows_own_model(tmp_path: Path) -> None:
    at = package(
        tmp_path / "params",
        "class P(FlowParams):\n    n: int\n"
        "@flow\nasync def main(task, *, agents: AgentCollection, envs: EnvCollection, "
        "params: P): ...\n",
    )
    flow = loaded(str(at))
    assert issubclass(flow.expected_params, FlowParams)
    with pytest.raises(ParamsError):
        flow.params_of({"n": "x"})
