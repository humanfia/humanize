"""`hmz.flows`, `hmz.sdk` and `hmz.envdrivers` against the stubs under `prot/`.

`prot/flow/`, `prot/sdk/` and `prot/envdriver/` each hold their package's stub.

Each package is held to its stub by mypy's stubtest: every public name the runtime has is
in the stub, every name the stub states is in the runtime, and with the same parameters.
What the runtime has and the stubs do not state is listed, each with why, in
`stubtest_allowlist_<package>.txt` beside this file.
"""

from __future__ import annotations

import os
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


@pytest.mark.parametrize(
    "package", ["hmz.flows", "hmz.sdk", "hmz.envdrivers", "hmz.harnessdrivers"]
)
def test_the_runtime_is_what_its_stub_states(package: str, tmp_path: Path) -> None:
    for tree in STUBS:
        shutil.copytree(tree / "hmz", tmp_path / "hmz", dirs_exist_ok=True)
    allowlist = Path(__file__).with_name(
        f"stubtest_allowlist_{package.removeprefix('hmz.')}.txt"
    )
    # A cache of its own: the packages' runs can overlap under pytest-xdist, and in the
    # repository's one cache one run could find mypy's database locked by another's.
    config = tmp_path / "mypy.ini"
    config.write_text(f"[mypy]\ncache_dir = {tmp_path / 'cache'}\n")
    argv = [
        sys.executable,
        "-m",
        "mypy.stubtest",
        package,
        "--mypy-config-file",
        str(config),
    ]
    if allowlist.exists():
        argv += ["--allowlist", str(allowlist)]
    done = subprocess.run(
        argv,
        cwd=ROOT,
        env={**os.environ, "MYPYPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
        timeout=240,
    )
    assert done.returncode == 0, done.stdout + done.stderr
