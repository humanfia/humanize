"""A failed integration test shows what became of its daemons, whichever part of it failed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

#: A test whose daemon wrote something down, and which fails as `FAILS` says.
FAILING = """
import os
from pathlib import Path

import pytest

from hmz.sdk import Client


def _fails():
    with Client.local():
        log = Path(os.environ["XDG_RUNTIME_DIR"], "hmz", "daemon.log")
        with log.open("a") as to:
            # Put together here, as the source of this is shown as well.
            to.write(" ".join(("why", "it", "went")) + "\\n")
        raise OSError("it did not answer")


@pytest.fixture
def broken():
    _fails()


def test_setup(broken):
    pass


def test_call():
    _fails()
"""


@pytest.mark.parametrize("part", ["setup", "call"])
def test_a_failure_shows_the_log_and_the_threads_of_its_daemon(
    tmp_path: Path, part: str
) -> None:
    given = tmp_path / "tests" / "integration" / "test_failing.py"
    given.parent.mkdir(parents=True)
    given.write_text(FAILING)
    outside = {
        name: one
        for name, one in os.environ.items()
        if not name.startswith(("PYTEST_", "COV_"))
    }

    ran = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-c", str(ROOT / "pyproject.toml")),
            *("-q", "-n", "0", "-p", "no:cacheprovider", f"{given}::test_{part}"),
        ],
        cwd=ROOT,
        env=outside,
        capture_output=True,
        text=True,
        timeout=200,
        check=False,
    )

    assert ran.returncode == 1, ran.stdout[-2000:] + ran.stderr[-2000:]
    assert "it did not answer" in ran.stdout
    _, shown, log = ran.stdout.partition("- daemon.log: ")
    assert shown
    assert "why it went" in log
    if sys.platform == "linux":
        assert "- hmz-daemon (pid " in ran.stdout
        assert "tokio" in ran.stdout.partition("- hmz-daemon (pid ")[2]
