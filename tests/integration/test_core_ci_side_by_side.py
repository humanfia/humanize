"""`.github/scripts/side_by_side.py`: the test executables of a package, several at once."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

SIDE_BY_SIDE = Path(__file__).resolve().parents[2] / ".github/scripts/side_by_side.py"

#: Says what cargo says of a build, and runs the documentation tests of a package.
CARGO = """\
#!/bin/sh
case "$*" in
*--no-run*) cat "$BUILT" ;;
*--doc*) echo "documented: $*, of ${CARGO_PKG_NAME-none}" ;;
esac
"""


def _asks(
    tmp_path: Path, scripts: dict[str, str], *asked: str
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
        [sys.executable, str(SIDE_BY_SIDE), *asked, "one"],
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
    assert f"\nof one in {tmp_path / 'one'}\n" in said
    assert "documented: test --locked --doc -p one, of none\n" in said
    assert "\n4 ran in " in said


def test_one_that_fails_keeps_no_other_from_being_run(tmp_path: Path) -> None:
    scripts = {"a": "echo why; exit 101", "b": "kill -9 $$", "c": "echo fine"}
    status, said = _ran(_asks(tmp_path, scripts, "--jobs", "1", "--first", "one/b"))
    assert status == 1
    assert said.index("Ran one/b in") < said.index("Ran one/a in")
    assert "::error::one/a failed, with 101\n" in said
    assert "::error::one/b failed, with -9\n" in said
    assert "why\n" in said
    assert "fine\n" in said


def test_one_that_is_to_be_alone_is_beside_no_other(tmp_path: Path) -> None:
    others = 'touch "$T/on.$$"; sleep 0.5; rm "$T/on.$$"'
    alone = (
        'ls "$T"/on.* 2>/dev/null && exit 1; touch "$T/on.0"; sleep 0.3; rm "$T/on.0"'
    )
    scripts = {"a": alone, "b": others, "c": others, "d": alone}
    asked = ["--alone", "one/a", "--alone", "one/d"]
    status, said = _ran(_asks(tmp_path, scripts, *asked))
    assert status == 0, said


def test_one_run_elsewhere_is_not_run_and_said_to_be_missing(tmp_path: Path) -> None:
    scripts = {"a": "echo ran a", "b": "echo ran b"}
    asked = ["--first", "one/a", "--without", "one/a"]
    status, said = _ran(_asks(tmp_path, scripts, *asked))
    assert status == 0, said
    assert "ran a\n" not in said
    assert "ran b\n" in said
    assert "\n  not run here: one/a\n" in said


def test_a_name_that_is_of_none_is_said(tmp_path: Path) -> None:
    status, said = _ran(_asks(tmp_path, {"a": "echo ran"}, "--alone", "one/z"))
    assert status == 2
    assert "there is no one/z; there are doc, one/a\n" in said
    assert "ran\n" not in said


def test_ended_itself_it_ends_what_runs_and_says_what_that_was(tmp_path: Path) -> None:
    one = _asks(tmp_path, {"a": 'echo begun; echo $$ > "$T/pid"; sleep 60'})
    until = time.monotonic() + 30
    while not (tmp_path / "pid").exists() or not (tmp_path / "pid").read_text():
        assert time.monotonic() < until, "it never began"
        time.sleep(0.02)
    one.send_signal(signal.SIGTERM)
    status, said = _ran(one)
    assert status == 128 + signal.SIGTERM
    assert "::error::one/a was still running\nbegun\n" in said
