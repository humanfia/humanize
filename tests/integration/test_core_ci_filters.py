"""CI runs a suite when what its tests import changed, as `docs/maintainer/ci.md` says.

`.github/workflows/pr-check.yml`'s `dispatch` job lists, a suite at a time, the paths a change has
to touch for:
- `packages/<pkg>/tests/unit/` (`unit-<pkg>`)
- `packages/<pkg>/tests/integration/` (`pkg-<pkg>`)
- `tests/integration/test_<topic>_*.py` (`integration-<topic>`)

Read here against what those tests import, with `ast`: the `hmz` packages they name, the
doubles and support modules under `tests/` or beside them in the package, and what those
helpers import in turn. A path a filter leaves out is a change that merges with the suite's
tests never run on it.

Every package-local test under `packages/<pkg>/tests/{unit,integration,support}/` is also
held to that package's declared dependency boundary in `packages/<pkg>/pyproject.toml`: it may
import only `hmz.*` modules owned by `<pkg>` or its transitive declared dependencies.

`.github/workflows/full-check.yml`'s `dispatch` job is likewise checked so every package, topic,
and platform check is assigned across its Ubuntu, macOS, and Windows runtimes.
"""

from __future__ import annotations

import ast
import fnmatch
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

#: The tree being read: the repository `tests/` is in.
ROOT = Path(__file__).resolve().parents[2]

#: The cross-package integration tests.
HERE = Path(__file__).parent

#: Every workflow, each a file.
WORKFLOWS = ROOT / ".github/workflows"

#: The standalone PR check workflow holding path filters and 1-to-1 PR inventory.
PR_CHECK = ROOT / ".github/workflows/pr-check.yml"

#: What plans it, by the filters that match.
PR_CHECK_PLAN = ROOT / ".github/scripts/pr-check-plan.sh"

#: The full cross-platform verification workflow holding the configurable runtime map.
FULL_CHECK = ROOT / ".github/workflows/full-check.yml"

#: Where Humanize's own drivers are, and beside them what they share.
DRIVERS = ROOT / "packages/hmz-drivers"

#: What the plan of a full check reads its runtimes with.
YQ, JQ = shutil.which("yq"), shutil.which("jq")

#: What runs one check, here as on a runner.
CI_RUN_TASK = ROOT / ".github/scripts/ci-run-task.sh"

#: What says by which key the Landlock kernels a run has are kept.
KERNELS_KEY = ROOT / ".github/scripts/landlock-kernels-key.sh"

#: What pnpm installs packages for, each from the lock beside it.
INSTALLED = (
    ROOT / "docs/package.json",
    ROOT / "packages/hmz-desktop/package.json",
    ROOT / "packages/hmz-web/package.json",
)

#: A file of pnpm's, or a glob of them, as a workflow names it from the root.
PNPM_FILE = re.compile(r"[\w./*-]*(?:package\.json|pnpm-[\w*-]+\.yaml)")

#: What a package needs of others, as its `package.json` and an importer of a lock both say.
NEEDS = ("dependencies", "devDependencies", "optionalDependencies")

#: Cross-package integration topics, as `tests/integration/test_<topic>_*.py` names them.
TOPICS = tuple(sorted({p.name.split("_")[1] for p in HERE.glob("test_*_*.py")}))

#: Python packages with unit tests under `packages/<pkg>/tests/unit/`.
UNIT_PACKAGES = tuple(
    sorted(
        {
            p.relative_to(ROOT / "packages").parts[0]
            for p in (ROOT / "packages").glob("hmz*/tests/unit/**/test_*.py")
        }
    )
)

#: Python packages with single-package integration tests under `packages/<pkg>/tests/integration/`.
PKG_INTEGRATION = tuple(
    sorted(
        {
            p.relative_to(ROOT / "packages").parts[0]
            for p in (ROOT / "packages").glob("hmz*/tests/integration/**/test_*.py")
        }
    )
)

#: A `/` between two parts of a path: inside one string, or between two strings Python joins.
_JOIN = r"""(?:["']\s*/\s*["']|/)"""

#: A document of `protocol/` named as a path a test opens, in a directory of it or not: the
#: parts as strings a `/` joins in Python, one string of all of them in the page's tests.
#: Prose that names a document closes no quote after it.
READ = re.compile(rf"""(?<![\w.-])protocol{_JOIN}((?:[\w.-]+{_JOIN})*[\w.-]+)["']""")


def _pattern(glob: str) -> re.Pattern[str]:
    """A filter's glob as the action reads it: `*` in a segment, `**` across, `{a,b}`."""
    out = ""
    at = 0
    while at < len(glob):
        if glob.startswith("**/", at):
            # No directory between is one of the ways: `docs/**/*.md` takes `docs/index.md`.
            out += "(?:.*/)?"
            at += 3
            continue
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
    """Every filter of `pr-check.yml`'s `dispatch` job, by name."""
    workflow = yaml.safe_load(PR_CHECK.read_text())
    step = next(
        s for s in workflow["jobs"]["dispatch"]["steps"] if s.get("id") == "filter"
    )
    filters = cast("dict[str, Any]", yaml.safe_load(step["with"]["filters"]))
    return {
        name: [_pattern(glob) for glob in _globs(listed)]
        for name, listed in filters.items()
    }


@cache
def _module_owners() -> dict[str, str]:
    """Maps `hmz.<top>` to the package directory under `packages/` that ships it."""
    owners: dict[str, str] = {}
    for pyproj in sorted((ROOT / "packages").glob("hmz*/pyproject.toml")):
        pkg = pyproj.parent.name
        hmz_dir = pyproj.parent / ("_kit" if pkg == "hmz-drivers" else "src") / "hmz"
        if not hmz_dir.is_dir():
            continue
        for entry in hmz_dir.iterdir():
            name = entry.stem if entry.suffix == ".py" else entry.name
            if name not in ("py.typed", "__main__", "__pycache__"):
                owners[f"hmz.{name}"] = pkg
    return owners


@cache
def _package_closure() -> dict[str, set[str]]:
    """Maps each package directory to itself plus its transitive declared `hmz*` dependencies."""
    direct: dict[str, set[str]] = {}
    for pyproj in sorted((ROOT / "packages").glob("hmz*/pyproject.toml")):
        pkg = pyproj.parent.name
        data = tomllib.loads(pyproj.read_text())
        deps: set[str] = set()
        for raw in data.get("project", {}).get("dependencies", []):
            name = re.split(r"[<>=!~;\s\[]", raw, maxsplit=1)[0]
            if name == "hmz-sdk":
                name = "hmz-sdk-python"
            if name.startswith("hmz") and name != pkg:
                deps.add(name)
        direct[pkg] = deps

    closures: dict[str, set[str]] = {}
    for pkg in direct:
        seen = {pkg}
        stack = [pkg]
        while stack:
            cur = stack.pop()
            for dep in direct.get(cur, ()):
                if dep not in seen:
                    seen.add(dep)
                    stack.append(dep)
        closures[pkg] = seen
    return closures


