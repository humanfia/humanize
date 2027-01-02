"""`.github/scripts/ci-run-task.sh` says which test left the machine directory everybody shares."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / ".github/scripts"


def _runs(task: str, shared: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPTS / "ci-run-task.sh"), "run", task],
        env={**os.environ, "CI_SHARED_DIRECTORY": str(shared), "GITHUB_ACTIONS": ""},
        cwd=SCRIPTS.parents[1],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_a_task_that_leaves_it_fails(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    ran = _runs("__test/pass", shared)
    assert ran.returncode == 0, ran.stderr
    assert "::error::" not in ran.stderr
    ran = _runs("__test/shared", shared)
    assert ran.returncode == 1
    assert f"::error::__test/shared left {shared}" in ran.stderr
    # One that was there before is of nobody here, and what failed fails with its own status.
    assert _runs("__test/pass", shared).returncode == 0
    assert _runs("__test/fail", shared).returncode == 42


@pytest.mark.skipif(sys.platform != "linux", reason="`stat` of GNU")
def test_a_task_has_a_runtime_directory_of_its_own(tmp_path: Path) -> None:
    ran = _runs("__test/runtime", tmp_path / "shared")
    modes, at = ran.stdout.split()
    assert modes == "700"
    assert Path(at).parent == Path.home() / ".cache"
    assert not Path(at).exists()


@pytest.mark.skipif(sys.platform != "linux", reason="it tells less elsewhere")
def test_who_made_it_is_told(tmp_path: Path) -> None:
    shared, log, home = tmp_path / "shared", tmp_path / "log", tmp_path / "home"
    script = "import sys, time; open(sys.argv[1] + '/harness.log', 'w'); time.sleep(60)"
    watching = subprocess.Popen(
        [sys.executable, str(SCRIPTS / "shared_directory.py"), str(log), str(shared)]
    )
    shared_by = None
    try:
        time.sleep(1)
        made = f"import os, sys; os.mkdir(sys.argv[1]); {script}"
        shared_by = subprocess.Popen(
            [sys.executable, "-c", made, str(shared), "coganchor"],
            env={"HOME": str(home), "XDG_RUNTIME_DIR": "/"},
        )
        until = time.monotonic() + 30
        while not (log.exists() and log.read_text().endswith("\n")):
            assert time.monotonic() < until
            time.sleep(0.05)
    finally:
        for one in (watching, shared_by):
            if one is not None:
                one.kill()
                one.wait()
    assert shared_by is not None
    said = log.read_text()
    assert f"{shared} was made" in said
    line = next(one for one in said.splitlines() if f"pid {shared_by.pid} " in one)
    assert f"HOME={home} (gone), XDG_RUNTIME_DIR=/, TMPDIR=unset" in line
    assert " coganchor" in line
