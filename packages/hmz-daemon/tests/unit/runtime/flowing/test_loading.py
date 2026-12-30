"""What a ref names, and bringing its module in: `loading`, over flows written to a temp dir."""

from __future__ import annotations

import importlib
import importlib.util
import sys
import zipfile
from types import ModuleType
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import (
    FlowDefinitionError,
    FlowLoadConflict,
    FlowNotFound,
    FlowRefError,
    ParamsError,
)
from hmz.model import Refused
from hmz.runtime.flowing.engine import FlowImpl
from hmz.runtime.flowing.index import kept
from hmz.runtime.flowing.loading import (
    FlowModule,
    Remote,
    forget,
    load,
    located,
    module_of,
    parse,
    pick,
)
from tests.support.daemon.doubles_u10 import (
    flow_dir,
    flow_file,
    manifest,
    settle,
    source,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def mine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """This project's own flows directory, empty."""
    project = settle(monkeypatch, tmp_path)
    at = project / ".hmz" / "flows"
    at.mkdir(parents=True)
    return at


def loaded(ref: str, asking: dict[str, Any] | None = None) -> FlowImpl:
    found = load(ref, {} if asking is None else asking)
    assert isinstance(found, FlowImpl)
    return found


# ------------------------------------------------------------------------------- refs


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


# --------------------------------------------------------------------------- loading


def test_a_path_loads_the_flow_there(mine: Path) -> None:
    entry = flow_dir(mine.parent / "elsewhere", "zz_alpha")
    flow = loaded(str(entry.parent))
    assert (flow.name, flow.ref) == ("zz_alpha", "zz_alpha:zz_alpha")
    assert flow.home is not None
    assert flow.home.at == entry.parent.resolve()
    assert loaded(str(entry.parent)) is flow
    assert loaded("./.hmz/elsewhere/zz_alpha") is flow
    assert loaded("./.hmz/elsewhere/zz_alpha:zz_alpha") is flow


def test_a_path_may_name_an_archive(mine: Path) -> None:
    entry = flow_dir(mine.parent / "elsewhere", "zz_packed")
    archive = mine.parent / "zz_packed.zip"
    with zipfile.ZipFile(archive, "w") as writing:
        for one in entry.parent.iterdir():
            writing.write(one, f"zz_packed/{one.name}")
    flow = loaded(str(archive))
    assert flow.ref == "zz_packed:zz_packed"
    assert flow.home is not None
    assert flow.home.at != entry.parent.resolve()


def test_a_path_with_no_manifest_says_so(mine: Path) -> None:
    (mine / "zz_bare").mkdir()
    (mine / "zz_bare" / "__init__.py").write_text(source("zz_bare"))
    with pytest.raises(FlowDefinitionError, match=r"has no hmz\.toml"):
        load("./.hmz/flows/zz_bare", {})


@pytest.mark.parametrize(
    ("ref", "says"),
    [
        ("zz_nothing", "no flow is called 'zz_nothing'"),
        ("./zz_nothing", "there is no flow at ./zz_nothing"),
        ("@nowhere/x", "no flow is called"),
    ],
)
def test_a_ref_nothing_answers_to_is_not_found(mine: Path, ref: str, says: str) -> None:
    del mine
    with pytest.raises(FlowNotFound, match=says):
        load(ref, {})


def test_a_relative_ref_needs_a_flow_asking() -> None:
    with pytest.raises(FlowRefError, match="no flow is asking"):
        load(":x", {})


def test_an_entry_point_is_named_by_its_key(mine: Path) -> None:
    flow_dir(
        mine,
        "zz_multi",
        source("zz_multi", "zz_other", "zz_third"),
        keys=("main", "other-one"),
    )
    (mine / "zz_multi" / "hmz.toml").write_text(
        manifest("zz_multi", "main", "other-one")
        .replace('"__init__:main"', '"__init__:zz_multi"')
        .replace('"__init__:other_one"', '"__init__:zz_other"')
    )
    assert loaded("@local/zz_multi:main").name == "zz_multi"
    other = loaded("@local/zz_multi:other-one")
    assert (other.name, other.ref) == ("zz_other", "zz_multi:other-one")
    with pytest.raises(FlowNotFound, match="it has main, other-one"):
        load("@local/zz_multi:zz_third", {})
    with pytest.raises(FlowNotFound, match="2 entry points, main, other-one"):
        load("@local/zz_multi", {})


def test_a_flow_is_located_by_the_key_it_is_declared_under(mine: Path) -> None:
    flow_dir(
        mine,
        "zz_keyed",
        source("zz_keyed", "zz_other"),
        keys=("main", "other-one"),
    )
    (mine / "zz_keyed" / "hmz.toml").write_text(
        manifest("zz_keyed", "main", "other-one")
        .replace('"__init__:main"', '"__init__:zz_keyed"')
        .replace('"__init__:other_one"', '"__init__:zz_other"')
    )
    where = mine / "zz_keyed"

    assert located(loaded("@local/zz_keyed:main")) == f"{where}:main"
    assert located(loaded("@local/zz_keyed:other-one")) == f"{where}:other-one"
    assert located(42) is None


def test_a_flow_made_inside_a_function_is_not_its_namesake_of_the_module(
    mine: Path,
) -> None:
    flow_dir(
        mine,
        "zz_outer",
        source("outer") + "\n\ndef make():\n"
        "    @flow(agents=AgentCollection, envs=EnvCollection, params=Params)\n"
        "    async def outer(task, *, agents, envs, params, ctx):\n"
        '        return "inner:" + task\n'
        "\n    return outer\n",
        keys=("main",),
    )
    (mine / "zz_outer" / "hmz.toml").write_text(
        manifest("zz_outer", "main").replace('"__init__:main"', '"__init__:outer"')
    )
    declared = loaded("@local/zz_outer:main")
    made = declared.globals["make"]()

    assert located(declared) == f"{mine / 'zz_outer'}:main"
    # Another flow altogether, which the same ref would not load.
    with pytest.raises(Refused, match="not imported from a file a daemon can load"):
        located(made)


#: A module of a flow's directory defining one flow, `run`.
_RUN = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def run(task, *, agents, envs, params, ctx):
    return task
"""


class _Computed(ModuleType):
    """A module whose class computes its namespace, and fails to."""

    @property
    def __dict__(self) -> dict[str, Any]:
        raise RuntimeError("computed")


def _imported(at: Path, name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """A module of a flow's directory, imported by a program under a name of its own.

    A package's `__init__.py` is imported as the package, its modules importable under it.
    """
    spec = importlib.util.spec_from_file_location(
        name,
        at,
        submodule_search_locations=[str(at.parent)]
        if at.name == "__init__.py"
        else None,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def test_a_flow_is_located_by_its_module_as_well_as_its_name(
    mine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = mine / "zz_runs"
    at.mkdir()
    (at / "__init__.py").write_text("")
    for one in ("left", "right", "third"):
        (at / f"{one}.py").write_text(_RUN)
    (at / "hmz.toml").write_text(
        manifest("zz_runs", "first", "second")
        .replace('"__init__:first"', '"left:run"')
        .replace('"__init__:second"', '"right:run"')
    )

    right = _imported(at / "right.py", "zz_runs_right", monkeypatch)
    # A module that loads only when an attribute is first asked of it, and fails as it does:
    # looking through every module there is asks it for none.
    (mine / "zz_lazy.py").write_text("raise RuntimeError('loaded')\n")
    spec = importlib.util.spec_from_file_location("zz_lazy", mine / "zz_lazy.py")
    assert spec is not None
    assert spec.loader is not None
    spec.loader = importlib.util.LazyLoader(spec.loader)
    lazy = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "zz_lazy", lazy)
    spec.loader.exec_module(lazy)
    # And one whose class computes its namespace, failing as it does.
    monkeypatch.setitem(sys.modules, "zz_computed", _Computed("zz_computed"))

    assert located(right.run) == f"{at}:second"
    # A flow of the same name its `hmz.toml` declares no entry of, in a module of its own.
    with pytest.raises(Refused, match="declares no entry point of it"):
        located(_imported(at / "third.py", "zz_runs_third", monkeypatch).run)


def test_a_flow_a_module_hands_out_from_another_is_that_modules_entry(
    mine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = mine / "zz_handed"
    at.mkdir()
    (at / "__init__.py").write_text("from .impl import run\n")
    (at / "impl.py").write_text(_RUN)
    (at / "hmz.toml").write_text(manifest("zz_handed", "run"))

    try:
        package = _imported(at / "__init__.py", "zz_handed_own", monkeypatch)

        assert located(package.run) == f"{at}:run"
    finally:
        sys.modules.pop("zz_handed_own.impl", None)


def test_a_flow_its_module_no_longer_hands_out_by_the_entrys_name_is_no_entry(
    mine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = mine / "zz_rebound"
    at.mkdir()
    (at / "__init__.py").write_text(
        _RUN + "\n\nsaved = run\n\nfrom .other import run  # noqa: E402, F811\n"
    )
    (at / "other.py").write_text(_RUN)
    (at / "hmz.toml").write_text(
        manifest("zz_rebound", "main").replace('"__init__:main"', '"__init__:run"')
    )

    try:
        package = _imported(at / "__init__.py", "zz_rebound_own", monkeypatch)

        assert located(package.run) == f"{at}:main"
        # Defined in the module the entry names, by the entry's name, and not what it hands
        # out by that name, which is what loading the entry loads.
        with pytest.raises(Refused, match="declares no entry point of it"):
            located(package.saved)
    finally:
        sys.modules.pop("zz_rebound_own.other", None)


def test_a_module_a_package_of_its_name_shadows_is_no_entry(
    mine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = mine / "zz_shadowed"
    (at / "job").mkdir(parents=True)
    (at / "__init__.py").write_text("")
    (at / "job.py").write_text(_RUN)
    (at / "job" / "__init__.py").write_text(_RUN)
    (at / "hmz.toml").write_text(
        manifest("zz_shadowed", "main").replace('"__init__:main"', '"job:run"')
    )

    package = _imported(at / "job" / "__init__.py", "zz_shadowed_job", monkeypatch)
    assert located(package.run) == f"{at}:main"
    # Importing `job` finds the package, so the flow a daemon runs is not this one.
    with pytest.raises(Refused, match="declares no entry point of it"):
        located(_imported(at / "job.py", "zz_shadowed_module", monkeypatch).run)


def test_a_flow_from_no_file_a_daemon_imports_is_refused_however_it_was_found(
    mine: Path,
) -> None:
    flow_dir(
        mine,
        "zz_made",
        source() + "\n\ndef make():\n"
        "    @flow(agents=AgentCollection, envs=EnvCollection, params=Params)\n"
        "    async def made(task, *, agents, envs, params, ctx):\n"
        "        return task\n"
        "\n    return made\n"
        "\n\nmade = make()\n",
        keys=("main",),
    )
    (mine / "zz_made" / "hmz.toml").write_text(
        manifest("zz_made", "main").replace('"__init__:main"', '"__init__:made"')
    )
    # Made inside a function, though its module and its `hmz.toml` hand it out.
    made = loaded("@local/zz_made:main")
    # Defined as of the file of a flow that is loaded, so that where it comes from is not
    # what refuses them.
    code = compile(_RUN, str(mine / "zz_made" / "__init__.py"), "exec")
    script: dict[str, Any] = {"__name__": "__main__", "__file__": str(mine / "x.py")}
    exec(code, script)  # noqa: S102
    nameless: dict[str, Any] = {"__name__": "zz_nameless"}
    exec(code, nameless)  # noqa: S102

    for one in (made, script["run"], nameless["run"]):
        with pytest.raises(Refused, match="not imported from a file a daemon can load"):
            located(one)


def test_an_entry_point_may_be_in_any_module(mine: Path) -> None:
    at = mine / "zz_mods"
    (at / "pkg").mkdir(parents=True)
    (at / "pkg" / "__init__.py").write_text("")
    (at / "pkg" / "shared.py").write_text("ANSWER = 42\n")
    (at / "pkg" / "loop.py").write_text(
        "from .shared import ANSWER\nfrom .. import top\n" + source("zz_loop")
    )
    (at / "top.py").write_text("NAME = 'top'\n")
    (at / "hmz.toml").write_text(manifest("zz_mods", "x", module="pkg.loop"))
    (at / "hmz.toml").write_text(
        (at / "hmz.toml").read_text().replace("pkg.loop:x", "pkg.loop:zz_loop")
    )
    flow = loaded("@local/zz_mods")
    assert flow.globals["ANSWER"] == 42
    assert flow.globals["top"].NAME == "top"
    import top  # pyright: ignore[reportMissingImports]

    assert top is flow.globals["top"]
    forget()
    assert "top" not in sys.modules


@pytest.mark.parametrize(
    ("function", "says"),
    [
        ("__init__:zz_none", "is not there"),
        ("__init__:Params", "is not a flow: decorate it with @flow"),
        ("nowhere:zz_e", "importing nowhere"),
    ],
)
def test_an_entry_point_that_names_no_flow_is_a_definition_error(
    mine: Path, function: str, says: str
) -> None:
    entry = flow_dir(mine, "zz_e")
    (entry.parent / "hmz.toml").write_text(
        manifest("zz_e").replace('"__init__:zz_e"', f'"{function}"')
    )
    with pytest.raises(FlowDefinitionError, match=says):
        load("@local/zz_e", {})


def test_a_flow_finds_its_neighbours(mine: Path) -> None:
    flow_dir(
        mine, "zz_left", source("zz_left", "zz_inner"), keys=("zz_left", "zz_inner")
    )
    flow_dir(mine / "apart", "zz_right")
    flow_dir(mine / "apart", "zz_close")
    left = loaded("@local/zz_left:zz_left")
    right = loaded("./.hmz/flows/apart/zz_right")
    asking = dict(left.globals)
    assert loaded(":zz_inner", asking).name == "zz_inner"
    with pytest.raises(FlowNotFound, match="no entry point 'zz_none'"):
        load(":zz_none", asking)
    assert loaded("zz_close", dict(right.globals)).name == "zz_close"


def test_a_flow_named_by_its_path_finds_a_flow_beside_it(mine: Path) -> None:
    apart = mine.parent.parent / "apart"
    flow_dir(apart, "zz_one")
    flow_dir(apart, "zz_two")
    one = loaded(str(apart / "zz_one"))
    assert loaded("zz_two", dict(one.globals)).name == "zz_two"


def test_a_flow_installed_out_of_an_index_finds_what_was_installed_beside_it(
    mine: Path,
) -> None:
    flow_file(mine / "deeper", "zz_gamma")
    flow_dir(kept("theirs") / "alice", "zz_kernel")
    flow_dir(kept("theirs"), "zz_base")
    kernel = loaded(str(kept("theirs") / "alice" / "zz_kernel"))
    assert loaded("zz_base", dict(kernel.globals)).name == "zz_base"
    with pytest.raises(FlowNotFound, match="@local/zz_gamma"):
        load("zz_gamma", dict(kernel.globals))
    assert loaded("@local/zz_gamma", dict(kernel.globals)).name == "zz_gamma"


def test_a_module_that_will_not_import_is_a_definition_error(mine: Path) -> None:
    flow_dir(mine, "zz_broken", "raise RuntimeError('broken')\n")
    with pytest.raises(FlowDefinitionError, match="broken"):
        load("@local/zz_broken", {})
    assert "zz_broken" not in sys.modules


def test_a_flow_exception_at_import_is_raised_as_it_is(mine: Path) -> None:
    flow_dir(
        mine,
        "zz_raises",
        "from hmz.flows import ParamsError\nraise ParamsError('no')\n",
    )
    with pytest.raises(ParamsError, match="no"):
        load("@local/zz_raises", {})


def test_a_module_that_would_replace_another_is_refused(mine: Path) -> None:
    entry = flow_dir(mine, "zz_shadow")
    (entry.parent / "json.py").write_text("x = 1\n")
    with pytest.raises(FlowLoadConflict, match="'json'"):
        load("@local/zz_shadow", {})


def test_what_a_flow_keeps_beside_it_is_one_module_by_either_name(mine: Path) -> None:
    entry = flow_dir(
        mine,
        "zz_parent",
        "from zz_helper import ANSWER\nfrom . import zz_helper as RELATIVE\n"
        + source("zz_parent"),
    )
    (entry.parent / "zz_helper.py").write_text("ANSWER = 42\n")
    (entry.parent / "zz_lazy.py").write_text("from . import zz_helper\n")
    flow = loaded("@local/zz_parent")
    assert flow.globals["ANSWER"] == 42
    assert sys.modules["zz_helper"] is flow.globals["RELATIVE"]
    assert sys.modules["zz_helper"] is sys.modules["zz_parent.zz_helper"]
    assert importlib.import_module("zz_lazy").zz_helper is flow.globals["RELATIVE"]
    # A new file must not answer unrelated imports in the daemon after the load.
    (entry.parent / "zz_later.py").touch()
    importlib.invalidate_caches()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("zz_later")
    forget()
    assert "zz_helper" not in sys.modules
    assert "zz_parent" not in sys.modules


# --------------------------------------------------------------------------- modules


def test_a_module_is_imported_once_and_again_when_it_changes(mine: Path) -> None:
    entry = flow_dir(mine, "zz_mod")
    held = module_of(entry.parent, None)
    assert isinstance(held, FlowModule)
    assert (held.name, held.stem, held.verse, held.pins, held.keys()) == (
        "zz_mod",
        "zz_mod",
        mine,
        0,
        ["zz_mod"],
    )
    assert repr(held) == f"<flow zz_mod at {mine / 'zz_mod'}>"
    assert module_of(entry.parent, None) is held
    entry.write_text(source("zz_mod", doc="Changed now."))
    again = module_of(entry.parent, None)
    assert again is not held
    assert again.flows()["zz_mod"].description == "Changed now."


def test_a_flow_whose_entry_point_is_a_module_of_its_own(mine: Path) -> None:
    entry = flow_file(mine, "zz_single")
    held = module_of(entry.parent, None)
    assert (held.at, held.stem, held.verse) == (entry.parent, "zz_single", mine)
    assert pick(held, "", "zz_single").name == "zz_single"


def test_a_flow_whose_entry_point_is_a_link_is_still_its_directory(mine: Path) -> None:
    # Its `__init__.py` kept somewhere else under another name, and linked in.
    kept_ = flow_file(mine.parent / "elsewhere", "zz_kept", source("zz_linked"))
    at = mine / "zz_linked"
    (at / "skills").mkdir(parents=True)
    (at / "__init__.py").symlink_to(kept_)
    (at / "hmz.toml").write_text(manifest("zz_linked"))
    flow = loaded("@local/zz_linked")
    assert flow.ref == "zz_linked:zz_linked"
    assert flow.home is not None
    assert flow.home.at == at.resolve()


def test_a_flow_loading_another_as_it_is_imported(mine: Path) -> None:
    flow_dir(mine, "zz_lender")
    entry = flow_dir(
        mine,
        "zz_borrower",
        "from hmz.flows import load\nlent = load('zz_lender')\n"
        + source("zz_borrower"),
    )
    held = module_of(entry.parent, None)
    assert held.module.lent.name == "zz_lender"
    assert list(held.flows()) == ["zz_borrower"]


def test_forget_under_a_directory_leaves_the_rest(mine: Path) -> None:
    near = module_of(flow_dir(mine, "zz_near").parent, None)
    far = module_of(flow_dir(mine.parent / "far", "zz_far").parent, None)
    forget(mine.parent / "far")
    assert module_of(near.at, None) is near
    assert module_of(far.at, None) is not far
    forget()
    assert module_of(near.at, None) is not near


# ---------------------------------------------------------------------------- remote


def test_a_repository_ref_is_not_fetched_until_it_is_used(tmp_path: Path) -> None:
    remote = load("git+file:///srv/nowhere@v1#tools/zz_tool", {})
    assert isinstance(remote, Remote)
    assert (
        repr(remote) == "<flow git+file:///srv/nowhere@v1#tools/zz_tool (not fetched)>"
    )
    checkout = tmp_path / "checkout"
    flow_dir(checkout / "tools", "zz_tool")
    flow = remote.settle(checkout, None)
    assert flow.name == "zz_tool"
    assert remote.flow is flow
    assert remote.name == "zz_tool"
    assert remote.description is None
    assert remote.resumable is False
    assert remote.expected_params is flow.expected_params
    assert remote.expected_agents is flow.expected_agents
    assert remote.expected_envs is flow.expected_envs
    assert "(not fetched)" not in repr(remote)


def test_a_repository_with_no_flow_where_it_says_says_so(tmp_path: Path) -> None:
    remote = load("git+file:///srv/r#zz_old", {})
    assert isinstance(remote, Remote)
    (tmp_path / "zz_old").mkdir()
    with pytest.raises(FlowNotFound, match="has no flow in zz_old, which holds no"):
        remote.settle(tmp_path, None)
    root = load("git+file:///srv/r", {})
    assert isinstance(root, Remote)
    with pytest.raises(FlowNotFound, match="has no flow in its root"):
        root.settle(tmp_path, None)


def test_what_signs_in_to_a_repository_is_not_shown_where_it_holds_no_such_flow(
    tmp_path: Path,
) -> None:
    signed = "git+https://me:TOKEN@h.test/r"
    remote = load(signed, {})
    assert isinstance(remote, Remote)
    with pytest.raises(FlowNotFound) as failed:
        remote.settle(tmp_path, None)
    assert str(failed.value).startswith(
        "git+https://***@h.test/r: https://***@h.test/r has no flow in its root"
    )
    flow_dir(tmp_path, "zz_signed")
    other = load(f"{signed}#zz_signed:nosuch", {})
    assert isinstance(other, Remote)
    with pytest.raises(FlowNotFound) as failed:
        other.settle(tmp_path, None)
    assert str(failed.value).startswith("git+https://***@h.test/r#zz_signed:nosuch: ")
    assert "TOKEN" not in repr(other)


@pytest.mark.parametrize(
    "ref",
    [
        "git+ftp://me:TOKEN@h.test/r",
        "git+https://me:TOKEN@h.test/",
        "git+https://me:TOKEN@h.test/r#my flow",
        "git+https://me:p@TOKEN@h.test/r#my flow",
        "git+https://me:TOKEN#p@h.test/r",
        "git+https://TOKEN#p@h.test/r",
        "git+https://me:TOKEN/p@h.test/r",
        "git+https://me:TOKEN\u2100@h.test/r",
        "https://me:TOKEN@h.test/r",
        "https://me:TOKEN@h.test/r:a b",
        "https://me:TOKEN@h.test/r#flow",
    ],
)
def test_what_signs_in_to_a_repository_is_not_shown_of_a_ref_written_wrong(
    ref: str,
) -> None:
    with pytest.raises(FlowRefError) as failed:
        load(ref, {})
    assert "***@h.test/" in str(failed.value)
    assert "TOKEN" not in str(failed.value)
