"""Real agents on real tasks: optional, slow (5-30 min a test) and paid for in tokens.

Never in CI, but for the files that `docs/maintainer/tests.md` names,
and left out of a plain `uv run pytest`; run one by naming it, e.g.
`uv run pytest tests/e2e/test_flows_ralph.py`. A test skips, saying why, where what it
needs -- a CLI, its sign-in, docker, ssh -- is not on this machine.

`tests/support/homes.py` still keeps each test's Humanize home, daemon and temp dir its own,
as `tests/support/suite.py` loads it; the CLIs' own sign-ins are used in place, never copied.
Humanize ships no flow, so the loops the tests run are named by their ids, as anybody's are, and
fetched from GitHub as they are run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.e2e.real import SAMPLE
from tests.support.homes import as_them, setting

#: The sample project the tasks are set on, not itself a test.
collect_ignore = ["sample"]


@pytest.fixture(autouse=True)
def _no_real_agents(_humanize_home: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overrides the root's: the agents installed here are what these tests run.

    As whoever runs the suite, whose `HOME` and `PATH` the suite's own stand in for between
    tests, once the test's own home is named.
    """
    as_them(monkeypatch)


@pytest.fixture(autouse=True, scope="session")
def _clones_nothing_elsewhere() -> None:
    """Overrides the root's: the loops are fetched from GitHub, by their ids."""


@pytest.fixture(autouse=True)
def _reaches_github(
    _keeps_git_on_this_machine: None,
    _no_real_agents: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lets the test's home reach GitHub, which the loops it runs are fetched from."""
    # What the root says to make every clone from GitHub fail at once: in the home's own git
    # settings, which its guard has looked for by now, and in variables.
    (Path(os.environ["XDG_CONFIG_HOME"]) / "git" / "config").unlink()
    for name in ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"):
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _priced(_humanize_home: None) -> None:
    """Fetches the price list, so a run's `budget.cost` can stop what it spends."""
    setting("prices", value=True)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A fresh git repository holding the sample project, committed once.

    `tests/test_stats.py` in it fails until `median` and `mode` are written: a task's
    outcome is checked by running `python -m pytest` there afterwards.
    """
    at = tmp_path / "stats"
    shutil.copytree(SAMPLE, at)
    for argv in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "add", "-A"],
        [
            "git",
            "-c",
            "user.name=hmz",
            "-c",
            "user.email=hmz@example.invalid",
            "commit",
            "-q",
            "-m",
            "init",
        ],
    ):
        subprocess.run(argv, cwd=at, check=True)
    return at
