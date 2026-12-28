#!/usr/bin/env python3
"""Runs the tests that a Mac alone has: `mac_tests.py [--list | --build]`.

Those are the Rust tests that a `cfg` leaves out everywhere else, and the Python tests that are
skipped everywhere else. What Linux runs too is not run here. They are found in the source, so
that a new one is run without being named anywhere. `--build` compiles the Rust ones and runs none.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]

#: What a `cfg` says that holds on a Mac alone.
_MAC = r'(?:target_os = "macos"|target_vendor = "apple")'
#: What skips a Python test but on a Mac, as `ast` writes it.
_SKIPS = "pytest.mark.skipif(sys.platform != 'darwin'"

#: The attributes of an item and what it is.
_ITEM = re.compile(
    r"(?P<told>(?:^[ \t]*(?:#\[[^\n]*\]|//[^\n]*)\n)+)"
    r"(?P<indent>[ \t]*)(?:pub(?:\([^)\n]*\))? )?(?:async )?(?P<what>fn|mod) (?P<name>\w+)"
    r"(?P<opens>[^\n]*)",
    re.MULTILINE,
)
_IS_TEST = re.compile(r"^[ \t]*#\[(?:tokio::)?test\b", re.MULTILINE)
_IGNORED = re.compile(r"^[ \t]*#\[ignore\b", re.MULTILINE)


class Test(NamedTuple):
    """A test that a Mac alone has."""

    #: The Cargo package, or `python`.
    package: str
    #: `--lib`, `--bins` or `--test=<name>` of Cargo's, or the file of a Python test.
    within: str
    name: str


def _alone(told: str) -> bool:
    """Whether these attributes leave it out, or have it ignored, but on a Mac."""
    if re.search(rf"#\[cfg_attr\(not\({_MAC}\), ignore\b", told):
        return True
    return any(
        re.fullmatch(rf"{_MAC}|all\([^()]*{_MAC}[^()]*\)", one)
        for one in re.findall(r"#!?\[cfg\((.*)\)\]", told)
    )


def _rust(file: Path, *, whole: bool = False) -> list[str]:
    """The tests in a file that a Mac alone has; `whole` where the file is a Mac's."""
    text = file.read_text(encoding="utf-8")
    whole = whole or _alone("\n".join(re.findall(r"^#!\[.*\]$", text, re.MULTILINE)))
    found: list[str] = []
    # The end of the module of a Mac's that is being read.
    until = len(text) if whole else 0
    for item in _ITEM.finditer(text):
        own = item.start() < until or _alone(item["told"])
        if item["what"] == "fn":
            if (
                own
                and _IS_TEST.search(item["told"])
                and not _IGNORED.search(item["told"])
            ):
                found.append(item["name"])
        elif own and item["opens"].startswith(";"):
            inside = (
                file.parent
                if file.stem in {"lib", "main", "mod"}
                else file.with_suffix("")
            )
            for at in (inside / f"{item['name']}.rs", inside / item["name"] / "mod.rs"):
                if at.is_file():
                    found += _rust(at, whole=True)
        elif own:
            closes = text.find(f"\n{item['indent']}}}\n", item.end())
            until = max(until, closes if closes > 0 else len(text))
    return found


def _within(package: Path, file: Path) -> str:
    """Which of a package's test executables a file is part of."""
    parts = file.relative_to(package).parts
    if parts[0] == "src":
        return "--bins" if parts[1:] == ("main.rs",) else "--lib"
    # A directory of modules belongs to the test of its name.
    return f"--test={Path(parts[1]).stem}"


def _python(file: Path) -> list[str]:
    """The tests in a file that are skipped but on a Mac."""
    return [
        one.name
        for one in ast.parse(file.read_text(encoding="utf-8")).body
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef)
        and any(ast.unparse(by).startswith(_SKIPS) for by in one.decorator_list)
    ]


def found(root: Path = ROOT) -> list[Test]:
    """Every test that a Mac alone has."""
    tests: set[Test] = set()
    members = tomllib.loads((root / "Cargo.toml").read_text())["workspace"]["members"]
    for member in members:
        package = root / member
        name = tomllib.loads((package / "Cargo.toml").read_text())["package"]["name"]
        for directory in ("src", "tests"):
            for file in (package / directory).rglob("*.rs"):
                tests.update(
                    Test(name, _within(package, file), one) for one in _rust(file)
                )
    for file in (
        *root.glob("packages/*/tests/**/test_*.py"),
        *root.glob("tests/integration/*.py"),
    ):
        at = file.relative_to(root).as_posix()
        tests.update(Test("python", at, one) for one in _python(file))
    return sorted(tests)


def commands(tests: list[Test]) -> list[tuple[list[str], set[str]]]:
    """What runs them, and the names of those that each is to run."""
    crates: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    files: dict[str, set[str]] = defaultdict(set)
    for one in tests:
        if one.package == "python":
            files[one.within].add(one.name)
        else:
            crates[one.package][one.within].add(one.name)
    runs = [
        (
            [
                "cargo",
                "test",
                "--locked",
                "--no-fail-fast",
                "-p",
                package,
                *sorted(within),
                "--",
                *sorted(set().union(*within.values())),
            ],
            set().union(*within.values()),
        )
        for package, within in crates.items()
    ]
    if files:
        named = [f"{at}::{name}" for at in sorted(files) for name in sorted(files[at])]
        pytest = [
            "uv",
            "run",
            "--frozen",
            "--all-extras",
            "pytest",
            "-v",
            "-n",
            "0",
        ]
        runs.append(([*pytest, "--color=no", *named], set().union(*files.values())))
    return runs


def passed(said: str) -> set[str]:
    """The names of the tests that Cargo or pytest says have passed."""
    cargo = re.findall(r"^test (?:\S+::)?(\w+) \.\.\. ok$", said, re.MULTILINE)
    return {*cargo, *re.findall(r"^\S+::(\w+)(?:\[.*\])? PASSED\b", said, re.MULTILINE)}


def main() -> int:
    """Runs them, and fails where one did not pass or one ran that Linux has too."""
    asked = argparse.ArgumentParser(description=__doc__)
    asked.add_argument("--list", action="store_true", help="name them and run none")
    asked.add_argument("--build", action="store_true", help="compile them and run none")
    args = asked.parse_args()
    tests = found()
    if args.list:
        print("\n".join(" ".join(one) for one in tests))
        return 0
    status = 0
    for command, names in commands(tests):
        if args.build:
            if command[0] == "cargo":
                at = command.index("--")
                subprocess.run([*command[:at], "--no-run"], cwd=ROOT, check=True)
            continue
        print("+", *command, flush=True)
        ran = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        said = ""
        for line in ran.stdout or ():
            print(line, end="", flush=True)
            said += line
        if ran.wait():
            status = 1
        for what, names_of in (
            ("did not pass", names - passed(said)),
            ("is run on Linux too", passed(said) - names),
        ):
            for name in sorted(names_of):
                print(f"::error::{name} {what}", flush=True)
                status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
