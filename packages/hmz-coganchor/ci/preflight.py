"""Fails unless this machine has all that coganchor's tests would skip for.

`preflight.py [--unfenced]`.

Many of them pass, or are skipped, where a program or a feature of the kernel is missing, and a
Rust test says so to nobody. In a container one flag or package less would leave them all green and
the fences untried. With `--unfenced` nothing is asked of `coganchor`, which is not built then.

Run by the Python of the machine itself, in every container (`clean-machine.sh`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COGANCHOR = ROOT / "target/debug/coganchor"

#: Two filesystems: a file that is moved from one to the other is copied.
TEMPORARY, SHARED = Path("/tmp"), Path("/dev/shm")  # noqa: S108

#: What the tests look for on `PATH`, or by its whole path.
PROGRAMS = ("bwrap", "node", "sqlite3", "ssh", "tcsh", "unshare", "uv")

#: What the tests ask `uv` for, as they do: they are skipped where it is not to be had.
IMPORTS = "import hmz.coganchor._lending, hmz.sdk._internal.trust.psk"


def fails(*command: str | Path) -> str:
    """What a command says as it fails, or nothing where it does not."""
    try:
        ran = subprocess.run(
            command, cwd=ROOT, check=False, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as why:
        return str(why)
    if ran.returncode == 0:
        return ""
    return ran.stderr.strip() or f"status {ran.returncode}"


def unable(sandbox: str) -> str:
    """What `coganchor` cannot hold here with a sandbox, or nothing."""
    try:
        ran = subprocess.run(
            [COGANCHOR, "internal", "able", f"--sandbox={sandbox}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        able = json.loads(ran.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as why:
        return str(why)
    return "" if able.get("fs") is True and able.get("net") is True else ran.stdout


def missing(*, fenced: bool) -> list[str]:
    """What is not here, each with why."""
    found = [f"no {one} on PATH" for one in PROGRAMS if shutil.which(one) is None]
    if why := fails("node", "--version"):
        found.append(f"node does not run: {why}")
    if why := fails("uv", "run", "--quiet", "python", "-c", IMPORTS):
        found.append(f"uv cannot import hmz: {why}")
    if not Path("/etc/localtime").is_symlink():
        found.append("/etc/localtime is no link")
    if not (
        os.access(SHARED, os.W_OK) and SHARED.stat().st_dev != TEMPORARY.stat().st_dev
    ):
        found.append(f"{SHARED} is no filesystem of its own to write to")
    if fenced:
        found += [
            f"{sandbox} cannot hold paths and the network: {why}"
            for sandbox in ("landlock", "bwrap")
            if (why := unable(sandbox))
        ]
        traced = ("cog", "--plain", "--map=/nonexistent=/nonexistent", "--", "true")
        if why := fails(COGANCHOR, *traced):
            found.append(f"coganchor cannot trace: {why}")
    return found


def main() -> int:
    """Says what is missing, if anything is."""
    found = missing(fenced="--unfenced" not in sys.argv[1:])
    for one in found:
        print(f"::error::this machine is not one to test coganchor on: {one}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
