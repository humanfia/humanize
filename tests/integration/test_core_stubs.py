"""`hmz.flows` and `hmz.sdk` against the stubs under `protocol/flow/` and `protocol/sdk/`.

Each package is held to its stub by mypy's stubtest: every public name the runtime has is
in the stub, every name the stub states is in the runtime, and with the same parameters.
What the runtime has and the protocol does not state is listed, each with why, in
`stubtest_allowlist_<package>.txt` beside this file.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

#: The repository: `tests/integration/` is two below it.
ROOT = Path(__file__).resolve().parents[2]


#: Each component's stubs, as one tree of `hmz` each: the SDK's import the flow API's.
STUBS = (ROOT / "protocol" / "flow", ROOT / "protocol" / "sdk")


@pytest.mark.parametrize("package", ["hmz.flows", "hmz.sdk"])
def test_the_runtime_is_what_its_stub_states(package: str, tmp_path: Path) -> None:
    for tree in STUBS:
        shutil.copytree(tree / "hmz", tmp_path / "hmz", dirs_exist_ok=True)
    allowlist = Path(__file__).with_name(
        f"stubtest_allowlist_{package.removeprefix('hmz.')}.txt"
    )
    argv = [sys.executable, "-m", "mypy.stubtest", package]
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
