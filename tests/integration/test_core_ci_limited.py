"""`.github/scripts/limited.py`: a command that hangs costs its limit, and says where it hung."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

LIMITED = Path(__file__).resolve().parents[2] / ".github/scripts/limited.py"


def _limited(seconds: float, script: str) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(LIMITED), str(seconds), "sh", "-c", script]
    return subprocess.run(
        command, check=False, capture_output=True, text=True, timeout=60
    )


def test_what_ends_in_time_is_as_it_would_be_by_itself() -> None:
    ran = _limited(30, "echo one; echo two >&2; exit 3")
    assert (ran.returncode, ran.stdout) == (3, "one\ntwo\n")
    assert _limited(30, "kill -9 $$").returncode == 128 + 9


def test_what_it_leaves_running_holds_nothing_up() -> None:
    began = time.monotonic()
    ran = _limited(30, "sleep 20 & echo done")
    assert (ran.returncode, ran.stdout) == (0, "done\n")
    assert time.monotonic() - began < 15


def test_what_hangs_is_ended_with_all_it_started_and_named(tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    apart = (
        "import os, time; os.setsid(); print(os.getpid(), flush=True); time.sleep(60)"
    )
    ran = _limited(
        2,
        "echo 'test a::b has been running for over 60 seconds'\n"
        "echo 'test c::d has been running for over 60 seconds'\n"
        "echo 'test a::b ... ok'\n"
        f"echo $$ > {pids}; '{sys.executable}' -c '{apart}' >> {pids} & wait",
    )
    assert ran.returncode == 124
    assert ran.stdout.count("::error::sh did not end within 2 seconds") == 1
    assert "tests still running: c::d\n" in ran.stdout
    started = [int(one) for one in pids.read_text().split()]
    assert len(started) == 2
    until = time.monotonic() + 10
    while any(_runs(pid) for pid in started):
        assert time.monotonic() < until, "they are there"
        time.sleep(0.05)


def test_looking_at_what_hangs_has_a_bound_of_its_own(tmp_path: Path) -> None:
    """A Mac tells what each process was at, a second or more for each of however many."""
    looks = tmp_path / "sample"
    looks.write_text('#!/bin/sh\necho "looked at $1"; sleep 1\n')
    looks.chmod(0o755)
    many = "for n in 1 2 3 4 5 6 7 8 9; do sleep 60 & done; wait"
    asks = (
        "import sys; from pathlib import Path; import limited; "
        f"limited.SAMPLER = Path({str(looks)!r}); limited.LOOKS_WITHIN = 2; "
        f"sys.argv = ['limited.py', '1', 'sh', '-c', {many!r}]; sys.exit(limited.main())"
    )
    ran = subprocess.run(
        [sys.executable, "-c", asks],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
        env=os.environ | {"PYTHONPATH": str(LIMITED.parent)},
    )
    assert ran.returncode == 124, ran.stderr
    assert 1 <= ran.stdout.count("looked at ") <= 3
    assert "of its processes were not looked at" in ran.stdout


def _runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    said = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], check=False, capture_output=True
    )
    return not said.stdout.strip().startswith(b"Z") and said.stdout.strip() != b""
