#!/usr/bin/env python3
"""Runs a cargo command that checks code for a Mac on a machine that is none, and compiles no C.

    python3 for_a_mac.py cargo clippy --target aarch64-apple-darwin ...

What rustc reads is all there: every `cfg` of a Mac holds, and the bindings to its libraries are
crates. What a build script would compile beside them needs Apple's own headers, and is put into a
program only by a link, which a check has none of. So the compiler such a script finds is this file
too: it answers what it is asked and leaves an empty object for each it is to make.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

#: What a copy of this file is called as, in place of the program of that name.
PROGRAMS = ("cc", "ar", "ranlib", "xcrun")
TARGET = "aarch64_apple_darwin"


def cc(args: list[str]) -> int:
    """Stands in for Apple's clang."""
    if "-E" in args:
        # Asked which compiler it is, and what a header says: any preprocessor knows.
        takes = ("-I", "-D")
        kept = [
            one
            for n, one in enumerate(args)
            if one == "-E"
            or one.startswith(takes)
            or one.endswith((".c", ".h", ".S", ".cc"))
            or (n > 0 and args[n - 1] in takes)
        ]
        return subprocess.call(["cc", *kept])
    if "--version" in args or "-v" in args:
        sys.stdout.write("Apple clang version 16.0.0 (clang-1600.0.26.6)\n")
        sys.stdout.write("Target: arm64-apple-darwin23\n")
        return 0
    made = [args[n + 1] for n, one in enumerate(args[:-1]) if one in ("-o", "-MF")]
    if "-c" in args and "-o" not in args:
        sources = (".c", ".cc", ".S", ".s", ".m")
        made += [f"{Path(one).stem}.o" for one in args if one.endswith(sources)]
    for one in made:
        Path(one).write_bytes(b"")
    return 0


def ar(args: list[str]) -> int:
    """Makes an archive of nothing of each it is told to make."""
    for one in args:
        if one.endswith(".a"):
            Path(one).write_bytes(b"!<arch>\n")
    return 0


def main(argv: list[str]) -> int:
    """Is the program it is called as, or runs the command it is given among them."""
    match Path(argv[0]).name:
        case "cc":
            return cc(argv[1:])
        case "ar":
            return ar(argv[1:])
        case "ranlib":
            return 0
        case "xcrun":
            sys.stdout.write(f"{Path(argv[0]).resolve().parent / 'sdk'}\n")
            return 0
        case _:
            return checks(argv[1:])


def checks(command: list[str]) -> int:
    """Runs a command whose build scripts find these programs."""
    at = Path("target/for-a-mac").absolute()
    for one in ("sdk", "path"):
        (at / one).mkdir(parents=True, exist_ok=True)
    itself = f"#!{sys.executable}\n{Path(__file__).read_text(encoding='utf-8')}"
    for name in PROGRAMS:
        program = at / name
        # Not written again as it is: what is newer than what was built with it is built again.
        if not program.is_file() or program.read_text(encoding="utf-8") != itself:
            program.write_text(itself, encoding="utf-8")
            program.chmod(0o755)
    # Of them all `xcrun` is looked for on PATH, where the host's own compiler is to stay.
    if not (at / "path" / "xcrun").is_symlink():
        (at / "path" / "xcrun").symlink_to(at / "xcrun")
    env = {
        **os.environ,
        "PATH": os.pathsep.join([str(at / "path"), os.environ["PATH"]]),
        "SDKROOT": str(at / "sdk"),
        "MACOSX_DEPLOYMENT_TARGET": "11.0",
        f"CC_{TARGET}": str(at / "cc"),
        f"CXX_{TARGET}": str(at / "cc"),
        f"AR_{TARGET}": str(at / "ar"),
        f"RANLIB_{TARGET}": str(at / "ranlib"),
    }
    return subprocess.call(command, env=env)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