def _imported(file: Path, seen: set[Path]) -> set[str]:
    """The paths `file` runs: an `hmz` package's directory, or a helper of the tests' own."""
    if file in seen:
        return set()
    seen.add(file)
    paths: set[str] = set()
    for node in ast.walk(ast.parse(file.read_text())):
        names: list[str] = []
        if isinstance(node, ast.ImportFrom):
            if node.level:
                rel = file.relative_to(ROOT).parent.parts
                base = ".".join(rel[: len(rel) - node.level + 1])
                module = f"{base}.{node.module}" if node.module else base
            else:
                module = node.module or ""
            names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        for name in names:
            parts = [p for p in name.strip(".").split(".") if p]
            if not parts:
                continue
            if parts[0] == "hmz" and len(parts) > 1:
                for pkg_dir in (
                    *(ROOT / "packages").glob(f"hmz*/src/hmz/{parts[1]}"),
                    DRIVERS / "_kit" / "hmz" / parts[1],
                ):
                    if pkg_dir.is_dir():
                        paths.add(f"{pkg_dir.relative_to(ROOT).as_posix()}/module.py")
            # One of Humanize's own drivers, whose package is in a directory of its own.
            own = DRIVERS / parts[0].removesuffix("_driver") / parts[0]
            if parts[0].endswith("_driver") and own.is_dir():
                paths.add(f"{own.relative_to(ROOT).as_posix()}/module.py")
            # Any helper of the tests' own, under `tests/` or a package's (except
            # `tests.support.homes`, `tests.support.unit`, and `tests.support.integration`,
            # which are checked directly as shared fixtures).
            beside = ROOT / Path(*parts).with_suffix(".py")
            if (
                (
                    parts[0] == "tests"
                    or (parts[0], *parts[2:3]) == ("packages", "tests")
                )
                and parts[:3]
                not in (
                    ["tests", "support", "homes"],
                    ["tests", "support", "unit"],
                    ["tests", "support", "integration"],
                )
                and len(parts) > 1
                and beside.is_file()
            ):
                paths.add(beside.relative_to(ROOT).as_posix())
                paths |= _imported(beside, seen)
    return paths


def _unheld(files: set[Path], filters: list[re.Pattern[str]]) -> list[str]:
    """The documents of `protocol/` that `files` read and `filters` leave out."""
    named = {
        re.sub(_JOIN, "/", name)
        for file in files
        for name in READ.findall(file.read_text())
    }
    read = {
        f"protocol/{name}" for name in named if (ROOT / "protocol" / name).is_file()
    }
    return sorted(path for path in read if not any(f.fullmatch(path) for f in filters))


def test_every_filter_names_what_is_there() -> None:
    """One of a file that is gone holds nothing to a change of it, and says that it does.

    But one that begins with `**/` waits for a file that may be put anywhere.
    """
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    there = "\n".join(one for one in listed if (ROOT / one).exists())
    gone = {
        (name, one.pattern)
        for name, filters in _filters().items()
        for one in filters
        if not one.pattern.startswith("(?:.*/)?")
        and not re.search(f"^(?:{one.pattern})$", there, re.MULTILINE)
    }
    assert not gone


def test_the_core_topic_runs_when_a_page_changed() -> None:
    """`test_core_cli_reference.py` reads every page, and the README."""
    filters = _filters()["integration-core"]
    pages = [*(ROOT / "docs").rglob("*.md"), ROOT / "README.md"]
    read = [
        page.relative_to(ROOT).as_posix()
        for page in pages
        if "node_modules" not in page.parts
    ]

    assert [path for path in read if not any(f.fullmatch(path) for f in filters)] == []


def test_the_core_topic_runs_when_a_file_its_tests_name_changed() -> None:
    """Those named by their whole path: `ROOT / "packages/…/tauri.conf.json"`."""
    filters = _filters()["integration-core"]
    # Not what is built, as `target/debug/hmz-daemon` is.
    kept = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    named = {
        name
        for test in HERE.glob("test_core_*.py")
        for name in re.findall(r'ROOT\s*/\s*"([^"]+/[^"]+)"', test.read_text())
    } & {*kept}

    assert "packages/hmz-desktop/src-tauri/tauri.conf.json" in named
    assert sorted(n for n in named if not any(f.fullmatch(n) for f in filters)) == []


def test_the_core_topic_runs_when_pytest_is_configured_anywhere() -> None:
    """`test_core_suite.py` finds a second configuration, which would leave its guard out."""
    filters = _filters()["integration-core"]
    names = (
        *("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini"),
        *("pyproject.toml", "tox.ini", "setup.cfg"),
    )
    places = ("", "packages/", "packages/hmz/", "docs/deeper/")
    added = [f"{place}{name}" for place in places for name in names]

    assert [one for one in added if not any(f.fullmatch(one) for f in filters)] == []


def test_a_helper_kept_beside_a_package_s_tests_is_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A package's name is no word of Python, so its tests name their helpers relatively."""
    tests = tmp_path / "packages/hmz-one/tests"
    for at, source in {
        tests / "unit/deep/test_it.py": "from . import beside",
        tests / "unit/deep/beside.py": "from ...support.kept import x",
        tests / "support/kept.py": "import hmz.two\nfrom tests.support.shared import y",
        tmp_path / "tests/support/shared.py": "",
        tmp_path / "packages/hmz-two/src/hmz/two/__init__.py": "",
    }.items():
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(source)
    monkeypatch.setitem(globals(), "ROOT", tmp_path)

    assert _imported(tests / "unit/deep/test_it.py", set()) == {
        "packages/hmz-one/tests/unit/deep/beside.py",
        "packages/hmz-one/tests/support/kept.py",
        "packages/hmz-two/src/hmz/two/module.py",
        "tests/support/shared.py",
    }


def test_the_daemon_runs_when_a_double_its_differential_reads_changed() -> None:
    """Its scripts read the stand-ins as files, each named by its whole path, and import none."""
    filters = _filters()["rust-hmz-daemon"]
    named = {
        name
        for script in (ROOT / "packages/hmz-daemon/tests").rglob("*.py")
        for name in re.findall(r'"(tests/support/[^"]*)"', script.read_text())
    }
    assert "tests/support/doubles_core.py" in named
    assert [name for name in sorted(named) if not (ROOT / name).exists()] == []

    # A directory is read whole, so what is in it counts and not its own name.
    read = {
        file.relative_to(ROOT).as_posix()
        for at in (ROOT / name for name in named)
        for file in (at.rglob("*") if at.is_dir() else (at,))
        if file.is_file() and "__pycache__" not in file.parts
    }
    assert sorted(n for n in read if not any(f.fullmatch(n) for f in filters)) == []


@pytest.mark.parametrize("topic", TOPICS)
def test_a_topic_runs_when_what_its_tests_import_changed(topic: str) -> None:
    filters = _filters()[f"integration-{topic}"]
    runs = {
        "tests/support/suite.py",
        "tests/support/homes.py",
        "tests/support/integration.py",
        "tests/support/flows/loop/__init__.py",
    }
    seen: set[Path] = set()
    for test in HERE.glob(f"test_{topic}_*.py"):
        runs.add(f"tests/integration/{test.name}")
        runs |= _imported(test, seen)

    skipped = sorted(
        path for path in runs if not any(f.fullmatch(path) for f in filters)
    )

    assert not skipped, f"a change to {skipped} would not run the {topic} topic"


