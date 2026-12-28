"""Every pytest of this repository loads `tests/support/suite.py`, wherever it is started.

That plugin alone keeps a test out of the home and the runtime directory of whoever runs the
suite, and only `addopts` of the root `pyproject.toml` loads it. pytest reads one configuration,
the nearest one above what it is given: another one anywhere, and the tests under it run with
no guard, saying nothing.
"""

from __future__ import annotations

import configparser
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from itertools import pairwise
from pathlib import Path

import pytest

#: The repository's root, whose `pyproject.toml` configures every pytest.
ROOT = Path(__file__).resolve().parents[2]

#: The plugin, and those it loads.
SUITE = "tests.support.suite"
LOADED = (
    SUITE,
    "tests.support.daemons",
    "tests.support.homes",
    "tests.support.unit",
    "tests.support.integration",
)

#: What pytest takes for its configuration by the name alone, even where it is empty.
NAMED = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini")

#: And what it takes for it where it has a section for pytest.
SECTIONS = {"tox.ini": "pytest", "setup.cfg": "tool:pytest"}


def _configures(file: Path) -> bool:
    """Whether pytest would take `file` for its configuration."""
    if file.name in NAMED:
        return True
    if file.name == "pyproject.toml":
        return "pytest" in tomllib.loads(file.read_text()).get("tool", {})
    if file.name in SECTIONS:
        read = configparser.RawConfigParser(strict=False, allow_no_value=True)
        read.read_string(file.read_text())
        return read.has_section(SECTIONS[file.name])
    return False


@pytest.mark.parametrize(
    ("name", "content", "configures"),
    [
        *((name, "", True) for name in NAMED),
        ("pyproject.toml", "[tool.pytest]\naddopts = []\n", True),
        ("pyproject.toml", "[tool.pytest.ini_options]\n", True),
        ("pyproject.toml", "[tool.ruff]\n", False),
        ("tox.ini", "[pytest]\n", True),
        ("tox.ini", "[tox]\n", False),
        ("setup.cfg", "[tool:pytest]\n", True),
        ("setup.cfg", "[metadata]\n", False),
    ],
)
def test_a_configuration_of_pytests_is_known_for_one(
    tmp_path: Path, name: str, content: str, configures: bool
) -> None:
    file = tmp_path / name
    file.write_text(content)

    assert _configures(file) is configures


def test_only_the_root_configures_pytest() -> None:
    # Those not committed yet too, and nothing that is ignored: `node_modules`, `.venv`.
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()

    found = [
        one for one in listed if (ROOT / one).is_file() and _configures(ROOT / one)
    ]

    assert found == ["pyproject.toml"], "a second one runs its tests with no guard"


def test_the_root_loads_the_suites_plugin() -> None:
    read = tomllib.loads((ROOT / "pyproject.toml").read_text())
    options = read["tool"]["pytest"]["ini_options"]["addopts"]

    assert ("-p", SUITE) in pairwise(options)


#: Written beside the run and named to it: what each of its processes has once it is
#: configured, which is before it collects anything. One test of those it is given is run.
PROBE = f"""
import json
import os
from pathlib import Path


def pytest_configure(config):
    worker = getattr(config, "workerinput", {{"workerid": "controller"}})["workerid"]
    said = {{
        "runtime": os.environ.get("XDG_RUNTIME_DIR"),
        "loaded": [one for one in {LOADED!r} if config.pluginmanager.has_plugin(one)],
    }}
    Path(__file__).with_name(worker + ".json").write_text(json.dumps(said))


def pytest_collection_modifyitems(items):
    del items[1:]
"""


@pytest.mark.parametrize(
    ("started", "given"),
    [
        (".", "tests/integration/test_core_ci_limited.py"),
        ("packages/hmz-cli", "tests/unit"),
    ],
)
def test_a_pytest_and_its_workers_are_kept_off_the_runtime_directory(
    tmp_path: Path, started: str, given: str
) -> None:
    (tmp_path / "suite_probe.py").write_text(PROBE)
    # Short, as a socket's path must be, should one be made in it after all.
    runtime = Path(tempfile.mkdtemp(prefix="run-"))
    # As whoever runs the suite would, and not as a test of it: no pytest of ours.
    outside = {
        name: one
        for name, one in os.environ.items()
        if not name.startswith(("PYTEST_", "COV_"))
    }

    ran = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-q", "-n", "2", given),
            *("-p", "suite_probe", "-p", "no:cacheprovider"),
        ],
        cwd=ROOT / started,
        env={**outside, "XDG_RUNTIME_DIR": str(runtime), "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=200,
        check=False,
    )

    assert "1 passed" in ran.stdout, ran.stdout[-2000:] + ran.stderr[-2000:]
    said = {one.stem: json.loads(one.read_text()) for one in tmp_path.glob("*.json")}
    kept = {"runtime": None, "loaded": [*LOADED]}
    assert said == {"controller": kept, "gw0": kept, "gw1": kept}
    assert [*runtime.iterdir()] == []
