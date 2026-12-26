"""`hmz.flows`, `hmz.sdk`, `hmz.envdrivers`, and `hmz.harnessdrivers` against `protocol/`.

`protocol/flow/`, `protocol/sdk/`, `protocol/envdriver/`, and `protocol/harnessdriver/` each hold
their package's stub. `hmz` itself is a PEP 420 implicit namespace package shared across all
`packages/hmz-*` distributions, so it has no root `__init__.py` or `__all__`.

Each package is held to its stub by mypy's stubtest: every public name the runtime has is
in the stub, every name the stub states is in the runtime, and with the same parameters.
What the runtime has and the stubs do not state is listed, each with why, in
`stubtest_allowlist_<package>.txt` beside this file.
"""

from __future__ import annotations

import ast
import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

#: The repository: `tests/integration/` is two below it.
ROOT = Path(__file__).resolve().parents[2]


#: Each component's stubs, as one tree of `hmz` each: `hmz.sdk` is standalone, while the
#: env driver API imports the flow API's stubs.
STUBS = (
    ROOT / "protocol" / "flow" / "sdk",
    ROOT / "protocol" / "sdk" / "sdk",
    ROOT / "protocol" / "envdriver" / "sdk",
    ROOT / "protocol" / "harnessdriver" / "sdk",
)


@pytest.mark.parametrize(
    "package", ["hmz.flows", "hmz.sdk", "hmz.envdrivers", "hmz.harnessdrivers"]
)
def test_the_runtime_is_what_its_stub_states(package: str, tmp_path: Path) -> None:
    """REQ-FLOW-001, REQ-SDK-001, REQ-ENVDRV-001 and REQ-HRNDRV-001, a package apiece."""
    # `hmz.sdk` and `hmz.flows` are checked against their own stub trees alone to guarantee
    # zero cross-package stub dependency between `hmz-sdk` and `hmz-flowrt` (REQ-SDK-003).
    trees = (
        (ROOT / "protocol" / "sdk" / "sdk",)
        if package == "hmz.sdk"
        else (ROOT / "protocol" / "flow" / "sdk",)
        if package == "hmz.flows"
        else STUBS
    )
    for tree in trees:
        shutil.copytree(tree / "hmz", tmp_path / "hmz", dirs_exist_ok=True)
    allowlist = Path(__file__).with_name(
        f"stubtest_allowlist_{package.removeprefix('hmz.')}.txt"
    )
    _held(package, tmp_path, allowlist if allowlist.exists() else None)


@pytest.mark.parametrize("module", ["__init__", "engine", "profile"])
def test_a_harness_driver_is_handed_the_names_its_stub_lists(module: str) -> None:
    """REQ-HRNDRV-001: the allowlist says nothing of the engine's names to stubtest."""
    package = "hmz/harnessdrivers"
    stub = ROOT / "protocol" / "harnessdriver" / "sdk" / package / f"{module}.pyi"
    (listed,) = (
        ast.literal_eval(one.value)
        for one in ast.parse(stub.read_text(encoding="utf-8")).body
        if isinstance(one, ast.Assign) and ast.unparse(one.targets[0]) == "__all__"
    )
    named = "hmz.harnessdrivers" + f".{module}".removesuffix(".__init__")
    assert sorted(importlib.import_module(named).__all__) == sorted(listed)


def test_hmz_is_a_pep_420_namespace_package() -> None:
    import hmz

    assert hmz.__file__ is None
    assert not hasattr(hmz, "__all__")
    for tree in STUBS:
        assert (tree / "hmz" / "__init__.pyi").read_text(encoding="utf-8") == ""


def _held(package: str, stubs: Path, allowlist: Path | None) -> None:
    """Holds `package` to the stubs in `stubs/hmz` by stubtest, but for what `allowlist` lists."""
    # A cache of its own: the packages' runs can overlap under pytest-xdist, and in the
    # repository's one cache one run could find mypy's database locked by another's.
    config = stubs / "mypy.ini"
    config.write_text(f"[mypy]\ncache_dir = {stubs / 'cache'}\n")
    argv = [
        sys.executable,
        "-m",
        "mypy.stubtest",
        package,
        "--mypy-config-file",
        str(config),
    ]
    if allowlist is not None:
        argv += ["--allowlist", str(allowlist)]
    done = subprocess.run(
        argv,
        cwd=ROOT,
        env={**os.environ, "MYPYPATH": str(stubs)},
        capture_output=True,
        text=True,
        check=False,
        timeout=240,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_an_earlier_driver_still_finds_a_name_the_engine_offers_no_more() -> None:
    engine = importlib.import_module("hmz.harnessdrivers.engine")
    assert engine.ReflectiveToolProtocol.__name__ == "ReflectiveToolProtocol"
    assert "ReflectiveToolProtocol" not in engine.__all__