@pytest.mark.parametrize("package", PKG_INTEGRATION)
def test_a_package_integration_suite_runs_when_what_it_imports_changed(
    package: str,
) -> None:
    filters = _filters()[f"pkg-{package}"]
    runs = {
        "tests/support/suite.py",
        "tests/support/homes.py",
        "tests/support/integration.py",
        "tests/support/flows/loop/__init__.py",
    }
    seen: set[Path] = set()
    for test in (ROOT / "packages" / package / "tests" / "integration").rglob(
        "test_*.py"
    ):
        runs.add(test.relative_to(ROOT).as_posix())
        runs |= _imported(test, seen)

    skipped = sorted(
        path for path in runs if not any(f.fullmatch(path) for f in filters)
    )

    assert not skipped, f"a change to {skipped} would not run pkg-{package}"


@pytest.mark.parametrize("package", UNIT_PACKAGES)
def test_a_package_runs_when_what_every_unit_test_starts_from_changed(
    package: str,
) -> None:
    filters = _filters()[f"unit-{package}"]
    runs = {
        "tests/support/suite.py",
        "tests/support/homes.py",
        "tests/support/unit.py",
        "tests/support/standing.py",
    }
    seen: set[Path] = set()
    for test in (ROOT / "packages" / package / "tests" / "unit").rglob("*.py"):
        runs.add(test.relative_to(ROOT).as_posix())
        runs |= _imported(test, seen)

    skipped = sorted(
        path for path in runs if not any(f.fullmatch(path) for f in filters)
    )

    assert not skipped, f"a change to {skipped} would not run unit-{package}"


@pytest.mark.parametrize("package", sorted({*UNIT_PACKAGES, *PKG_INTEGRATION}))
def test_package_local_tests_stay_within_declared_dependencies(package: str) -> None:
    allowed = _package_closure()[package]
    owners = _module_owners()
    violations: list[str] = []
    for kind in ("unit", "integration", "support"):
        tree = ROOT / "packages" / package / "tests" / kind
        if not tree.is_dir():
            continue
        for file in sorted(tree.rglob("*.py")):
            for node in ast.walk(ast.parse(file.read_text())):
                names: list[str] = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [
                        node.module,
                        *(f"{node.module}.{a.name}" for a in node.names),
                    ]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                for name in names:
                    parts = name.split(".")
                    if parts[0] == "hmz" and len(parts) > 1:
                        owner = owners.get(f"hmz.{parts[1]}")
                        if owner is not None and owner not in allowed:
                            rel = file.relative_to(ROOT).as_posix()
                            violations.append(
                                f"{rel} imports {name} (owned by {owner}, not in {sorted(allowed)})"
                            )

    assert not violations, "\n".join(violations)


@pytest.mark.parametrize("topic", TOPICS)
def test_a_topic_runs_when_the_prot_its_tests_read_changed(topic: str) -> None:
    files: set[Path] = set()
    for test in HERE.glob(f"test_{topic}_*.py"):
        _imported(test, files)

    skipped = _unheld(files, _filters()[f"integration-{topic}"])

    assert not skipped, f"a change to {skipped} would not run the {topic} topic"


@pytest.mark.parametrize("package", PKG_INTEGRATION)
def test_a_package_integration_runs_when_the_prot_its_tests_read_changed(
    package: str,
) -> None:
    files: set[Path] = set()
    for test in (ROOT / "packages" / package / "tests" / "integration").rglob("*.py"):
        _imported(test, files)

    skipped = _unheld(files, _filters()[f"pkg-{package}"])

    assert not skipped, f"a change to {skipped} would not run pkg-{package}"


@pytest.mark.parametrize("package", UNIT_PACKAGES)
def test_a_package_runs_when_the_prot_its_tests_read_changed(package: str) -> None:
    files: set[Path] = set()
    for test in (ROOT / "packages" / package / "tests" / "unit").rglob("*.py"):
        _imported(test, files)

    skipped = _unheld(files, _filters()[f"unit-{package}"])

    assert not skipped, f"a change to {skipped} would not run unit-{package}"


def test_the_page_runs_when_the_prot_its_tests_read_changed() -> None:
    web_skipped = _unheld(
        set((ROOT / "packages/hmz-web/tests").glob("*.mjs")),
        _filters()["js-hmz-web"],
    )
    sdk_skipped = _unheld(
        set((ROOT / "packages/hmz-sdk-javascript/tests").glob("*.mjs")),
        _filters()["js-hmz-sdk-javascript"],
    )

    assert not web_skipped, f"a change to {web_skipped} would not run js-hmz-web"
    assert not sdk_skipped, (
        f"a change to {sdk_skipped} would not run js-hmz-sdk-javascript"
    )


def test_every_package_and_topic_belongs_to_pr_inventory() -> None:
    workflow = yaml.safe_load(PR_CHECK.read_text())
    step = next(
        s for s in workflow["jobs"]["dispatch"]["steps"] if s.get("id") == "plan"
    )
    inventory = yaml.safe_load(step["env"]["PR_INVENTORY"])

    raw_pkg_python = inventory["pkg_python"]
    raw_pkg_dedicated = inventory["pkg_dedicated"]
    assert isinstance(raw_pkg_python, list)
    assert isinstance(raw_pkg_dedicated, list)
    pkg_python = cast("list[str]", raw_pkg_python)
    pkg_dedicated = cast("list[str]", raw_pkg_dedicated)
    all_pkgs = [*pkg_python, *pkg_dedicated]
    assert len(all_pkgs) == len(set(all_pkgs)), "duplicate package in PR_INVENTORY"

    expected_py_pkgs = sorted({*UNIT_PACKAGES, *PKG_INTEGRATION})
    missing_pkgs = sorted(set(expected_py_pkgs) - set(all_pkgs))
    assert not missing_pkgs, f"packages missing from PR_INVENTORY: {missing_pkgs}"

    raw_topics = inventory["topics"]
    assert isinstance(raw_topics, list)
    topics = cast("list[str]", raw_topics)
    assert len(topics) == len(set(topics)), "duplicate topic in PR_INVENTORY"
    assert sorted(topics) == sorted(TOPICS)


def test_only_the_checks_that_run_the_debug_binaries_wait_for_them() -> None:
    jobs = yaml.safe_load(PR_CHECK.read_text())["jobs"]
    assert list(jobs) == ["dispatch", "debug-bins", "run", "run-built", "merge-ready"]
    assert jobs["run"]["needs"] == "dispatch"
    assert jobs["debug-bins"]["needs"] == "dispatch"
    assert jobs["run-built"]["needs"] == ["dispatch", "debug-bins"]

    def matrix(job: str) -> str:
        return jobs[job]["strategy"]["matrix"]["include"]

    # Every other key of the two is one: no check is told apart by which of them it is in.
    apart = {"needs", "strategy"}
    run, built = (
        {key: value for key, value in jobs[job].items() if key not in apart}
        for job in ("run", "run-built")
    )
    assert run == built
    assert run["name"] == "${{ matrix.id }}"
    assert matrix("run") == "${{ fromJSON(needs.dispatch.outputs.matrix) }}"
    assert matrix("run-built") == "${{ fromJSON(needs.dispatch.outputs.built_matrix) }}"

    (planned,) = (s for s in jobs["dispatch"]["steps"] if s.get("id") == "plan")
    assert planned["run"] == ".github/scripts/pr-check-plan.sh"
    plan = PR_CHECK_PLAN.read_text()
    whole = r'"matrix=\($matrix | map(select(.needs_debug_bins | not)) | tojson)"'
    assert whole in plan
    assert (
        r'"built_matrix=\($matrix | map(select(.needs_debug_bins)) | tojson)"' in plan
    )
    # A change to any of them runs every check, as one to the plan itself does.
    task_runner = _filters()["task-runner"]
    for script in (CI_RUN_TASK, PR_CHECK_PLAN):
        at = script.relative_to(ROOT).as_posix()
        assert any(one.fullmatch(at) for one in task_runner)
    for job in ('.jobs["debug-bins"]', ".jobs.run", '.jobs["run-built"]'):
        assert f"same '{job}'" in plan


