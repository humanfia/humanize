"""What collecting the integration tests touches: nothing of the machine's runtime directory.

A test module asked the controller something as it was imported -- whether this machine
supervises, whether it fences -- and so started one in the runtime directory of whoever ran
the suite, before the suite had moved anything of its own there; the controller, or its record,
outlived the run. Collecting is where that happens, so collecting is what is held to it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

#: The repository's root, where the suite is collected from.
ROOT = Path(__file__).resolve().parents[2]


def _outside() -> dict[str, str]:
    """As whoever runs the suite would, and not as a test of it: no pytest of ours."""
    ours = ("PYTEST_", "COV_")
    return {name: one for name, one in os.environ.items() if not name.startswith(ours)}


def test_collecting_the_suite_starts_nothing_in_the_runtime_directory() -> None:
    # Short, as a socket's path must be, and this user's alone, as a runtime directory is:
    # under the test's own temporary directory, where a controller started in it is ended
    # with the test, as every one a test starts is.
    runtime = Path(tempfile.mkdtemp(prefix="run-"))
    collected = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-n",
            "0",
            "-p",
            "no:randomly",
            "-p",
            "no:cacheprovider",
            "tests/integration",
            *(
                str(one.relative_to(ROOT))
                for one in sorted((ROOT / "packages").glob("hmz*/tests/integration"))
            ),
        ],
        cwd=ROOT,
        env={**_outside(), "XDG_RUNTIME_DIR": str(runtime)},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    said = collected.stdout + collected.stderr
    assert "collected" in said, said[-2000:]
    assert sorted(one.name for one in runtime.iterdir()) == [], said[-2000:]


#: Two tests: the first finds that nothing here can be supervised, and the second asks.
ASKS = """
import sys

from hmz.coganchor.providers import redirect


def test_one_stands_in_for_what_it_asks():
    redirect._SUPERVISES.append((False, float("inf")))
    assert not redirect.supervises()


def test_the_next_asks_for_itself(monkeypatch):
    asked = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr("hmz.coganchor.binary.found", lambda: asked.append(1))
    redirect.supervises()
    assert asked
"""


def test_a_test_is_not_told_the_no_that_another_was(tmp_path: Path) -> None:
    """One is kept for a minute, in which every test that needs it would skip and say nothing."""
    module = tmp_path / "test_asks.py"
    module.write_text(ASKS)
    ran = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-q", "-n", "0", str(module)),
            *("-c", str(ROOT / "pyproject.toml"), "--rootdir", str(ROOT)),
            *("-p", "conftest", "-p", "no:randomly", "-p", "no:cacheprovider"),
        ],
        cwd=ROOT,
        env=_outside(),
        capture_output=True,
        text=True,
        timeout=100,
        check=False,
    )
    assert "2 passed" in ran.stdout, ran.stdout[-2000:] + ran.stderr[-2000:]
