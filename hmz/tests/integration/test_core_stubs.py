"""`hmz.flows`, `hmz.sdk` and `hmz.envdrivers` against the stubs under `prot/`.

`prot/flow/`, `prot/sdk/` and `prot/envdriver/` each hold their package's stub.

Each package is held to its stub by mypy's stubtest: every public name the runtime has is
in the stub, every name the stub states is in the runtime, and with the same parameters.
What the runtime has and the stubs do not state is listed, each with why, in
`stubtest_allowlist_<package>.txt` beside this file. And what the package `hmz` itself hands
through is held, the same way, to the root stub of each tree whose protocol states it.
"""

from __future__ import annotations

import os
import pkgutil
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

#: The repository: `hmz/tests/integration/` is three below it.
ROOT = Path(__file__).resolve().parents[3]


#: Each component's stubs, as one tree of `hmz` each: the SDK's and the env driver API's
#: import the flow API's.
STUBS = (
    ROOT / "prot" / "flow",
    ROOT / "prot" / "sdk",
    ROOT / "prot" / "envdriver",
    ROOT / "prot" / "harnessdriver",
)


#: The trees whose protocol states what the package `hmz` itself hands through: a flow's, and a
#: program's using the SDK. The driver trees' `hmz` is only the package theirs is in.
ROOTED = (ROOT / "prot" / "flow", ROOT / "prot" / "sdk")


@pytest.mark.parametrize(
    "package", ["hmz.flows", "hmz.sdk", "hmz.envdrivers", "hmz.harnessdrivers"]
)
def test_the_runtime_is_what_its_stub_states(package: str, tmp_path: Path) -> None:
    for tree in STUBS:
        shutil.copytree(tree / "hmz", tmp_path / "hmz", dirs_exist_ok=True)
    allowlist = Path(__file__).with_name(
        f"stubtest_allowlist_{package.removeprefix('hmz.')}.txt"
    )
    _held(package, tmp_path, allowlist if allowlist.exists() else None)


@pytest.mark.parametrize("tree", ROOTED, ids=lambda tree: tree.name)
def test_the_package_hands_through_what_its_stub_states(
    tree: Path, tmp_path: Path
) -> None:
    import hmz

    (tmp_path / "hmz").mkdir()
    shutil.copy(tree / "hmz" / "__init__.pyi", tmp_path / "hmz")
    # The root stub alone, against all `hmz` itself has: the package's modules, which stubtest
    # walks too, are the other stubs' to state, or no protocol's; what else either side has,
    # a name handed through or one the stub states, is held.
    modules = sorted(
        one.name
        for one in pkgutil.iter_modules(hmz.__path__)
        if one.name not in hmz.__all__
    )
    allowlist = tmp_path / "allowlist.txt"
    allowlist.write_text(f"hmz\\.({'|'.join(map(re.escape, modules))})(\\..+)?\n")
    _held("hmz", tmp_path, allowlist)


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
