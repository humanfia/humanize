"""CI runs a topic when what its tests import changed, as `docs/maintainer/ci.md` says.

`.github/workflows/suite.yml`'s `plan` job lists, a topic at a time, the paths a change has to
touch for `hmz/tests/integration/test_<topic>_*.py` to run. Read here against what those tests
import, with `ast`: the `hmz` packages they name, the doubles beside them, and what those
doubles import in turn. A path a filter leaves out is a change that merges with the topic's
tests never run on it.

A unit package's filter is read the same way against the `conftest.py` files above it. And a
test that reads a document of `prot/` holds the code to it, so the filter of its package,
of its topic, or of the page's node tests lists that document.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

#: The tree being read: the repository `hmz/tests/` is in.
ROOT = Path(__file__).resolve().parents[3]

#: The tests of every topic, and the doubles they share.
HERE = Path(__file__).parent

#: The workflow that holds the filters, and the shards the `tests` job runs them in.
SUITE = ROOT / ".github/workflows/suite.yml"

#: The topics, as `hmz/tests/integration/test_<topic>_*.py` names them.
TOPICS = tuple(sorted({p.name.split("_")[1] for p in HERE.glob("test_*_*.py")}))

#: A `/` between two parts of a path: inside one string, or between two strings Python joins.
_JOIN = r"""(?:["']\s*/\s*["']|/)"""

#: A document of `prot/` named as a path a test opens, in a directory of it or not: the
#: parts as strings a `/` joins in Python, one string of all of them in the page's tests.
#: Prose that names a document closes no quote after it.
READ = re.compile(rf"""(?<![\w.-])prot{_JOIN}((?:[\w.-]+{_JOIN})*[\w.-]+)["']""")


def _pattern(glob: str) -> re.Pattern[str]:
    """A filter's glob as the action reads it: `*` in a segment, `**` across, `{a,b}`."""
    out = ""
    at = 0
    while at < len(glob):
        if glob.startswith("**", at):
            out += ".*"
            at += 2
            continue
        out += {"*": "[^/]*", "{": "(?:", "}": ")", ",": "|"}.get(
            glob[at], re.escape(glob[at])
        )
        at += 1
    return re.compile(out)


def _globs(listed: Any) -> list[str]:
    """A filter's globs, the lists a YAML alias nested inside it laid flat."""
    if isinstance(listed, str):
        return [listed]
    return [glob for item in cast("list[Any]", listed) for glob in _globs(item)]


@cache
def _filters() -> dict[str, list[re.Pattern[str]]]:
    """Every filter of the `changes` job, by name."""
    workflow = yaml.safe_load(SUITE.read_text())
    step = next(s for s in workflow["jobs"]["plan"]["steps"] if s.get("id") == "filter")
    filters = cast("dict[str, Any]", yaml.safe_load(step["with"]["filters"]))
    return {
        name: [_pattern(glob) for glob in _globs(listed)]
        for name, listed in filters.items()
    }


def _imported(file: Path, seen: set[Path]) -> set[str]:
    """The paths `file` runs: an `hmz` package's directory, or a file beside this one."""
    if file in seen:
        return set()
    seen.add(file)
    paths: set[str] = set()
    for node in ast.walk(ast.parse(file.read_text())):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom):
            module = ".".join(
                ["tests.integration"] * bool(node.level) + [node.module or ""]
            )
            names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        for name in names:
            parts = name.strip(".").split(".")
            if (
                parts[0] == "hmz"
                and len(parts) > 1
                and (ROOT / "hmz/src/hmz" / parts[1]).is_dir()
            ):
                paths.add(f"hmz/src/hmz/{parts[1]}/module.py")
            # A helper of the tests' own anywhere under `hmz/tests/`: a double beside this
            # file, `tests.standing`, or a unit package's double a test borrows. Not
            # `tests.homes`, the plugin every test runs under, which `shared` lists whole.
            beside = ROOT / "hmz" / Path(*parts).with_suffix(".py")
            if (
                parts[0] == "tests"
                and parts[1:] != ["homes"]
                and len(parts) > 1
                and beside.is_file()
            ):
                paths.add(beside.relative_to(ROOT).as_posix())
                paths |= _imported(beside, seen)
    return paths


def _unheld(files: set[Path], filters: list[re.Pattern[str]]) -> list[str]:
    """The documents of `prot/` that `files` read and `filters` leave out."""
    named = {
        re.sub(_JOIN, "/", name)
        for file in files
        for name in READ.findall(file.read_text())
    }
    read = {f"prot/{name}" for name in named if (ROOT / "prot" / name).is_file()}
    return sorted(path for path in read if not any(f.fullmatch(path) for f in filters))


@pytest.mark.parametrize("topic", TOPICS)
def test_a_topic_runs_when_what_its_tests_import_changed(topic: str) -> None:
    filters = _filters()[f"integration-{topic}"]
    # pytest loads the directory's conftest.py for every topic, and it copies the stand-in loops.
    runs = {
        "hmz/tests/integration/conftest.py",
        "hmz/tests/integration/flows/loop/__init__.py",
    }
    seen: set[Path] = set()
    for test in HERE.glob(f"test_{topic}_*.py"):
        runs.add(f"hmz/tests/integration/{test.name}")
        runs |= _imported(test, seen)

    skipped = sorted(
        path for path in runs if not any(f.fullmatch(path) for f in filters)
    )

    assert not skipped, f"a change to {skipped} would not run the {topic} topic"


@pytest.mark.parametrize(
    "package",
    # The directories that hold tests: a run leaves a `__pycache__` beside them.
    sorted({p.parent.name for p in (ROOT / "hmz/tests/unit").glob("*/test_*.py")}),
)
def test_a_package_runs_when_what_every_unit_test_starts_from_changed(
    package: str,
) -> None:
    filters = _filters()[f"unit-{package}"]
    # pytest loads all three for every package: their fixtures are under every unit test.
    runs = [
        "conftest.py",
        "hmz/tests/homes.py",
        "hmz/tests/unit/conftest.py",
        "hmz/tests/standing.py",
    ]

    skipped = [path for path in runs if not any(f.fullmatch(path) for f in filters)]

    assert not skipped, f"a change to {skipped} would not run hmz/tests/unit/{package}"


@pytest.mark.parametrize("topic", TOPICS)
def test_a_topic_runs_when_the_prot_its_tests_read_changed(topic: str) -> None:
    files: set[Path] = set()
    for test in HERE.glob(f"test_{topic}_*.py"):
        _imported(test, files)

    skipped = _unheld(files, _filters()[f"integration-{topic}"])

    assert not skipped, f"a change to {skipped} would not run the {topic} topic"


@pytest.mark.parametrize(
    "package",
    sorted({p.parent.name for p in (ROOT / "hmz/tests/unit").glob("*/test_*.py")}),
)
def test_a_package_runs_when_the_prot_its_tests_read_changed(package: str) -> None:
    files = set((ROOT / "hmz/tests/unit" / package).rglob("*.py"))

    skipped = _unheld(files, _filters()[f"unit-{package}"])

    assert not skipped, f"a change to {skipped} would not run hmz/tests/unit/{package}"


def test_the_page_runs_when_the_prot_its_tests_read_changed() -> None:
    files = set((ROOT / "web/tests").glob("*.mjs"))

    skipped = _unheld(files, _filters()["js"])

    assert not skipped, f"a change to {skipped} would not run the page's node tests"


def test_every_topic_has_a_filter_and_every_filter_a_topic() -> None:
    filtered = {
        name.removeprefix("integration-")
        for name in _filters()
        if name.startswith("integration-")
    }

    assert filtered == set(TOPICS)


def test_every_suite_runs_in_one_shard() -> None:
    written = re.search(
        r"""'(\[\[".*?\]\]) as \$shards""", SUITE.read_text(), re.DOTALL
    )
    assert written, "suite.yml names no shards"
    shards = cast("list[list[str]]", json.loads(written.group(1)))
    placed = [suite for shard in shards for suite in shard]

    assert sorted(placed) == sorted({"unit", *TOPICS})


def _planned(tmp_path: Path, matched: list[str]) -> dict[str, str]:
    """Run the suite's plan for a change that only the given filters matched."""
    workflow = yaml.safe_load(SUITE.read_text())
    step = next(s for s in workflow["jobs"]["plan"]["steps"] if s.get("id") == "run")
    script = cast("str", step["run"])
    output = tmp_path / "github-output"
    output.touch()
    env = {
        **os.environ,
        "BASE": "",
        "FULL": "false",
        "GH_TOKEN": "",
        "GITHUB_OUTPUT": str(output),
        "MATCHED": json.dumps(matched),
        "REPO": "",
        "RUNNER_TEMP": str(tmp_path),
        "WORKFLOW": "false",
    }
    done = subprocess.run(
        ["bash", "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return dict(line.split("=", 1) for line in output.read_text().splitlines())


def test_coganchor_changes_run_landlock(tmp_path: Path) -> None:
    jobs = json.loads(_planned(tmp_path, ["coganchor"])["jobs"])

    assert "landlock" in jobs