def test_what_is_compiled_into_a_debug_binary_is_in_the_key_of_their_cache() -> None:
    """A binary kept from before a file it holds changed would be tested in the new one's place."""
    keys = {
        key
        for workflow in (PR_CHECK, FULL_CHECK)
        for key in re.findall(
            r"coganchor-debug-static-.*hashFiles\((.*)\)", workflow.read_text()
        )
    }
    assert len(keys) == 1, "one cache has one key"
    globs = re.findall(r"'([^']+)'", keys.pop())
    hashed = [_pattern(glob) for glob in globs]
    for crate in ("coganchor", "hmz-connector", "hmz-daemon"):
        for source in (ROOT / "packages" / crate / "src").rglob("*.rs"):
            if source.name == "tests.rs" or "tests" in source.parts[len(ROOT.parts) :]:
                continue
            for held in re.findall(r'include_\w+!\(\s*"([^"]+)"', source.read_text()):
                at = (source.parent / held).resolve().relative_to(ROOT).as_posix()
                if "/tests/" not in at:
                    assert any(one.fullmatch(at) for one in hashed), f"{source}: {at}"


def test_what_the_daemon_s_check_leaves_out_is_a_check_beside_it() -> None:
    """Whatever selects `hmz-daemon` selects all that its tests and its lint are."""
    plan = PR_CHECK_PLAN.read_text()
    after = plan.split('hit("rust-hmz-daemon")', 1)[1].split("else []", 1)[0]
    for check in ("hmz-daemon", "hmz-daemon/alone", "hmz-daemon/differential"):
        assert f'item("{check}"; "{check}"; {{' in after

    run = CI_RUN_TASK.read_text()
    left = re.findall(r"--without hmz-daemon/(\w+)", run)
    assert left == ["golden", "chance"]
    # The rest it leaves out is what the other runs, by one list.
    alone = run.split("task_daemon_alone() {", 1)[1].split("\n}\n", 1)[0]
    assert (
        'cargo test --locked --no-fail-fast -p hmz-daemon "${ALONE[@]/#/--test=}"'
        in alone
    )
    assert "cargo clippy --locked -p hmz-daemon --all-targets" in alone
    assert run.count("--without=") == 1
    assert '"${ALONE[@]/#/--without=hmz-daemon/}"' in run
    body = run.split("task_daemon_differential() {", 1)[1].split("\n}\n", 1)[0]
    assert '"$scripts/covered.py"' in body
    assert 'python3 "$scripts" --jobs ' in body
    assert '"$scripts/chance"' in body


def test_a_mac_and_windows_run_nothing_that_linux_runs_too() -> None:
    """Their tests are what they alone have, and some from end to end; Ubuntu lints for a Mac."""
    run = CI_RUN_TASK.read_text()
    tasks = {
        one: run.split(f"\ntask_{one}() {{\n", 1)[1].split("\n}\n", 1)[0]
        for one in (
            *("runtime_macos_build", "runtime_macos_tests", "runtime_macos_desktop"),
            *("runtime_macos_lint", "runtime_windows_lint", "runtime_windows_desktop"),
            "e2e_macos",
        )
    }
    lint = tasks.pop("runtime_macos_lint")
    assert "cargo fmt --check --all" in lint
    # On a machine that is no Mac: of a Mac's code all the same, or half of it goes unread.
    assert "for_a_mac.py cargo clippy --locked --target aarch64-apple-darwin" in lint
    assert "--workspace --all-targets -- -D warnings" in lint
    # The one way to a test there is what finds a Mac's own.
    for name, body in tasks.items():
        assert not re.search(r"cargo test|pytest|side_by_side", body), name
    assert "mac_tests.py --build" in tasks["runtime_macos_build"]
    assert tasks["runtime_macos_tests"].endswith("python3 .github/scripts/mac_tests.py")
    # All with one profile, or what one has built another builds again.
    alike = run.split("builds_for_this_mac() {", 1)[1].split("\n}\n", 1)[0]
    assert "export CARGO_PROFILE_DEV_DEBUG=0" in alike
    assert run.count("CARGO_PROFILE_") == 1
    for name in ("runtime_macos_build", "runtime_macos_tests", "runtime_macos_desktop"):
        assert tasks[name].startswith("  builds_for_this_mac\n")


def test_the_scenes_a_mac_runs_are_files_that_are_there(tmp_path: Path) -> None:
    """By what `pytest` is given, and not by what the script reads like."""
    given = tmp_path / "given"
    standing_in = {
        "bin/uv": f'#!/bin/sh\necho "$@" >>"{given}"\n',
        "bin/uname": "#!/bin/sh\necho Darwin\n",
        **{f"target/debug/{one}": "" for one in ("coganchor", "hmz-connector")},
        "target/debug/hmz-daemon": "",
    }
    for at, text in standing_in.items():
        (tmp_path / at).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / at).write_text(text)
        (tmp_path / at).chmod(0o755)
    shutil.copytree(CI_RUN_TASK.parent, tmp_path / ".github/scripts")
    ran = subprocess.run(
        [str(tmp_path / ".github/scripts/ci-run-task.sh"), "run", "e2e/macos"],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
            "GITHUB_ACTIONS": "",
            "CI_SHARED_DIRECTORY": str(tmp_path / "shared"),
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert ran.returncode == 0, ran.stderr
    [pytest_] = [one for one in given.read_text().splitlines() if " pytest " in one]
    scenes = [one for one in pytest_.split() if one.startswith("tests/")]
    assert len(scenes) >= 5
    for scene in scenes:
        assert (ROOT / scene).is_file(), scene


def _mac_tests() -> Any:
    spec = importlib.util.spec_from_file_location(
        "mac_tests", CI_RUN_TASK.with_name("mac_tests.py")
    )
    assert spec
    assert spec.loader
    mac_tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mac_tests)
    return mac_tests


def test_what_runs_a_macs_own_python_tests_finds_each_of_them() -> None:
    """With the options of this project, which it adds to."""
    mac_tests = _mac_tests()
    [(command, names)] = [
        one for one in mac_tests.commands(mac_tests.found()) if one[0][0] == "uv"
    ]
    options = command[command.index("pytest") + 1 :]
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", *options, "--collect-only", "-qq"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert names


