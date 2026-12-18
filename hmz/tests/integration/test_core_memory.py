"""What a program of Humanize's own leaves of itself: no core file (`hmz.memory`)."""

from __future__ import annotations

import subprocess
import sys

import pytest

resource = pytest.importorskip("resource")

#: Runs `hmz --version` as its own command, then says the core limit it left the process.
_PROBE = """
import resource, sys
from hmz.cli import main
sys.argv = ["hmz", "--version"]
main()
print(resource.getrlimit(resource.RLIMIT_CORE))
"""


def test_the_hmz_command_leaves_itself_a_core_limit_of_one_byte() -> None:
    _, given = resource.getrlimit(resource.RLIMIT_CORE)
    byte = 0 if given == 0 else 1
    done = subprocess.run(
        [sys.executable, "-c", _PROBE],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert done.stdout.splitlines()[-1] == str((byte, byte)), done.stdout + done.stderr
