"""`hmz.flows`: the whole of what a flow imports, gathered from its modules."""

from __future__ import annotations

import subprocess
import sys

import hmz.flows
from hmz.flows import agents, asking, defining, envs, errors, faces, hooks
from hmz.flows._internal import reflective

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
