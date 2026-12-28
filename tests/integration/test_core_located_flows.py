"""What `hmz.sdk` sends a flow to a daemon as: the entry its `hmz.toml` declares it as, or none."""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows._internal.modules import module_of
from hmz.sdk import Refused
from hmz.sdk.running import located
from tests.support.core.doubles_callback import HEAD, package
from tests.support.core.doubles_drivers import Stated, stated

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: One flow, `run`.
RUN = """

@flow(agents=AgentCollection, envs=EnvCollection, params=FlowParams)
async def run(task, *, agents, envs, params, ctx):
    return task
"""
#: One made inside a function, `made` in its module all the same.
MADE = (
    "\n\ndef make():"
    + RUN.replace("\n", "\n    ")
    + "\n    return run\n\nmade = make()\n"
)

NO_ENTRY = "declares no entry point of it"
NO_FILE = "not imported from a file a daemon can load"


@pytest.fixture(autouse=True)
def daemon() -> Iterator[Stated]:
    """What answers where a flow is."""
    yield from stated()


@pytest.fixture
def imported() -> Iterator[Any]:
    """Imports a module of a flow as a program does, under a name of its own."""
    before = set(sys.modules)

    def imports(at: Path, name: str) -> Any:
        inside = [str(at.parent)] if at.name == "__init__.py" else None
        spec = importlib.util.spec_from_file_location(
            name, at, submodule_search_locations=inside
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module

    yield imports
    for name in set(sys.modules) - before:
        if name.startswith("zz_"):
            del sys.modules[name]


def test_a_flow_is_sent_as_the_key_it_is_declared_under(tmp_path: Path) -> None:
    entries: dict[str, Any] = {"main": "__init__:run", "other-one": "__init__:run"}
    at = package(tmp_path / "keyed", RUN, **entries)
    held = module_of(at)
    for key in entries:
        assert located(held.pick(key, "x")) == f"{at}:{key}"


def test_a_flow_is_told_by_its_module_as_well_as_its_name(
    tmp_path: Path, imported: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {f"{one}.py": HEAD + RUN for one in ("left", "right", "third")}
    at = package(tmp_path / "runs", files=files, first="left:run", second="right:run")

    # One that loads only as it is asked for something, and fails as it does: to look through
    # every module there is asks it for nothing.
    (tmp_path / "lazy.py").write_text("raise RuntimeError('loaded')\n")
    spec = importlib.util.spec_from_file_location("zz_lazy", tmp_path / "lazy.py")
    assert spec is not None
    assert spec.loader is not None
    spec.loader = importlib.util.LazyLoader(spec.loader)
    lazy = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "zz_lazy", lazy)
    spec.loader.exec_module(lazy)

    assert located(imported(at / "right.py", "zz_right").run) == f"{at}:second"
    with pytest.raises(Refused, match=NO_ENTRY):
        located(imported(at / "third.py", "zz_third").run)


def test_a_flow_is_what_the_module_of_its_entry_hands_out(
    tmp_path: Path, imported: Any
) -> None:
    impl = {"impl.py": HEAD + RUN}
    at = package(
        tmp_path / "handed",
        "\nfrom .impl import run\n",
        files=impl,
        main="__init__:run",
    )
    assert located(imported(at / "__init__.py", "zz_handed").run) == f"{at}:main"

    # Defined under the name the entry has, which is another flow by the time it is loaded.
    at = package(
        tmp_path / "rebound",
        RUN + "\nsaved = run\nfrom .impl import run\n",
        files=impl,
        main="__init__:run",
    )
    module = imported(at / "__init__.py", "zz_rebound")
    assert located(module.run) == f"{at}:main"
    with pytest.raises(Refused, match=NO_ENTRY):
        located(module.saved)


def test_a_module_that_a_package_of_its_name_hides_is_no_entry(
    tmp_path: Path, imported: Any
) -> None:
    files = {"job.py": HEAD + RUN, "job/__init__.py": HEAD + RUN}
    at = package(tmp_path / "hidden", files=files, main="job:run")
    assert located(imported(at / "job" / "__init__.py", "zz_job").run) == f"{at}:main"
    with pytest.raises(Refused, match=NO_ENTRY):
        located(imported(at / "job.py", "zz_hidden").run)


def test_a_flow_no_daemon_could_load_is_refused(tmp_path: Path, imported: Any) -> None:
    at = package(tmp_path / "made", MADE, main="__init__:made")
    module = imported(at / "__init__.py", "zz_made")
    # Compiled as of the file of a flow, so that it is not that which refuses these.
    code = compile(HEAD + RUN, str(at / "__init__.py"), "exec")
    script: dict[str, Any] = {"__name__": "__main__", "__file__": str(at / "x.py")}
    exec(code, script)  # noqa: S102
    nameless: dict[str, Any] = {"__name__": "zz_nameless"}
    exec(code, nameless)  # noqa: S102
    for one in (module.made, module.make(), script["run"], nameless["run"]):
        with pytest.raises(Refused, match=NO_FILE):
            located(one)
    for name, file in {"__main__": str(at / "x.py"), "zz_none": None}.items():
        module = ModuleType(name)
        if file is not None:
            module.__file__ = file
        with pytest.raises(Refused, match="not imported from a file"):
            located(module)
