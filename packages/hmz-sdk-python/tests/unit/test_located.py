"""`hmz.sdk.running.located`: the entry point of its flow that a function imported here is."""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType
from typing import TYPE_CHECKING, Any

import pytest

from hmz.sdk import Refused
from hmz.sdk.running import located

if TYPE_CHECKING:
    from pathlib import Path

#: A module of a flow's directory defining one flow, `run`.
RUN = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


@flow
async def run(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
    return task
"""

#: The same made inside a function, `make`.
MADE = """
from hmz.flows import AgentCollection, EnvCollection, FlowParams, flow


def make():
    @flow
    async def run(task, *, agents: AgentCollection, envs: EnvCollection, params: FlowParams):
        return task

    return run
"""

UNDECLARED = "declares no entry point of it"
UNLOADABLE = "not imported from a file a daemon can load"


class _Computed(ModuleType):
    """A module whose class computes its namespace, and fails to."""

    @property
    def __dict__(self) -> dict[str, Any]:  # pyright: ignore[reportIncompatibleVariableOverride]
        raise RuntimeError("computed")


@pytest.fixture
def package(tmp_path: Path) -> Path:
    at = tmp_path.resolve() / "flows/zz_flow"
    at.mkdir(parents=True)
    return at


@pytest.fixture
def imports(package: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Imports a file of the flow's as a program would, under a name of its own."""

    def imported(name: str, file: str) -> Any:
        at = package / file
        beside = [str(at.parent)] if at.name == "__init__.py" else None
        spec = importlib.util.spec_from_file_location(
            name, at, submodule_search_locations=beside
        )
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        return module

    before = set(sys.modules)
    yield imported
    for name in set(sys.modules) - before:
        if name.startswith("zz_"):
            del sys.modules[name]


def declares(package: Path, **entries: str) -> None:
    said = "".join(
        f'[entries.{key}]\nfunction = "{to}"\n' for key, to in entries.items()
    )
    (package / "hmz.toml").write_text(
        f'format = "0"\ntype = "flow"\nid = "zz_flow"\nname = "x"\n{said}'
    )


def writes(package: Path, **modules: str) -> None:
    for name, text in modules.items():
        at = package / f"{name.replace('_of_', '/')}.py"
        at.parent.mkdir(exist_ok=True)
        at.write_text(text)


def test_a_flow_is_its_directory_and_the_key_it_is_declared_under(
    package: Path, imports: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """By the module it is of as well as by its name, and whatever else is imported."""
    declares(package, first="left:run", second="right:run")
    writes(package, __init__="", left=RUN, right=RUN, third=RUN)
    # A module that loads only once an attribute of it is asked for, and fails as it does; and
    # one that fails to say what it holds.
    (tmp_path / "zz_lazy.py").write_text("raise RuntimeError('loaded')\n")
    spec = importlib.util.spec_from_file_location("zz_lazy", tmp_path / "zz_lazy.py")
    assert spec is not None
    assert spec.loader is not None
    spec.loader = importlib.util.LazyLoader(spec.loader)
    lazy = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "zz_lazy", lazy)
    spec.loader.exec_module(lazy)
    monkeypatch.setitem(sys.modules, "zz_computed", _Computed("zz_computed"))

    assert located(imports("zz_right", "right.py").run) == f"{package}:second"
    assert located(imports("zz_left", "left.py").run) == f"{package}:first"
    with pytest.raises(Refused, match=UNDECLARED):
        located(imports("zz_third", "third.py").run)


def test_a_flow_handed_on_by_the_module_an_entry_names_is_that_entry(
    package: Path, imports: Any
) -> None:
    declares(package, main="__init__:run")
    writes(package, __init__="from .impl import run\n", impl=RUN)

    assert located(imports("zz_handed", "__init__.py").run) == f"{package}:main"


def test_a_flow_its_module_replaced_is_no_entry(package: Path, imports: Any) -> None:
    declares(package, main="__init__:run")
    writes(
        package, __init__=f"{RUN}\n\nsaved = run\n\nfrom .other import run\n", other=RUN
    )
    replaced = imports("zz_replaced", "__init__.py")

    assert located(replaced.run) == f"{package}:main"
    with pytest.raises(Refused, match=UNDECLARED):
        located(replaced.saved)


def test_a_module_that_a_package_of_its_name_shadows_is_no_entry(
    package: Path, imports: Any
) -> None:
    declares(package, main="job:run")
    writes(package, __init__="", job=RUN, job_of___init__=RUN)

    shadowing = imports("zz_job_package", "job/__init__.py")
    assert located(shadowing.run) == f"{package}:main"
    with pytest.raises(Refused, match=UNDECLARED):
        located(imports("zz_job_module", "job.py").run)


def test_a_flow_of_no_file_a_daemon_loads_is_refused(
    package: Path, imports: Any
) -> None:
    """Though a flow of its name is declared there, which is another."""
    declares(package, main="__init__:run", made="made:run")
    writes(package, __init__=f"{RUN}\n\n{MADE}", made=f"{MADE}\n\nrun = make()\n")
    whole = imports("zz_whole", "__init__.py")
    assert located(whole.run) == f"{package}:main"
    code = compile(RUN, str(package / "__init__.py"), "exec")
    script: dict[str, Any] = {"__name__": "__main__", "__file__": str(package / "x.py")}
    nameless: dict[str, Any] = {"__name__": "zz_nameless"}
    for names in (script, nameless):
        exec(code, names)  # noqa: S102

    for one in (
        whole.make(),
        imports("zz_made", "made.py").run,
        script["run"],
        nameless["run"],
    ):
        with pytest.raises(Refused, match=UNLOADABLE):
            located(one)


def test_a_flow_of_no_flow_s_directory_is_refused(package: Path, imports: Any) -> None:
    writes(package, __init__=RUN)
    loose = imports("zz_loose", "__init__.py")

    with pytest.raises(Refused, match=UNLOADABLE):
        located(loose.run)
    (package / "hmz.toml").write_text('type = "flowverse"\n')
    with pytest.raises(Refused, match="holds a flowverse, not a flow"):
        located(loose.run)
