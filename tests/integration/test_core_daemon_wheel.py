"""The wheels `hmz-daemon` is installed from, one for each platform it is built for.

`packages/hmz-daemon/scripts/daemon_wheel.py` puts a built `hmz-daemon` in a wheel as a program of
the environment, beside the `python3` that has the flows and drivers it runs (REQ-DAEMON-015,
REQ-DAEMON-018), and reads off the program which platform the wheel is for. The programs here are
headers of one, but for the last test, which installs this checkout's own.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import os
import shutil
import site
import struct
import subprocess
import sys
import time
import zipfile
from email.parser import Parser
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from packaging.utils import parse_wheel_filename

from hmz.cli._internal.reach import daemon as daemon_bin
from tests.support import daemons

if TYPE_CHECKING:
    from collections.abc import Iterator

#: Found before a test's own `PATH` is set, which has none of what the suite is run with.
UV = shutil.which("uv")
pytestmark = pytest.mark.skipif(
    UV is None, reason="uv, which builds wheels, is not on PATH"
)

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "packages/hmz-daemon/scripts/daemon_wheel.py"

X86_64, AARCH64, RISCV64 = 62, 183, 243
MAC_X86_64, MAC_ARM64 = 0x01000007, 0x0100000C


def _elf(machine: int, *, interpreter: bool = False, bits: int = 64) -> bytes:
    """The header of a Linux program, and its one segment."""
    ident = b"\x7fELF" + bytes([bits // 32, 1, 1]) + bytes(9)
    head = struct.pack("<HHIQQQIHHHHHH", 3, machine, 1, 0, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    return ident + head + struct.pack("<II6Q", 3 if interpreter else 1, 4, *(0,) * 6)


def _macho(cpu: int, *, major: int = 11, minor: int = 0) -> bytes:
    """The header of a macOS program, and the command saying which macOS it needs."""
    needs = struct.pack("<6I", 0x32, 24, 1, major << 16 | minor << 8, 0, 0)
    return struct.pack("<8I", 0xFEEDFACF, cpu, 0, 2, 1, len(needs), 0, 0) + needs


def _made(program: bytes, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    assert UV is not None
    at = tmp_path / "hmz-daemon"
    at.write_bytes(program)
    return subprocess.run(
        [sys.executable, str(TOOL), "--out-dir", str(tmp_path / "dist"), str(at)],
        env={**os.environ, "PATH": f"{Path(UV).parent}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _wheel(program: bytes, tmp_path: Path) -> Path:
    made = _made(program, tmp_path)
    assert made.returncode == 0, made.stderr
    (wheel,) = (tmp_path / "dist").iterdir()
    assert made.stdout.strip() == str(wheel)
    return wheel


@pytest.mark.parametrize(
    ("program", "platforms"),
    [
        (
            _elf(X86_64),
            "manylinux_2_17_x86_64.manylinux2014_x86_64.musllinux_1_1_x86_64",
        ),
        (
            _elf(AARCH64),
            "manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64",
        ),
        (_macho(MAC_X86_64, major=10, minor=12), "macosx_10_12_x86_64"),
        (_macho(MAC_ARM64), "macosx_11_0_arm64"),
        # pip knows macOS 12 and later by their major version alone.
        (_macho(MAC_ARM64, major=12, minor=3), "macosx_13_0_arm64"),
    ],
    ids=["linux-x86_64", "linux-aarch64", "macos-x86_64", "macos-arm64", "macos-12.3"],
)
def test_a_wheel_is_for_the_platform_its_program_is_built_for(
    program: bytes, platforms: str, tmp_path: Path
) -> None:
    wheel = _wheel(program, tmp_path)
    assert wheel.name == f"hmz_daemon-0.0.0-py3-none-{platforms}.whl"
    _, _, _, tags = parse_wheel_filename(wheel.name)
    with zipfile.ZipFile(wheel) as read:
        said = Parser().parsestr(read.read("hmz_daemon-0.0.0.dist-info/WHEEL").decode())
    assert set(said.get_all("Tag") or []) == {str(tag) for tag in tags}
    assert said["Root-Is-Purelib"] == "false"


def test_a_wheel_carries_the_program_and_brings_what_it_runs(tmp_path: Path) -> None:
    program = _elf(X86_64)
    with zipfile.ZipFile(_wheel(program, tmp_path)) as read:
        held = {one.filename: one for one in read.infolist() if not one.is_dir()}
        about = "hmz_daemon-0.0.0.dist-info"
        carried = "hmz_daemon-0.0.0.data/scripts/hmz-daemon"
        # Nothing importable: a program, what the wheel says of itself, and the license.
        assert set(held) == {
            carried,
            *(f"{about}/{one}" for one in ("METADATA", "WHEEL", "RECORD")),
            f"{about}/entry_points.txt",
            f"{about}/licenses/LICENSE",
        }
        assert read.read(carried) == program
        assert held[carried].external_attr >> 16 == 0o100755
        assert read.read(f"{about}/entry_points.txt").decode().split() == [
            "[hmz.commands]",
            "ctl",
            "=",
            "hmz.cli.ctl:ctl",
        ]
        needs = Parser().parsestr(read.read(f"{about}/METADATA").decode())
        assert set(needs.get_all("Requires-Dist") or []) == {
            "hmz-flowrt",
            "hmz-coganchor",
            # What reads the times a person gives, for the daemon to ask.
            "dateparser>=1.4.3",
            *(
                f"hmz-drivers[{one}] ; extra == '{one}'"
                for one in ("dsh", "kimi", "litellm")
            ),
        }
        recorded = {
            path: (digest, size)
            for path, digest, size in csv.reader(
                read.read(f"{about}/RECORD").decode().splitlines()
            )
        }
        assert recorded.pop(f"{about}/RECORD") == ("", "")
        assert {
            path: (
                "sha256="
                + base64.urlsafe_b64encode(hashlib.sha256(read.read(path)).digest())
                .decode()
                .rstrip("="),
                str(one.file_size),
            )
            for path, one in held.items()
            if path != f"{about}/RECORD"
        } == recorded


def test_the_same_program_makes_the_same_wheel(tmp_path: Path) -> None:
    made = [tmp_path / one for one in ("one", "two")]
    for at in made:
        at.mkdir()
    one, two = (_wheel(_elf(AARCH64), at).read_bytes() for at in made)
    assert one == two


@pytest.mark.parametrize(
    ("program", "why"),
    [
        # The tags say any distribution, which one linked against a libc is not for.
        (_elf(X86_64, interpreter=True), "is not linked statically"),
        (_elf(RISCV64), "is built for no platform hmz-daemon is released on"),
        (_elf(X86_64, bits=32), "is built for no platform hmz-daemon is released on"),
        (b"#!/bin/sh\n", "is built for no platform hmz-daemon is released on"),
        (b"", "is built for no platform hmz-daemon is released on"),
    ],
    ids=["dynamic", "riscv64", "32-bit", "script", "empty"],
)
def test_a_program_that_is_not_for_a_platform_is_put_in_no_wheel(
    program: bytes, why: str, tmp_path: Path
) -> None:
    made = _made(program, tmp_path)
    assert made.returncode == 1
    assert why in made.stderr
    assert not list(tmp_path.glob("dist/*"))


def _built(program: Path, at: Path, *, ci: bool) -> None:
    """Puts a checkout's own `hmz-daemon` in a wheel under `at`, or skips where it is no release's.

    One of a developer's is linked against their libc. CI builds the one a release carries, so
    there no refusal is but a fault.
    """
    if not program.is_file():
        pytest.skip(f"{program} is not built")
    made = _made(program.read_bytes(), at)
    if not ci and "is not linked statically" in made.stderr:
        pytest.skip(f"{program} is linked against a libc, as no release's is")
    assert made.returncode == 0, made.stderr


@pytest.mark.parametrize(
    ("program", "ci", "outcome"),
    [
        (None, False, pytest.skip.Exception),
        (_elf(X86_64, interpreter=True), False, pytest.skip.Exception),
        (_elf(X86_64, interpreter=True), True, AssertionError),
        (_elf(RISCV64), False, AssertionError),
        (_elf(RISCV64), True, AssertionError),
    ],
    ids=["none", "dynamic", "dynamic in CI", "refused", "refused in CI"],
)
def test_a_program_the_tool_refuses_is_passed_over_only_where_it_is_a_developer_s(
    program: bytes | None, ci: bool, outcome: type[BaseException], tmp_path: Path
) -> None:
    at = tmp_path / "built"
    if program is not None:
        at.write_bytes(program)
    # Both are caught, as a skip that is not would skip this test too.
    with pytest.raises((pytest.skip.Exception, AssertionError)) as ended:
        _built(at, tmp_path, ci=ci)
    assert ended.type is outcome


@pytest.fixture(scope="module")
def environment(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An environment `hmz` is installed in from its wheels, offline."""
    at = tmp_path_factory.mktemp("installed")
    dist = at / "dist"
    _built(
        ROOT / "target/debug/hmz-daemon",
        at,
        ci=os.environ.get("GITHUB_ACTIONS") == "true",
    )

    def runs(*argv: str) -> None:
        assert UV is not None
        subprocess.run([UV, *argv], check=True, capture_output=True, timeout=300)

    runs(
        *("build", "--all-packages", "--wheel", "--no-sources"),
        *("--out-dir", str(dist), str(ROOT)),
    )
    # The one with no program in it, which no release has.
    (dist / "hmz_daemon-0.0.0-py3-none-any.whl").unlink()
    env = at / "env"
    runs("venv", "--python", sys.executable, str(env))
    runs(
        *("pip", "install", "--python", str(env), "--no-index"),
        *("--find-links", str(dist), "--no-deps"),
        *("hmz", "hmz-cli", "hmz-sdk", "hmz-daemon", "hmz-drivers", "hmz-flowrt"),
        "hmz-coganchor",
    )
    # What they need of others is this interpreter's: only Humanize's own is under test.
    (packages,) = env.glob("lib/python*/site-packages")
    theirs = "\n".join(site.getsitepackages())
    (packages / "theirs.pth").write_text(f"{theirs}\n")
    return env