def test_the_tests_a_mac_alone_has_are_found_in_the_source(tmp_path: Path) -> None:
    """By what leaves them out elsewhere: a `cfg` of one, of its module or file, or a skip."""
    files = {
        "Cargo.toml": '[workspace]\nmembers = ["packages/one"]\n',
        "packages/one/Cargo.toml": '[package]\nname = "one"\n',
        "packages/one/src/lib.rs": """
#[cfg(target_os = "macos")]
mod own;
#[cfg(any(target_os = "macos", target_os = "linux"))]
mod both {
    #[test]
    fn both_have() {}
}
#[cfg(not(target_os = "macos"))]
#[test]
fn no_mac_has() {}
#[cfg(all(test, target_os = "macos"))]
mod tests {
    /// What it holds.
    #[test]
    fn in_a_module() {}
}
#[test]
fn everybody_has() {}
""",
        "packages/one/src/own.rs": "#[test]\nfn in_a_file_of_its_own() {}\n",
        "packages/one/tests/two.rs": """
#[cfg(target_vendor = "apple")]
#[tokio::test]
async fn by_itself() {}
#[cfg(target_os = "macos")]
#[test]
#[ignore = "of nobody"]
fn ignored() {}
#[test]
#[cfg_attr(not(target_os = "macos"), ignore = "a Mac's")]
fn ignored_elsewhere() {}
#[test]
#[cfg_attr(target_os = "macos", ignore = "no Mac's")]
fn ignored_here() {}
#[test]
fn everybody_has() {}
""",
        "packages/one/tests/three.rs": """#![cfg(target_os = "macos")]
#[test]
fn in_a_whole_file() {}
""",
        "packages/one/tests/unit/test_one.py": """
@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's")
@pytest.mark.parametrize("one", [1])
def test_of_a_mac(one): ...
@pytest.mark.skipif(sys.platform == "darwin", reason="no Mac's")
def test_of_no_mac(): ...
def test_of_all(): ...
WRITTEN = \"\"\"
@pytest.mark.skipif(sys.platform != "darwin", reason="in a string")
def test_of_nobody(): ...
\"\"\"
""",
    }
    for at, text in files.items():
        (tmp_path / at).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / at).write_text(text)
    mac_tests = _mac_tests()
    assert {tuple(one) for one in mac_tests.found(tmp_path)} == {
        ("one", "--lib", "in_a_file_of_its_own"),
        ("one", "--lib", "in_a_module"),
        ("one", "--test=two", "by_itself"),
        ("one", "--test=two", "ignored_elsewhere"),
        ("one", "--test=three", "in_a_whole_file"),
        ("python", "packages/one/tests/unit/test_one.py", "test_of_a_mac"),
    }
    # There are some here, the fence's among them, which no other machine tries.
    here = {one.name for one in mac_tests.found()}
    assert "sandbox_holds_writes_to_the_fence" in here
    # Whichever ran, and none that Linux has.
    said = "test a::b::one ... ok\ntest two ... FAILED\ntest three ... ignored\n"
    said += "tests/test_a.py::test_four[x] PASSED [ 50%]\ntests/test_a.py::test_five FAILED\n"
    assert mac_tests.passed(said) == {"one", "test_four"}


def test_the_desktop_has_no_unit_tests() -> None:
    """It is built, installed and started, and not tested piece by piece."""
    for source in (ROOT / "packages/hmz-desktop/src-tauri/src").rglob("*.rs"):
        assert not re.search(r"#\[(?:\w+::)?test\b|cfg\(.*\btest\b", source.read_text())


