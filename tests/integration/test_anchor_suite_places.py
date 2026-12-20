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


def test_collecting_the_suite_starts_nothing_in_the_runtime_directory() -> None:
    # Short, as a socket's path must be, and this user's alone, as a runtime directory is:
    # under the test's own temporary directory, where a controller started in it is ended
    # with the test, as every one a test starts is.
    runtime = Path(tempfile.mkdtemp(prefix="run-"))
    # As whoever runs the suite would collect it, not as a test of it: no pytest of ours.
    environ = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTEST_", "COV_"))
    }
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
        env={**environ, "XDG_RUNTIME_DIR": str(runtime)},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    said = collected.stdout + collected.stderr
    assert "collected" in said, said[-2000:]
    assert sorted(one.name for one in runtime.iterdir()) == [], said[-2000:]