def _ran(env: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(env / "bin/hmz"), *argv],
        # As a login shell of a uv tool has it: nothing of the environment on `PATH`.
        env={**os.environ, "PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _status(env: Path) -> dict[str, Any]:
    return json.loads(_ran(env, "ctl", "status", "--json").stdout)


@pytest.fixture
def ended(environment: Path) -> Iterator[Path]:
    """The environment, whose daemon is stopped after the test.

    A client looks for its daemon among the programs of its version and not beside its Python,
    so the one of the environment is put there (REQ-CLI-016).
    """
    program = daemons.program(os.environ["XDG_DATA_HOME"])
    program.parent.mkdir(parents=True, exist_ok=True)
    program.symlink_to(environment / "bin" / daemon_bin.BINARY)
    try:
        yield environment
    finally:
        _ran(environment, "ctl", "stop")


def test_hmz_installed_from_its_wheels_starts_its_own_daemon(ended: Path) -> None:
    # REQ-DAEMON-015, REQ-DAEMON-018
    held = json.loads(_ran(ended, "version", "--json").stdout)["packages"]
    assert {"hmz-daemon", "hmz-drivers", "hmz-flowrt", "hmz-coganchor"} <= set(held)
    assert not _status(ended)["running"]

    # A client that needs the daemon starts it, detached.
    doctor = json.loads(_ran(ended, "doctor", "--json").stdout)
    (controller,) = (one for one in doctor["checks"] if one["name"] == "controller")
    assert controller["status"] == "ok", controller
    status = _status(ended)
    assert status["running"]
    if sys.platform == "linux":
        running = Path(f"/proc/{status['pid']}/exe").resolve()
        assert running == (ended / "bin" / daemon_bin.BINARY).resolve()

    assert _ran(ended, "ctl", "stop").returncode == 0
    until = time.monotonic() + 10
    while _status(ended)["running"] and time.monotonic() < until:
        time.sleep(0.05)
    assert _ran(ended, "ctl", "status").returncode == 3