def test_a_script_of_ci_is_not_changed_without_a_check() -> None:
    """One that no filter names could be broken, and `merge-ready` pass."""
    listed = subprocess.run(
        ["git", "ls-files", ".github/scripts"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert ".github/scripts/ci-run-task.sh" in listed
    filters = _filters()
    core = [test.read_text() for test in HERE.glob("test_core_*.py")]
    for script in listed:
        by = {
            name
            for name, globs in filters.items()
            if any(one.fullmatch(script) for one in globs)
        }
        assert by, f"a change to {script} would run nothing"
        if any(Path(script).name in test for test in core):
            assert "integration-core" in by, f"nor would one to {script} its tests"
    # What the daemon's tests are run by is tried by running them.
    runner = ".github/scripts/side_by_side.py"
    assert any(one.fullmatch(runner) for one in filters["rust-hmz-daemon"])


def test_coganchor_s_tests_run_when_the_machine_they_run_on_changed() -> None:
    """All of them: each runs in a container of what `packages/coganchor/ci/` says."""
    filters = _filters()
    made_of = ("Dockerfile", "in-container.sh", "clean-machine.sh", "preflight.py")
    for name in made_of:
        at = f"packages/coganchor/ci/{name}"
        assert (ROOT / at).is_file()
        for suite in ("rust-coganchor", "pkg-hmz-drivers"):
            assert any(one.fullmatch(at) for one in filters[suite]), f"{suite}: {at}"
    # The checkout's own uv and Python are what a container has, whichever of them it runs.
    planned = PR_CHECK_PLAN.read_text().split('item("coganchor"; ', 1)[1]
    assert "needs_uv: true" in planned.split("})", 1)[0]


def test_the_drivers_check_leaves_out_none_of_their_tests() -> None:
    run = CI_RUN_TASK.read_text()
    task = run.split("\ntask_pkg_drivers() {\n", 1)[1].split("\n}\n", 1)[0]
    assert "--ignore" not in task
    assert re.findall(r"pytest (\S+)", task) == [
        f"packages/hmz-drivers/tests/{kind}" for kind in ("unit", "integration")
    ]


@pytest.mark.parametrize(
    "workflow", sorted(WORKFLOWS.glob("*.yml")), ids=lambda at: at.name
)
def test_a_workflow_holds_no_long_script(workflow: Path) -> None:
    """A script is one of `.github/scripts`, where it can be run, linted and tested."""
    long = {
        f"{name}: {step.get('name') or step.get('id')}": len(script.splitlines())
        for name, job in yaml.safe_load(workflow.read_text())["jobs"].items()
        for step in job.get("steps", [])
        if len((script := step.get("run", "")).splitlines()) > 8
    }
    assert not long


def test_every_lock_of_pnpm_is_read_by_the_same_pnpm() -> None:
    """Each package names the version for itself, and `pnpm/action-setup` reads one of them."""
    listed = [ROOT / "docs/package.json", *ROOT.glob("packages/*/package.json")]
    read = {at: json.loads(at.read_text()) for at in listed}
    assert {at for at, said in read.items() if {*NEEDS} & {*said}} == {*INSTALLED}
    locks = {
        ROOT / "pnpm-lock.yaml",
        *(at.with_name("pnpm-lock.yaml") for at in listed),
    }
    assert {at for at in locks if at.is_file()} == {
        at.with_name("pnpm-lock.yaml") for at in INSTALLED
    }
    pins = {
        at.relative_to(ROOT).as_posix(): read[at].get("packageManager")
        for at in INSTALLED
    }
    assert re.fullmatch(r"pnpm@\d+\.\d+\.\d+", pins["docs/package.json"] or ""), pins
    assert len({*pins.values()}) == 1, pins


@pytest.mark.parametrize("package", INSTALLED, ids=lambda at: at.parent.name)
def test_a_lock_of_pnpm_is_of_the_package_beside_it(package: Path) -> None:
    """What `pnpm install --frozen-lockfile` refuses: no pull request installs the desktop's."""
    # pnpm looks for this file upwards, and with none here takes that of a checkout around this one.
    settings = yaml.safe_load(package.with_name("pnpm-workspace.yaml").read_text())
    lock = yaml.safe_load(package.with_name("pnpm-lock.yaml").read_text())
    manifest = json.loads(package.read_text())

    assert lock.get("overrides") == settings.get("overrides")
    assert [*lock["importers"]] == ["."]
    locked = {
        kind: {name: one["specifier"] for name, one in needs.items()}
        for kind, needs in lock["importers"]["."].items()
    }
    assert locked == {kind: manifest[kind] for kind in NEEDS if kind in manifest}


def test_the_core_topic_runs_when_a_file_of_pnpm_is_added_at_the_root() -> None:
    """Where there is none: every package would be installed from it."""
    assert not (ROOT / "pnpm-workspace.yaml").exists()
    filters = _filters()["integration-core"]
    for name in ("package.json", "pnpm-workspace.yaml", "pnpm-lock.yaml"):
        assert any(one.fullmatch(name) for one in filters), name


@pytest.mark.parametrize(
    "workflow", sorted(WORKFLOWS.glob("*.yml")), ids=lambda at: at.name
)
def test_a_workflow_names_files_of_pnpm_that_are_there(workflow: Path) -> None:
    """A filter of one that is gone never matches, and a cache's key of one is always the same."""
    text = workflow.read_text()
    said = re.sub(r"(?m)^\s*#.*$", "", text)
    kept = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    gone = {
        name
        for name in PNPM_FILE.findall(said)
        if not any(_pattern(name).fullmatch(one) for one in kept)
    }
    assert not gone
    installed = {at.relative_to(ROOT).as_posix() for at in INSTALLED}
    for job in yaml.safe_load(text)["jobs"].values():
        for step in job.get("steps", []):
            if step.get("uses", "").startswith("pnpm/action-setup@"):
                # Unsaid, it is the root's, which is not there.
                assert step.get("with", {}).get("package_json_file") in installed


def test_a_pull_request_reads_the_store_of_pnpm_that_main_wrote() -> None:
    """`actions/setup-node` restores it by its whole key, the hash of these files in turn."""
    keyed = [
        step["with"]["cache-dependency-path"].split()
        for workflow in (PR_CHECK, FULL_CHECK)
        for job in yaml.safe_load(workflow.read_text())["jobs"].values()
        for step in job.get("steps", [])
        if "cache-dependency-path" in step.get("with", {})
    ]
    locks = [
        at.with_name("pnpm-lock.yaml").relative_to(ROOT).as_posix() for at in INSTALLED
    ]
    assert len(keyed) >= 2
    assert all(one == locks for one in keyed), keyed


def test_a_machine_keeps_the_store_of_pnpm_where_its_tasks_fill_it() -> None:
    """One whose tasks install nothing of the locks has no store, and fails to save it.

    Or it has what a test of its own fetched, which the others would then find by the same key.
    """
    functions = dict(
        re.findall(
            r"^(\w+)\(\) \{\n(.*?)^\}",
            CI_RUN_TASK.read_text(),
            re.MULTILINE | re.DOTALL,
        )
    )
    cases = [
        (pattern.strip(), functions[done[1]])
        for patterns, run in re.findall(
            r"^    ([^\s#*(][^)\n]*)\)(.*?);;",
            functions["dispatch_task"],
            re.MULTILINE | re.DOTALL,
        )
        if (done := re.search(r"\b(task_\w+)", run))
        for pattern in patterns.split("|")
    ]
    jobs = yaml.safe_load(FULL_CHECK.read_text())["jobs"]
    plan = next(s for s in jobs["dispatch"]["steps"] if s.get("id") == "plan")

    fill: dict[str, bool] = {}
    for runtime in yaml.safe_load(plan["env"]["RUNTIMES"]):
        ran = [
            next(body for pattern, body in cases if fnmatch.fnmatchcase(task, pattern))
            for task in runtime["tasks"]
        ]
        installs = any("pnpm install --frozen-lockfile" in body for body in ran)
        assert runtime["keeps_pnpm_store"] is installs, runtime["id"]
        fill[runtime["id"]] = installs
    assert fill["ubuntu-0"]
    assert not all(fill.values())
    (node,) = (
        step
        for step in jobs["run"]["steps"]
        if step.get("uses", "").startswith("actions/setup-node@")
    )
    assert node["with"]["cache"] == "${{ matrix.keeps_pnpm_store && 'pnpm' || '' }}"


def test_a_pull_request_reads_the_rust_that_main_compiled_and_keeps_none() -> None:
    """GitHub drops what was read longest ago once all the caches there are pass 10 GB.

    `target/` is most of a gigabyte. Each pull request that kept its own, which no other can read,
    pushed out `main`'s, and with it what takes the nightly longest to make again.
    """
    kept_on_main = "${{ github.ref == 'refs/heads/main' }}"
    jobs = {
        workflow: yaml.safe_load(workflow.read_text())["jobs"]
        for workflow in (PR_CHECK, FULL_CHECK)
    }

    def with_of(workflow: Path, job: str, action: str) -> list[dict[str, str]]:
        return [
            step.get("with", {})
            for step in jobs[workflow][job].get("steps", [])
            if step.get("uses", "").startswith(f"{action}@")
        ]

    kept: dict[tuple[str, str], object] = {}
    for workflow, named in jobs.items():
        for job in named:
            for one in with_of(workflow, job, "Swatinem/rust-cache"):
                kept[workflow.name, job] = one.get("save-if")
            for one in with_of(workflow, job, "astral-sh/setup-uv"):
                asked = kept_on_main if workflow == FULL_CHECK else False
                assert one.get("save-cache") == asked, (workflow.name, job)
    assert kept == {
        ("pr-check.yml", "debug-bins"): False,
        ("pr-check.yml", "run"): False,
        ("pr-check.yml", "run-built"): False,
        ("full-check.yml", "dispatch"): False,
        ("full-check.yml", "run"): kept_on_main,
    }

    # What a check reads is what the machine that runs the same one on `main` kept.
    plan = next(
        s for s in jobs[FULL_CHECK]["dispatch"]["steps"] if s.get("id") == "plan"
    )
    compiled = {
        task: runtime["rust_cache_key"]
        for runtime in yaml.safe_load(plan["env"]["RUNTIMES"])
        for task in runtime["tasks"]
    }
    read = dict(
        re.findall(
            r'item\("([^"]+)"; "[^"]+"; \{[^}]*?rust_cache_key: "([^"]+)"',
            PR_CHECK_PLAN.read_text(),
        )
    )
    assert sorted(read) == [
        "coganchor",
        "hmz-connector",
        "hmz-daemon",
        "hmz-daemon/alone",
    ]
    assert read == {check: compiled[check] for check in read}


def test_the_landlock_kernels_built_are_kept_however_the_run_ends() -> None:
    """They are long in building, and a run that ends in the midst of them has some.

    `actions/cache` keeps nothing of a run that fails or runs out of time: the next one would begin
    again, and end the same.
    """
    steps = yaml.safe_load(FULL_CHECK.read_text())["jobs"]["run"]["steps"]
    at = "~/.cache/landlock-kernels"
    of_them = [s for s in steps if s.get("with", {}).get("path") == at]
    assert [s["uses"].split("@")[0] for s in of_them] == [
        "actions/cache/restore",
        "actions/cache/save",
    ]
    restore, save = of_them
    (key,) = (s for s in steps if KERNELS_KEY.name in s.get("run", ""))
    order = [steps.index(s) for s in (restore, key, save)]
    ran = next(
        i for i, s in enumerate(steps) if "full-check-run.sh" in s.get("run", "")
    )
    assert order[0] < ran < order[1] < order[2]

    whole = restore["with"]["key"]
    assert restore["with"]["restore-keys"].strip() == f"{whole}-"
    assert key["env"] == {
        "WHOLE": "${{ steps.kernels.outputs.cache-primary-key }}",
        "RESTORED": "${{ steps.kernels.outputs.cache-matched-key }}",
    }
    assert restore["id"] == "kernels"
    assert key["if"] == "${{ always() && matrix.needs_landlock_kernels }}"
    assert save["if"] == f"${{{{ always() && steps.{key['id']}.outputs.key != '' }}}}"
    assert save["with"]["key"] == f"${{{{ steps.{key['id']}.outputs.key }}}}"

    # The same kernels in the task, in the key and in what counts them.
    task = re.search(r'for pair in ((?:"[\d.]+ \d+" ?)+)', CI_RUN_TASK.read_text())
    counted = re.search(
        r"^for version in ([\d. ]+); do$", KERNELS_KEY.read_text(), re.MULTILINE
    )
    assert task
    assert counted
    versions = re.findall(r'"([\d.]+) ', task[1])
    assert counted[1].split() == versions
    assert whole.startswith(f"landlock-kernels-{'-'.join(versions)}-${{{{ hashFiles(")


@pytest.mark.parametrize(
    ("built", "restored", "key"),
    [
        ((), "", ""),
        (("5.15",), "", "whole-1"),
        (("5.15", "6.8", "6.10"), "whole-1", "whole-3"),
        (("5.15", "6.8", "6.10"), "whole-3", ""),
        (("5.15", "6.8", "6.10", "6.12", "7.1"), "whole-3", "whole"),
        (("5.15", "6.8", "6.10", "6.12", "7.1"), "", "whole"),
        (("5.15", "6.8", "6.10", "6.12", "7.1"), "whole", ""),
    ],
    ids=["none", "one", "more", "no-more", "the-rest", "all", "all-restored"],
)
def test_landlock_kernels_are_kept_where_there_are_more_than_before(
    tmp_path: Path, built: tuple[str, ...], restored: str, key: str
) -> None:
    """One whose build was cut short has its directory and no `bzImage`, and does not count."""
    kernels = tmp_path / ".cache/landlock-kernels"
    for version in ("5.15", "6.8", "6.10", "6.12", "7.1"):
        at = kernels / f"linux-{version}-abc"
        if version in built:
            at.mkdir(parents=True)
            (at / "bzImage").touch()
        elif built:
            at.mkdir(parents=True)
            (at / "bzImage.tmp").touch()
            break
    output = tmp_path / "output"
    subprocess.run(
        ["bash", str(KERNELS_KEY)],
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
            "GITHUB_OUTPUT": str(output),
            "WHOLE": "whole",
            "RESTORED": restored,
        },
        check=True,
    )
    assert output.read_text() == f"key={key}\n"


def test_no_check_is_merged_without() -> None:
    jobs = yaml.safe_load(PR_CHECK.read_text())["jobs"]
    gate = jobs["merge-ready"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == set(jobs) - {"merge-ready"}
    skips = gate["steps"][0]["with"]["allowed-skips"]
    # One skipped as what it waits for failed is no check that passed.
    assert skips == (
        "${{ needs.dispatch.outputs.debug_bins == 'false'"
        " && 'debug-bins, run-built' || '' }}"
    )
    assert jobs["debug-bins"]["if"] == (
        "${{ needs.dispatch.outputs.debug_bins == 'true' }}"
    )


@pytest.mark.parametrize(
    ("workflow", "events"),
    [
        (PR_CHECK, {"pull_request"}),
        (FULL_CHECK, {"push", "schedule", "workflow_call"}),
    ],
    ids=["pr-check", "full-check"],
)
def test_no_check_is_started_by_hand(workflow: Path, events: set[str]) -> None:
    """Neither workflow has `workflow_dispatch`, or any other event that one could ask for."""
    # `on` is a boolean to YAML 1.1.
    assert set(yaml.safe_load(workflow.read_text())[True]) == events


def test_the_full_check_is_called_by_a_release_alone() -> None:
    """Another workflow that calls it would be a way to start it by hand."""
    callers = {
        workflow.name
        for workflow in WORKFLOWS.glob("*.yml")
        for job in yaml.safe_load(workflow.read_text())["jobs"].values()
        if job.get("uses", "")
        .split("@")[0]
        .endswith("/.github/workflows/full-check.yml")
    }
    assert callers == {"publish.yml"}


@pytest.mark.skipif(YQ is None or JQ is None, reason="needs yq and jq")
@pytest.mark.parametrize("left_out", [None, "hmz", "hmz-web", "integration/core"])
def test_full_check_is_planned_unless_a_suite_is_left_out(
    left_out: str | None, tmp_path: Path
) -> None:
    dispatch = yaml.safe_load(FULL_CHECK.read_text())["jobs"]["dispatch"]
    step = next(s for s in dispatch["steps"] if s.get("id") == "plan")
    runtimes = yaml.safe_load(step["env"]["RUNTIMES"])
    for runtime in runtimes:
        runtime["tasks"] = [t for t in runtime["tasks"] if t != left_out]
    output = tmp_path / "output"
    output.touch()
    # Where the machine has them: the PATH of a test holds little.
    reads = {str(Path(one).parent) for one in (YQ, JQ) if one}

    planned = subprocess.run(
        ["bash", str(ROOT / step["run"])],
        cwd=ROOT,
        env={
            **os.environ,
            "PATH": os.pathsep.join([*sorted(reads), os.environ["PATH"]]),
            "RUNTIMES": yaml.safe_dump(runtimes),
            "GITHUB_OUTPUT": str(output),
        },
        capture_output=True,
        text=True,
        check=False,
    )

    if left_out is None:
        assert planned.returncode == 0, planned.stderr
        said = dict(line.split("=", 1) for line in output.read_text().splitlines())
        assert json.loads(said["matrix"]) == runtimes
        return
    assert planned.returncode != 0
    assert f": {left_out.removeprefix('integration/')}" in planned.stderr
    assert not output.read_text()


def test_full_check_runtimes_cover_every_package_topic_and_platform() -> None:
    workflow = yaml.safe_load(FULL_CHECK.read_text())
    assert list(workflow["jobs"].keys()) == ["dispatch", "run", "analyze"]

    step = next(
        s for s in workflow["jobs"]["dispatch"]["steps"] if s.get("id") == "plan"
    )
    raw_runtimes = yaml.safe_load(step["env"]["RUNTIMES"])
    assert isinstance(raw_runtimes, list)
    runtimes = cast("list[dict[str, Any]]", raw_runtimes)
    assert runtimes

    ids = [str(r["id"]) for r in runtimes]
    assert len(ids) == len(set(ids)), f"duplicate runtime ids: {ids}"
    # Ubuntu's part may be split over more machines; macOS and Windows have one each.
    assert [i for i in ids if not i.startswith("ubuntu-")] == ["macos-0", "windows-0"]

    allowed_runners = {"ubuntu-latest", "macos-latest", "windows-latest"}
    for rt in runtimes:
        assert rt["os"] in allowed_runners, (
            f"unexpected runner {rt['os']} in {rt['id']}"
        )

    def _normalize_pkgs(tasks: list[str]) -> set[str]:
        out: set[str] = set()
        for t in tasks:
            if t == "hmz-web-py":
                out.add("hmz-web")
            elif t == "hmz" or t.startswith("hmz-"):
                out.add(t)
        return out

    def _normalize_topics(tasks: list[str]) -> set[str]:
        return {
            t.removeprefix("integration/")
            for t in tasks
            if t.startswith("integration/")
        }

    ubuntu_tasks = [
        str(t)
        for r in runtimes
        if str(r["id"]).startswith("ubuntu")
        for t in r["tasks"]
    ]
    macos_tasks = [
        str(t) for r in runtimes if str(r["id"]).startswith("macos") for t in r["tasks"]
    ]
    windows_tasks = [
        str(t)
        for r in runtimes
        if str(r["id"]).startswith("windows")
        for t in r["tasks"]
    ]

    expected_py_pkgs = set(UNIT_PACKAGES) | set(PKG_INTEGRATION)
    assert not (expected_py_pkgs - _normalize_pkgs(ubuntu_tasks))
    assert not (set(TOPICS) - _normalize_topics(ubuntu_tasks))

    for required in (
        "static",
        "docs",
        "coganchor",
        "hmz-connector",
        "hmz-sdk-javascript",
        "runtime/linux-landlock",
        "e2e/machines",
        # The scenes of the documentation, a third of its pages each.
        "e2e/docs-1-of-3",
        "e2e/docs-2-of-3",
        "e2e/docs-3-of-3",
        # The web page, in each browser.
        "e2e/web-chromium",
        "e2e/web-webkit-1-of-2",
        "e2e/web-webkit-2-of-2",
    ):
        assert required in ubuntu_tasks, f"{required} missing from ubuntu runtimes"
    # `runtime/macos-rust` runs all that `hmz-daemon` does, on Linux tasks of their own.
    for required in ("hmz-daemon", "hmz-daemon/alone", "hmz-daemon/differential"):
        assert required in ubuntu_tasks, f"{required} missing from ubuntu runtimes"
    # What they alone can: the rest is Ubuntu's, whatever it is.
    assert set(macos_tasks) == {
        "runtime/macos-build",
        "runtime/macos-tests",
        "runtime/macos-desktop",
        "e2e/macos",
    }
    assert set(windows_tasks) == {"runtime/windows-lint", "runtime/windows-desktop"}
    # It takes no Mac.
    assert "runtime/macos-lint" in ubuntu_tasks
    linting = next(r for r in runtimes if "runtime/macos-lint" in r["tasks"])
    assert linting["needs_rust"]
    # Whatever has several runs some of them at once.
    for rt in runtimes:
        beside = len(rt["tasks"]) - rt.get("alone", 0)
        assert (rt.get("at_once", 1) > 1) == (len(rt["tasks"]) > 1), rt["id"]
        assert len(rt["tasks"]) == 1 or beside > 1, rt["id"]
    alone = {rt["id"]: rt["tasks"][: rt["alone"]] for rt in runtimes if "alone" in rt}
    assert alone == {
        # They build programs in place of those that others run, or write to the checkout.
        "ubuntu-0": ["hmz-connector", "coganchor", "hmz-web"],
        "ubuntu-1": ["hmz-daemon/alone", "hmz-daemon"],
        "macos-0": ["runtime/macos-build"],
    }
    # What hangs there is named by the task's end, which the job's would take away.
    (mac,) = (r for r in runtimes if "within" in r)
    assert mac["id"] == "macos-0"
    assert int(str(mac["within"])) + 300 == int(str(mac["timeout"])) * 60


@pytest.mark.parametrize("colored", [False, True], ids=["plain", "colored"])
@pytest.mark.parametrize(
    ("allowed", "status"),
    [("the browser raises none", 0), ("the browser", 1), ("", 1)],
    ids=["for-the-reason", "for-a-part-of-it", "for-none"],
)
def test_a_skip_passes_the_full_check_for_the_reason_named_alone(
    tmp_path: Path, colored: bool, allowed: str, status: int
) -> None:
    """What pytest prints is counted alike with colors, which a runner has it print in."""
    said = "SKIPPED [2] tests/a.py:3: the browser raises none\n=== 5 passed, 2 skipped in 1s ===\n"
    if colored:
        said = said.replace("SKIPPED", "\x1b[33mSKIPPED\x1b[0m").replace(
            "2 skipped", "\x1b[33m2 skipped\x1b[0m"
        )
    uv = tmp_path / "uv"
    (tmp_path / "said").write_text(said, encoding="utf-8")
    uv.write_text(f"#!/bin/sh\ncat '{tmp_path}/said'\n", encoding="utf-8")
    uv.chmod(0o755)
    script = CI_RUN_TASK.read_text(encoding="utf-8")
    found = re.search(r"^whole\(\) \{\n.*?^\}\n", script, re.MULTILINE | re.DOTALL)
    assert found
    ran = subprocess.run(
        ["bash", "-c", f"set -euo pipefail\n{found[0]}\nmay_skip='{allowed}'\nwhole"],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == status, ran.stdout + ran.stderr


def test_a_check_for_a_mac_finds_compilers_that_answer_and_compile_nothing(
    tmp_path: Path,
) -> None:
    """What a build script asks of a Mac's compilers, asked where there are none."""
    asks = """
    set -e
    printf 'APPLE=__APPLE_CC__\nMADE=ONE\n' > one.c
    test "$(command -v cc)" != "$CC_aarch64_apple_darwin"
    test -d "$(xcrun --show-sdk-path)"
    "$CC_aarch64_apple_darwin" --version | grep -q 'Apple clang'
    "$CC_aarch64_apple_darwin" -target arm64-apple-macosx -DONE=2 -E one.c | grep -q MADE=2
    "$CC_aarch64_apple_darwin" -framework Cocoa -c one.c -o made.o -MF made.d
    "$CC_aarch64_apple_darwin" -c one.c
    "$AR_aarch64_apple_darwin" cq libone.a made.o one.o
    "$RANLIB_aarch64_apple_darwin" libone.a
    ls
    exit 7
    """
    script = CI_RUN_TASK.with_name("for_a_mac.py")

    ran = subprocess.run(
        [sys.executable, str(script), "sh", "-c", asks],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
    )

    assert ran.returncode == 7, ran.stderr
    assert ran.stdout.split() == [
        *("libone.a", "made.d", "made.o", "one.c", "one.o", "target")
    ]
