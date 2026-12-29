"""`hmz.flows`: the whole of what a flow imports, gathered from its modules."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

import hmz.flows
from hmz.flows import agents, asking, defining, envs, errors, faces, hooks
from hmz.flows._internal import reflective

if TYPE_CHECKING:
    from pathlib import Path

MODULES = (agents, asking, defining, envs, errors, faces, hooks, reflective)


def test_the_package_offers_exactly_what_its_modules_do() -> None:
    offered = {name for module in MODULES for name in module.__all__}
    assert set(hmz.flows.__all__) == offered
    assert len(hmz.flows.__all__) == len(offered)


def test_each_name_offered_is_the_modules_own() -> None:
    for module in MODULES:
        for name in module.__all__:
            assert getattr(hmz.flows, name) is getattr(module, name), name


def test_each_module_is_there_once_the_package_is_imported() -> None:
    """In a process that has imported nothing else: each is imported as it is first named."""
    named = [module.__name__.rpartition(".")[2] for module in MODULES[:-1]]
    script = f"""
import sys
import hmz.flows
early = [one for one in {named!r} if f"hmz.flows.{{one}}" in sys.modules]
for one in {named!r}:
    getattr(hmz.flows, one)
assert not early, early
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=60)


def test_the_modules_no_name_is_of_are_there_too() -> None:
    """In a process that has imported nothing else, as a flow may have found them."""
    for module in ("collecting", "engine"):
        script = f"import hmz.flows; assert hmz.flows.{module}.__name__ == 'hmz.flows.{module}'"
        subprocess.run([sys.executable, "-c", script], check=True, timeout=60)


def compiled(at: Path, module: str, *argv: str, **env: str) -> tuple[str, set[str]]:
    """What a module `-m` names prints, and the modules its process compiled and kept.

    Less the package it is in, which Python itself compiles as it looks for the module. It keeps
    them apart from where they would be, so that nothing is found compiled there, by an
    installer or by another process.
    """
    kept = at / "kept" / module
    was = {n: v for n, v in os.environ.items() if n != "PYTHONDONTWRITEBYTECODE"}
    ended = subprocess.run(
        [sys.executable, "-Pm", module, *argv],
        env={**was, "PYTHONPATH": str(at), "PYTHONPYCACHEPREFIX": str(kept), **env},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    package = module.rpartition(".")[0].replace(".", "/") + "/__init__"
    every = {str(one.relative_to(kept)).split(".cpy")[0] for one in kept.rglob("*.pyc")}
    return ended.stdout, {one for one in every if not one.endswith(package)}


@pytest.fixture
def python_itself(tmp_path: Path) -> set[str]:
    """What the interpreter keeps before it runs the first line of any module `-m` names."""
    (tmp_path / "nothing").mkdir()
    (tmp_path / "nothing" / "__init__.py").touch()
    (tmp_path / "nothing" / "here.py").touch()
    _, kept = compiled(tmp_path, "nothing.here")
    return kept


def test_a_worker_keeps_nothing_it_compiled(
    tmp_path: Path, python_itself: set[str]
) -> None:
    """effects.yaml: it writes no file."""
    callback = f"token:{tmp_path / 'nobody'}"

    said, kept = compiled(tmp_path, "hmz.flows.worker", HMZ_FLOW_CALLBACK=callback)

    # It was up, with all it imports, and found no daemon.
    assert "the daemon is gone" in said
    assert kept - python_itself == set()


def test_a_worker_its_script_starts_keeps_nothing_of_a_flow(tmp_path: Path) -> None:
    """effects.yaml: it writes no file, whichever way it is started."""
    script = (
        "import sys\n"
        "from hmz.flows.worker import main\n"
        "try:\n    main([])\nfinally:\n    print(sys.dont_write_bytecode, file=sys.__stdout__)"
    )
    was = {n: v for n, v in os.environ.items() if n != "PYTHONDONTWRITEBYTECODE"}

    said = subprocess.run(
        [sys.executable, "-Pc", script],
        env={**was, "HMZ_FLOW_CALLBACK": f"token:{tmp_path / 'nobody'}"},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )

    assert "True\n" in said.stdout + said.stderr


def test_a_worker_imports_what_only_some_flows_need_no_sooner_than_they_do() -> None:
    """Every start of a flow waits for whatever is imported before it."""
    # Not `lzma`, though only what finds a flow names it: pydantic imports it by way of `zipfile`.
    late = ("hmz.flows.hooks", "hmz.flows._internal.finding", "tarfile")
    script = f"""
import sys
import hmz.flows.worker
from hmz.flows._internal import client, engine, link, serving
early = [one for one in {late!r} if one in sys.modules]
assert not early, early
"""
    subprocess.run([sys.executable, "-Pc", script], check=True, timeout=60)
