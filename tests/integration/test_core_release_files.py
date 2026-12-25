"""The files a release is, as `.github/workflows/publish.yml` builds, checks and publishes them.

The workflow names the Python packages in each step that handles them, and refuses a run whose
files are not the ones a release has. Those names are held here to `packages/`, so that a package
added is one released, and the step that checks the files is run on files made up.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

#: Every distribution of the repository, as PyPI names it.
PACKAGES = {
    tomllib.loads(one.read_text())["project"]["name"]
    for one in (ROOT / "packages").glob("*/pyproject.toml")
}

VERSION, PEP440 = "1.2.0-beta.3", "1.2.0b3"

UNIX = ("linux-x86_64", "linux-aarch64", "darwin-x86_64", "darwin-aarch64")

#: What `tools/daemon_wheel.py` names the wheels of the programs the `daemon` job builds.
DAEMONS = {
    f"hmz_daemon-{PEP440}-py3-none-{platform}.whl"
    for platform in (
        "manylinux_2_17_x86_64.manylinux2014_x86_64.musllinux_1_1_x86_64",
        "manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64",
        "macosx_11_0_x86_64",
        "macosx_11_0_arm64",
    )
}

DISTRIBUTIONS = DAEMONS | {
    f"{package.replace('-', '_')}-{PEP440}{suffix}"
    for package in PACKAGES - {"hmz-daemon"}
    for suffix in ("-py3-none-any.whl", ".tar.gz")
}

ASSETS = {
    f"humanize-{VERSION}-macos-universal.dmg",
    f"humanize-{VERSION}-windows-x64-setup.exe",
    *(
        f"{program}-{VERSION}-{platform}.tar.gz"
        for program in ("hmz-connector", "hmz-daemon")
        for platform in UNIX
    ),
}


def _jobs() -> dict[str, Any]:
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())
    return cast("dict[str, Any]", workflow["jobs"])


def _script(job: str, step: str) -> str:
    """What a named step of a job runs."""
    (found,) = (one for one in _jobs()[job]["steps"] if one.get("name") == step)
    return cast("str", found["run"])


def _named(script: str) -> set[str]:
    """The packages a step goes through, of the one loop over them it has."""
    (named,) = re.findall(r"for pkg in ([\w -]+); do", script)
    return set(named.split())


@pytest.mark.parametrize(
    "step",
    ["The branch still, and what PyPI holds already", "PyPI holds this run's files"],
)
def test_every_package_is_looked_for_on_pypi(step: str) -> None:
    assert _named(_script("publish", step)) == PACKAGES


def test_every_package_is_built_and_pinned_to_the_release() -> None:
    script = _script("build", "Build the wheels and the sdists")
    # The daemon's wheels are of programs already built, and no sdist could hold one.
    assert _named(script) == PACKAGES - {"hmz-daemon"}
    assert "tools/daemon_wheel.py" in script
    (first_party,) = re.findall(r"first_party = \{([^}]*)\}", script)
    # Every one but `hmz`, which no other needs.
    assert set(re.findall(r'"([\w-]+)"', first_party)) == PACKAGES - {"hmz"}


@pytest.mark.parametrize("job", ["coganchor", "connector", "daemon"])
def test_a_program_is_built_for_every_platform(job: str) -> None:
    built = _jobs()[job]["strategy"]["matrix"]["include"]
    assert {one["platform"] for one in built} == set(UNIX)


def _checked(
    tmp_path: Path, dist: set[str], assets: set[str]
) -> subprocess.CompletedProcess[str]:
    """The step that checks a release's files, run where these are the ones built."""
    for kind, names in (("dist", dist), ("release", assets)):
        (tmp_path / kind).mkdir()
        for name in names:
            (tmp_path / kind / name).write_text(name)
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", _script("assemble", "The release's files")],
        cwd=tmp_path,
        env={**os.environ, "VERSION": VERSION, "PEP440": PEP440},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.skipif(
    sys.platform != "linux", reason="the step runs on Linux, with GNU's tools"
)
class TestTheFilesOfARelease:
    def test_all_of_them_pass_and_are_listed_by_what_they_hold(
        self, tmp_path: Path
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS, ASSETS)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        listed = (tmp_path / "dist.sha256").read_text().splitlines()
        assert {line.split("  ")[1] for line in listed} == DISTRIBUTIONS

    @pytest.mark.parametrize("missing", sorted(DAEMONS))
    def test_a_release_without_a_daemon_for_a_platform_is_refused(
        self, tmp_path: Path, missing: str
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS - {missing}, ASSETS)
        assert checked.returncode == 1
        assert "::error::The Python distributions are not exactly" in checked.stdout

    def test_a_daemon_with_no_program_in_it_is_refused(self, tmp_path: Path) -> None:
        empty = f"hmz_daemon-{PEP440}-py3-none-any.whl"
        assert _checked(tmp_path, DISTRIBUTIONS | {empty}, ASSETS).returncode == 1

    def test_a_release_without_a_program_s_tarball_is_refused(
        self, tmp_path: Path
    ) -> None:
        missing = f"hmz-daemon-{VERSION}-linux-aarch64.tar.gz"
        assert _checked(tmp_path, DISTRIBUTIONS, ASSETS - {missing}).returncode == 1
