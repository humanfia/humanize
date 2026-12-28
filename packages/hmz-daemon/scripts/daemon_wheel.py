"""Puts a built `hmz-daemon` in the wheel of the platform it is built for.

`hmz-daemon` on PyPI is one wheel for each platform, and nothing in it but the program, which an
install puts with the environment's other programs: beside the `python3` that has the flows and
the drivers it runs. What the wheel says of itself is `packages/hmz-daemon/pyproject.toml`'s, and
which platform it is for is read from the program itself, so that no wheel is for another:

    uv run python packages/hmz-daemon/scripts/daemon_wheel.py --out-dir dist PROGRAM

`PROGRAM` is a build's, `target/<target>/release/hmz-daemon`. It prints the wheel it wrote. A
program no platform of a release runs, or a Linux one that needs a libc of the machine's, is
refused.

`tests/integration/test_core_daemon_wheel.py` holds the wheels to this.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
PROGRAM = "hmz-daemon"

#: The machines a Linux program is released for, by ELF's number for each.
_LINUX = {62: "x86_64", 183: "aarch64"}
#: The machines a macOS program is released for, by Mach-O's number for each.
_MACOS = {0x01000007: "x86_64", 0x0100000C: "arm64"}

#: From this macOS on, a tag names one by its major version alone, whatever its minor is.
_BY_MAJOR = 11

_PT_INTERP = 3
_LC_VERSION_MIN_MACOSX = 0x24
_LC_BUILD_VERSION = 0x32


class RefusedError(Exception):
    """The program goes in no wheel, and why."""


def _linux(program: bytes) -> list[str]:
    """The platforms of a static Linux program: every distribution, whichever its libc."""
    (kind,) = struct.unpack_from("<H", program, 18)
    machine = _LINUX.get(kind)
    # 64-bit and little-endian, as both machines are.
    if machine is None or program[4:6] != b"\x02\x01":
        return []
    (table,) = struct.unpack_from("<Q", program, 32)
    size, many = struct.unpack_from("<HH", program, 54)
    segments = (
        struct.unpack_from("<I", program, table + size * n)[0] for n in range(many)
    )
    if _PT_INTERP in segments:
        raise RefusedError("is not linked statically")
    return [
        f"manylinux_2_17_{machine}",
        f"manylinux2014_{machine}",
        f"musllinux_1_1_{machine}",
    ]


def _macos(program: bytes) -> list[str]:
    """The platform of a macOS program: its machine, from the macOS it was built to need."""
    kind, _, _, many = struct.unpack_from("<4I", program, 4)
    machine = _MACOS.get(kind)
    if machine is None:
        return []
    at = 32
    for _ in range(many):
        command, size = struct.unpack_from("<2I", program, at)
        if command in (_LC_VERSION_MIN_MACOSX, _LC_BUILD_VERSION):
            # A build version says which of Apple's systems before it says the version of it.
            of = at + (12 if command == _LC_BUILD_VERSION else 8)
            (needs,) = struct.unpack_from("<I", program, of)
            major, minor, patch = needs >> 16, needs >> 8 & 0xFF, needs & 0xFF
            # What a tag leaves out rounds up: it is never for a macOS older than is needed.
            if major >= _BY_MAJOR:
                major, minor = major + bool(minor or patch), 0
            else:
                minor += bool(patch)
            return [f"macosx_{major}_{minor}_{machine}"]
        at += size
    return []


def platforms(program: bytes) -> list[str]:
    """The platform tags of the wheel a program goes in.

    Raises:
      RefusedError: No release has a wheel for it.
    """
    tags: list[str] = []
    try:
        if program.startswith(b"\x7fELF"):
            tags = _linux(program)
        elif program.startswith(b"\xcf\xfa\xed\xfe"):
            tags = _macos(program)
    except struct.error:
        # Cut short: a program of no platform, whichever it began as.
        pass
    if not tags:
        raise RefusedError(f"is built for no platform {PROGRAM} is released on")
    return tags


def _built(program: bytes, at: Path) -> Path:
    """The wheel `uv` builds of the package with the program in it, for any platform."""
    package = at / "package"
    scripts = package / "scripts"
    scripts.mkdir(parents=True)
    (scripts / PROGRAM).write_bytes(program)
    (scripts / PROGRAM).chmod(0o755)
    shutil.copy(PACKAGE / "LICENSE", package)
    about = (PACKAGE / "pyproject.toml").read_text(encoding="utf-8")
    # Not in the file itself, where a checkout has no program to name.
    backend = "[tool.uv.build-backend]\n"
    if about.count(backend) != 1:
        raise SystemExit(f"{PACKAGE / 'pyproject.toml'}: no one {backend.strip()}")
    (package / "pyproject.toml").write_text(
        about.replace(backend, f'{backend}data = {{ scripts = "scripts" }}\n'),
        encoding="utf-8",
    )
    subprocess.run(
        ["uv", "build", "--quiet", "--wheel", "--no-sources", "--out-dir", at, package],
        check=True,
    )
    (wheel,) = at.glob("*.whl")
    return wheel


def _tagged(built: Path, tags: list[str], out: Path) -> Path:
    """The wheel again, for these platforms alone: in its name, and in what it says and lists."""
    any_platform = "py3-none-any"
    name = built.name.replace(any_platform, f"py3-none-{'.'.join(tags)}")
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(built) as read, zipfile.ZipFile(out / name, "w") as write:
        entries = {one.filename: read.read(one) for one in read.infolist()}
        (said,) = (one for one in entries if one.endswith(".dist-info/WHEEL"))
        entries[said] = (
            b"".join(
                line
                for line in entries[said].splitlines(keepends=True)
                if not line.startswith((b"Root-Is-Purelib:", b"Tag:"))
            )
            + "".join(
                [
                    "Root-Is-Purelib: false\n",
                    *(f"Tag: py3-none-{tag}\n" for tag in tags),
                ]
            ).encode()
        )
        (listed,) = (one for one in entries if one.endswith(".dist-info/RECORD"))
        digest = base64.urlsafe_b64encode(hashlib.sha256(entries[said]).digest())
        entries[listed] = "".join(
            f"{said},sha256={digest.decode().rstrip('=')},{len(entries[said])}\n"
            if line.startswith(f"{said},")
            else line
            for line in entries[listed].decode().splitlines(keepends=True)
        ).encode()
        for one in read.infolist():
            write.writestr(one, entries[one.filename])
    return out / name


def main() -> None:
    """Writes the wheel of the program asked for."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("program", type=Path, help="a built hmz-daemon")
    parser.add_argument(
        "--out-dir", type=Path, required=True, help="where the wheel goes"
    )
    asked = parser.parse_args()
    program = asked.program.read_bytes()
    try:
        tags = platforms(program)
    except RefusedError as why:
        sys.exit(f"{asked.program}: {why}")
    with tempfile.TemporaryDirectory(prefix="hmz-daemon-wheel-") as at:
        print(_tagged(_built(program, Path(at)), tags, asked.out_dir))


if __name__ == "__main__":
    main()
