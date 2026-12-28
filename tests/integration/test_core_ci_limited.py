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


def _looked_at(
    tmp_path: Path, looks: str, script: str, *, within: int = 20
) -> subprocess.CompletedProcess[str]:
    """Runs what hangs for a second, on a machine whose `sample` is `looks`."""
    sample = tmp_path / "sample"
    sample.write_text(f"#!/bin/sh\n{looks}\n")
    sample.chmod(0o755)
    asks = (
        "import sys; from pathlib import Path; import limited; "
        f"limited.SAMPLER = Path({str(sample)!r}); limited.LOOKS_WITHIN = {within}; "
        f"sys.argv = ['limited.py', '1', 'sh', '-c', {script!r}]; sys.exit(limited.main())"
    )
    ran = subprocess.run(
        [sys.executable, "-c", asks],
        check=False,
        capture_output=True,
        text=True,
        timeout=50,
        env=os.environ | {"PYTHONPATH": str(LIMITED.parent)},
    )
    assert ran.returncode == 124, ran.stderr
    return ran


def test_looking_at_what_hangs_has_a_bound_of_its_own(tmp_path: Path) -> None:
    """A Mac tells what each process was at, a second or more for each of however many."""
    many = "for n in $(seq 40); do sleep 60 & done; wait"
    began = time.monotonic()
    ran = _looked_at(tmp_path, 'echo "looked at $1"; sleep 1', many, within=2)
    assert time.monotonic() - began < 15
    # Of 41, those that several looks at a time come to in two seconds.
    looked = ran.stdout.count("looked at ")
    assert 1 <= looked <= 12
    assert f"\n{41 - looked} of its processes were not looked at\n" in ran.stdout
    assert ran.stdout.endswith(
        "sh did not end within 1 seconds. It had said nothing.\n"
    )


def test_several_processes_are_looked_at_at_a_time(tmp_path: Path) -> None:
    """Whoever waits for the report waits for all of them."""
    meets = f"""\
touch "{tmp_path}/looks.$1"
for n in $(seq 100); do
  set -- "{tmp_path}"/looks.*; [ $# -lt 3 ] || {{ echo "beside others"; exit; }}; sleep 0.1
done
echo alone"""
    ran = _looked_at(tmp_path, meets, "sleep 60 & sleep 60 & wait")
    assert ran.stdout.count("beside others\n") == 3, ran.stdout


#: What `sample` prints of one process: much, most of it which libraries are loaded.
SAMPLED = """\
echo "Call graph:"
for n in $(seq 400); do echo "    + $n of $1 start (in dyld)"; done
echo "Binary Images:"
for n in $(seq 400); do echo "    0x$n library $n"; done"""


def test_what_hangs_has_its_own_words_last_whatever_is_said_of_its_processes(
    tmp_path: Path,
) -> None:
    """The report of a task keeps the end of its log alone."""
    says = "echo begun; echo '::error::why'; printf 'a test ... '; sleep 60 & wait"
    ran = _looked_at(tmp_path, SAMPLED, says)
    # As `ci-run-task.sh` cuts it.
    tail = "\n".join(ran.stdout.splitlines()[-60:])[-4000:]
    for one in ("begun\n", "a test ... ", "sh did not end within 1 seconds"):
        assert one in tail, ran.stdout[-6000:]
    # Of a line that is a command to GitHub, it is one but the first time.
    assert ran.stdout.count("\n::error::why\n") == 1
    assert ran.stdout.count("::error::sh did not end within") == 1
    assert ran.stdout.count("Call graph:") == 2
    assert "library" not in ran.stdout
    assert len(ran.stdout.splitlines()) < 250


def test_what_hangs_has_the_last_of_many_words_last(tmp_path: Path) -> None:
    ran = _looked_at(
        tmp_path, SAMPLED, "for n in $(seq 900); do echo word $n; done; sleep 60"
    )
    tail = "\n".join(ran.stdout.splitlines()[-60:])[-4000:]
    assert "word 900\n" in f"{tail}\n"
    assert "sh did not end within 1 seconds" in tail


def test_nothing_is_said_of_a_process_that_has_gone(tmp_path: Path) -> None:
    looks = 'kill -9 "$1"; sleep 0.2; echo "cannot examine process $1" >&2; exit 1'
    ran = _looked_at(tmp_path, looks, "echo begun; sleep 60 & wait")
    assert "examine" not in ran.stdout + ran.stderr
    assert "could not be looked at" not in ran.stdout
    looks = 'echo "no right to look at $1" >&2; exit 1'
    ran = _looked_at(tmp_path, looks, "echo begun; sleep 60 & wait")
    assert ran.stdout.count("could not be looked at: no right to look at") == 2


def _runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    said = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], check=False, capture_output=True
    )
    return not said.stdout.strip().startswith(b"Z") and said.stdout.strip() != b""
