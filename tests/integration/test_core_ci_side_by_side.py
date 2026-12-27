"""`.github/scripts/side_by_side.py`: the test executables of a package, several at once."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from shutil import which

import pytest

SIDE_BY_SIDE = Path(__file__).resolve().parents[2] / ".github/scripts/side_by_side.py"

#: Says what cargo says of a build, and runs the documentation tests of a package.
CARGO = """\
#!/bin/sh
case "$*" in
*--no-run*) cat "$BUILT" ;;
*--doc*) echo "documented: $*, of ${CARGO_PKG_NAME-none}" ;;
esac
"""


#: How GitHub runs a step: this shell alone is told of it when the job's time is over.
STEP = ("bash", "-e", "-o", "pipefail", "-c", '"$@"; exit', "step")


def _asks(
    tmp_path: Path, scripts: dict[str, str], *asked: str, by: tuple[str, ...] = ()
) -> subprocess.Popen[str]:
    """Starts it over the executables of a package `one`, each a script."""
    at = tmp_path / "one"
    at.mkdir()
    said: list[dict[str, object]] = []
    for name, script in scripts.items():
        made = tmp_path / f"{name}-0123456789abcdef"
        made.write_text(f"#!/bin/sh\n{script}\n")
        made.chmod(0o755)
        kind = {"lib": "lib", "one": "bin"}.get(name, "test")
        target: dict[str, object] = {"kind": [kind], "name": name}
        said.append(_artifact(at, target, test=True, executable=str(made)))
    library: dict[str, object] = {"kind": ["lib"], "name": "one"}
    said.append(_artifact(at, library, test=False, executable=None))
    built = tmp_path / "built"
    built.write_text("".join(f"{json.dumps(one)}\n" for one in said))
    cargo = tmp_path / "bin/cargo"
    cargo.parent.mkdir()
    cargo.write_text(CARGO)
    cargo.chmod(0o755)
    path = f"{cargo.parent}:{os.environ['PATH']}"
    return subprocess.Popen(
        [*by, sys.executable, str(SIDE_BY_SIDE), *asked, "one"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=os.environ | {"PATH": path, "BUILT": str(built), "T": str(tmp_path)},
    )


def _artifact(
    at: Path, target: dict[str, object], *, test: bool, executable: str | None
) -> dict[str, object]:
    return {
        "reason": "compiler-artifact",
        # As of a package whose directory has another name.
        "package_id": f"path+file://{at}#named@0.1.0",
        "manifest_path": str(at / "Cargo.toml"),
        "target": target,
        "profile": {"test": test},
        "executable": executable,
    }


def _ran(one: subprocess.Popen[str]) -> tuple[int, str]:
    said, _ = one.communicate(timeout=60)
    return one.returncode, said


def test_each_is_run_where_cargo_runs_it_and_said_whole(tmp_path: Path) -> None:
    speaks = 'for n in 1 2 3; do echo "$0" | sed "s/.*\\///;s/-.*//;s/$/ $n/"; sleep 0.1; done'
    told = 'echo "of $CARGO_PKG_NAME in $CARGO_MANIFEST_DIR"'
    status, said = _ran(
        _asks(tmp_path, {"lib": speaks, "a": speaks, "b": f"{speaks}; pwd; {told}"})
    )
    assert status == 0, said
    for name in ("lib", "a", "b"):
        assert f"{name} 1\n{name} 2\n{name} 3\n" in said
    assert f"\n{tmp_path / 'one'}\n" in said
    assert f"\nof named in {tmp_path / 'one'}\n" in said
    assert "documented: test --locked --doc -p one, of none\n" in said
    assert "\n4 ran in " in said


def test_each_has_directories_of_its_own_where_that_is_asked(tmp_path: Path) -> None:
    """What one keeps for the machine, a controller or a socket, is not what another finds."""
    says = 'for at in "$HOME" "$XDG_RUNTIME_DIR" "$TMPDIR"; do echo "at $at"; echo > "$at/x"; done'
    scripts: dict[str, str] = dict.fromkeys(("a", "b", "c"), says)
    apart = tmp_path / "apart"
    apart.mkdir()
    status, said = _ran(_asks(tmp_path, scripts, "--apart", str(apart)))
    assert status == 0, said
    given = [
        Path(line.removeprefix("at "))
        for line in said.splitlines()
        if line.startswith("at ")
    ]
    assert len(set(given)) == 9
    assert {at.parent for at in given} == {apart}
    assert {at.stat().st_mode & 0o777 for at in given} == {0o700}


def test_one_that_fails_keeps_no_other_from_being_run(tmp_path: Path) -> None:
    scripts = {"a": "echo why; exit 101", "b": "kill -9 $$", "c": "echo fine"}
    status, said = _ran(_asks(tmp_path, scripts, "--jobs", "1", "--first", "one/b"))
    assert status == 1, said
    assert said.index("Ran one/b in") < said.index("Ran one/a in")
    assert "::error::one/a failed, with 101\n" in said
    assert "::error::one/b failed, with -9\n" in said
    assert "why\n" in said
    assert "fine\n" in said


def test_one_run_elsewhere_is_not_run_and_said_to_be_missing(tmp_path: Path) -> None:
    scripts = {"a": "echo ran a", "b": "echo ran b"}
    asked = ["--first", "one/a", "--without", "one/a"]
    status, said = _ran(_asks(tmp_path, scripts, *asked))
    assert status == 0, said
    assert "ran a\n" not in said
    assert "ran b\n" in said
    assert "\n  not run here: one/a\n" in said


def test_a_name_that_is_of_none_is_said(tmp_path: Path) -> None:
    status, said = _ran(_asks(tmp_path, {"a": "echo ran"}, "--without", "one/z"))
    assert status == 2, said
    assert "there is no one/z; there are doc, one/a\n" in said
    assert "ran\n" not in said


def _until_there(file: Path) -> str:
    until = time.monotonic() + 30
    while not file.exists() or not file.read_text().endswith("\n"):
        assert time.monotonic() < until, f"{file} was never written"
        time.sleep(0.02)
    return file.read_text().strip()


def _is_ended(pid: str) -> bool:
    """Whether a process ends in time: one nobody has taken note of yet has ended too."""
    until = time.monotonic() + 10
    while time.monotonic() < until:
        said = subprocess.run(
            ["ps", "-o", "stat=", "-p", pid],
            check=False,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if not said or said.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


def test_one_that_hangs_in_a_step_is_named_with_what_it_said(tmp_path: Path) -> None:
    # In a group of its own, as a daemon is that a test starts.
    apart = "import os, time; os.setpgid(0, 0); print(os.getpid(), flush=True); time.sleep(600)"
    hangs = f"echo begun; '{sys.executable}' -c '{apart}' > \"$T/pid\" & wait"
    scripts = {"a": hangs, "b": "echo fine", "c": "echo last"}
    asked = ["--limit", "3", "--jobs", "1", "--first", "one/a"]
    status, said = _ran(_asks(tmp_path, scripts, *asked, by=STEP))
    assert status == 1, said
    assert "::error::one/a did not end within 3 seconds\nbegun\n" in said
    assert "::error::one/a failed, with 124\n" in said
    assert "fine\n" in said
    assert "last\n" in said
    assert _is_ended(_until_there(tmp_path / "pid"))


def test_out_of_time_for_all_it_names_what_hangs_and_what_never_ran(
    tmp_path: Path,
) -> None:
    """One that begins late has less than its own limit, and whoever runs this has none for it."""
    scripts = {
        "a": "sleep 1; echo fine",
        "b": 'echo begun; echo $$ > "$T/pid"; sleep 600',
        "c": "echo last",
    }
    asked = ["--limit", "60", "--within", "4", "--jobs", "1", "--first", "one/a"]
    began = time.monotonic()
    status, said = _ran(_asks(tmp_path, scripts, *asked, by=STEP))
    assert time.monotonic() - began < 30
    assert status == 1, said
    assert "fine\n" in said
    assert (
        "::error::one/b was still running when the 4 seconds for all were over\nbegun\n"
        in said
    )
    assert "::error::one/b failed, with 124\n" in said
    assert "last\n" not in said
    for one in ("one/c", "doc"):
        assert f"::error::{one} never ran: there was no time left\n" in said
    assert "\n2 ran in " in said
    assert _is_ended(_until_there(tmp_path / "pid"))


def test_each_is_said_as_it_begins(tmp_path: Path) -> None:
    one = _asks(tmp_path, {"a": 'until [ -e "$T/go" ]; do sleep 0.05; done'}, by=STEP)
    assert one.stdout is not None
    try:
        lines = iter(one.stdout.readline, "")
        assert any(line == "Running one/a\n" for line in lines)
    finally:
        (tmp_path / "go").touch()
        status, said = _ran(one)
    assert status == 0, said


def test_interrupted_it_ends_what_runs_and_says_what_that_was(tmp_path: Path) -> None:
    """As by Ctrl-C, which the executables are not told of: each is in a group of its own."""
    one = _asks(tmp_path, {"a": 'echo begun; echo $$ > "$T/pid"; sleep 60'})
    pid = _until_there(tmp_path / "pid")
    one.send_signal(signal.SIGINT)
    status, said = _ran(one)
    assert status == 128 + signal.SIGINT, said
    assert "::error::one/a was still running\nbegun\n" in said
    assert _is_ended(pid)


def test_interrupted_as_one_ends_it_says_what_that_had_said(tmp_path: Path) -> None:
    scripts = {"a": 'echo begun; echo $$ > "$T/pid"; sleep 60', "b": "echo late"}
    one = _asks(tmp_path, scripts, "--jobs", "1", "--first", "one/a")
    pid = _until_there(tmp_path / "pid")
    # It ends between being looked for and being told of, with time for its end to be noticed.
    looks = tmp_path / "bin/ps"
    looks.write_text(f'#!/bin/sh\nkill -9 {pid}; sleep 1; exec {which("ps")} "$@"\n')
    looks.chmod(0o755)
    one.send_signal(signal.SIGINT)
    status, said = _ran(one)
    assert status == 128 + signal.SIGINT, said
    assert "::error::one/a was still running\nbegun\n" in said
    assert "Running one/b" not in said


@pytest.mark.skipif(sys.platform != "linux", reason="a thread is told of by its number")
def test_interrupted_as_nobody_hears_it_ends_all_the_same(tmp_path: Path) -> None:
    """The thread that acts on a signal may be about to wait as it comes, and is not woken then.

    Nor is it where another thread is handed the signal, which is how that is brought about here.
    """
    one = _asks(tmp_path, {"a": 'echo begun; echo $$ > "$T/pid"; sleep 60'})
    pid = _until_there(tmp_path / "pid")
    # What acts on it has nothing left but to wait for this one to end.
    assert one.stdout is not None
    assert any(
        line.startswith("     Ran doc") for line in iter(one.stdout.readline, "")
    )
    time.sleep(0.5)
    others = {int(at.name) for at in Path(f"/proc/{one.pid}/task").iterdir()}
    os.kill(max(others - {one.pid}), signal.SIGINT)
    status, said = _ran(one)
    assert status == 128 + signal.SIGINT, said
    assert "::error::one/a was still running\nbegun\n" in said
    assert _is_ended(pid)
