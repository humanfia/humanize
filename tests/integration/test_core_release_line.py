"""The release rules, `.github/scripts/release-line.sh`, against a repository and a GitHub made up.

`plan` is publish.yml's first step on a dispatch: the version (`X.Y.0-beta.N` or `X.Y.Z`), the
branch it goes on (`release/X.Y`), and its tag and PyPI not having it yet. `pr-title` validates
Conventional Commit pull request titles, and `notes` generates user-facing Markdown release notes
from Conventional Commits since the previous published release. Stand-ins for `gh` and `curl`
answer from a world each test makes up: GitHub's releases and refs, and the files PyPI holds of
each version.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

#: Found before a test's own `PATH` is set, which may not have it.
JQ = shutil.which("jq")

pytestmark = pytest.mark.skipif(
    JQ is None or any(shutil.which(tool) is None for tool in ("bash", "git")),
    reason="needs bash, git and jq",
)

#: The rules, in the repository `hmz/tests/` is in.
SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/release-line.sh"

#: Every distribution of the repository, as PyPI names it.
PACKAGES = {
    tomllib.loads(one.read_text())["project"]["name"]
    for one in (SCRIPT.parents[2] / "packages").glob("*/pyproject.toml")
}

#: `gh api [--paginate] PATH --jq PROGRAM`: GitHub's releases and refs, through the program.
_GH = """
import json, os, subprocess, sys
world = json.load(open(os.environ["WORLD"]))
args, path, program = sys.argv[2:], "", "."
while args:
    arg = args.pop(0)
    if arg == "--jq":
        program = args.pop(0)
    elif arg != "--paginate":
        path = arg
route = path.removeprefix("repos/humanfia/humanize/").partition("?")[0]
if any(failing in path for failing in world["fails"]):
    sys.exit("gh: Server Error (HTTP 502)")
answered = [body for part, body in world["answers"].items() if part in path]
if answered:
    body = answered[0]
elif route == "releases":
    body = world["releases"]
elif route.startswith("git/matching-refs/"):
    prefix = "refs/" + route.removeprefix("git/matching-refs/")
    body = [{"ref": ref} for ref in world["refs"] if ref.startswith(prefix)]
else:
    sys.exit("gh: Not Found (HTTP 404): " + path)
said = subprocess.run(["jq", "-r", program], input=json.dumps(body), text=True, capture_output=True)
sys.stdout.write(said.stdout)
sys.stderr.write(said.stderr)
sys.exit(said.returncode)
"""

#: `curl -s -w '\\n%{http_code}' https://pypi.org/pypi/<package>/<version>/json`: PyPI's answer.
_CURL = """
import json, os, sys
world = json.load(open(os.environ["WORLD"]))
package, version = sys.argv[-1].split("/")[-3:-1]
if world["pypi_broken"] == "transfer":
    print('{"urls": [', end="")
    sys.exit(18)
if world["pypi_broken"] == "truncated":
    print('{"urls": [\\n200', end="")
elif world["pypi"] is None or package == world["pypi_silent_on"]:
    print("upstream unavailable\\n503", end="")
elif version in world["pypi"] and package == world["pypi_package"]:
    files = [{"filename": name, "digests": {"sha256": digest}}
             for name, digest in world["pypi"][version]]
    print(json.dumps({"urls": files}) + "\\n200", end="")
else:
    print("{}\\n404", end="")
"""


class Repository:
    """`main`: 0.5's first beta, a fix, a feature; and `release/0.5` cut at the beta."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.path = home / "clone"
        self.path.mkdir()
        (home / "bin").mkdir()
        for name, source in (("gh", _GH), ("curl", _CURL)):
            (home / "bin" / name).write_text(f"#!{sys.executable} -I\n{source}")
            (home / "bin" / name).chmod(0o755)
        assert JQ is not None
        (home / "bin" / "jq").symlink_to(JQ)
        #: The releases GitHub lists, as its API gives them.
        self.releases: list[dict[str, Any]] = []
        #: The branches GitHub has, beyond `main`.
        self.branches: list[str] = ["release/0.5"]
        #: The files PyPI holds of each version, as (name, sha256); None: PyPI does not answer.
        self.pypi: dict[str, list[tuple[str, str]]] | None = {}
        #: The package PyPI holds those of, and one it does not answer about.
        self.pypi_package, self.pypi_silent_on = "hmz", ""
        #: How PyPI's answer breaks: "truncated" (a cut 200), "transfer" (curl fails), or not.
        self.pypi_broken = ""
        #: The paths GitHub fails, and the paths it answers with a body of the test's own.
        self.fails: list[str] = []
        self.answers: dict[str, Any] = {}
        self.env = {
            **os.environ,
            "PATH": f"{home / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Maintainer",
            "GIT_AUTHOR_EMAIL": "maintainer@example.com",
            "GIT_COMMITTER_NAME": "Maintainer",
            "GIT_COMMITTER_EMAIL": "maintainer@example.com",
        }
        self.git("init", "-q", "-b", "main")
        self.beta = self.commit("feat(core): what 0.5 adds")
        self.tag("v0.5.0-beta.1", self.beta, published=True)
        self.fix = self.commit("fix(core): a fix")
        self.feature = self.commit("feat(core): what 0.6 adds")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("switch", "-q", "-c", "release/0.5", self.beta)

    def git(self, *args: str) -> str:
        """Runs git in the repository; its output."""
        done = subprocess.run(
            ["git", *args],
            cwd=self.path,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def commit(self, message: str) -> str:
        """A commit of `message` on the branch checked out; its id."""
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def tag(
        self, name: str, commit: str, *, published: bool = False, annotated: bool = True
    ) -> None:
        """A tag `name` on `commit`, annotated as a release is, and whether GitHub published it."""
        self.git("tag", *(("-a", "-m", name) if annotated else ()), name, commit)
        if published:
            self.releases.append({"tag_name": name, "draft": False})

    def run(self, *args: str, ref: str = "", sha: str = "") -> tuple[int, str, str]:
        """Runs the rules with `args`, dispatched on `ref` at `sha`: status, output, outputs."""
        world, outputs = self.home / "world.json", self.home / "outputs"
        tags = [f"refs/tags/{name}" for name in self.git("tag", "-l").split()]
        refs = [f"refs/heads/{branch}" for branch in ["main", *self.branches]] + tags
        world.write_text(
            json.dumps(
                {
                    "releases": self.releases,
                    "refs": refs,
                    "pypi": self.pypi,
                    "pypi_broken": self.pypi_broken,
                    "pypi_package": self.pypi_package,
                    "pypi_silent_on": self.pypi_silent_on,
                    "fails": self.fails,
                    "answers": self.answers,
                }
            )
        )
        outputs.write_text("")
        done = subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=self.path,
            env={
                **self.env,
                "GH_TOKEN": "stand-in",
                "GITHUB_REPOSITORY": "humanfia/humanize",
                "GITHUB_REF": ref,
                "GITHUB_SHA": sha,
                "GITHUB_OUTPUT": str(outputs),
                "WORLD": str(world),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return done.returncode, done.stdout + done.stderr, outputs.read_text()

    def plan(
        self, version: str, ref: str = "release/0.5", sha: str = ""
    ) -> tuple[int, str, str]:
        """`plan` for `version`, dispatched on the branch `ref` at `sha` (its tip by default)."""
        return self.run("plan", version, ref=f"refs/heads/{ref}", sha=sha or self.tip())

    def tip(self) -> str:
        """The commit checked out."""
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def line(tmp_path: Path) -> Repository:
    """The repository, `release/0.5` checked out at its first beta."""
    return Repository(tmp_path)


@pytest.mark.parametrize(
    ("version", "branch"),
    [
        ("0.6.0-beta.1", "release/0.6"),
        ("0.6.0-beta.12", "release/0.6"),
        ("0.6.0", "release/0.6"),
        ("0.6.2", "release/0.6"),
    ],
)
def test_every_version_goes_on_its_release_branch(
    line: Repository, version: str, branch: str
) -> None:
    status, printed, _ = line.run("branch", version)

    assert (status, printed.strip()) == (0, branch), printed


@pytest.mark.parametrize(
    "version",
    [
        "next",
        "0.6",
        "v0.6.0",
        "06.0.0",
        "0.6.0-dev.1",
        "0.6.0-alpha.1",
        "0.6.0-rc.1",
        "0.6.2-rc.1",
        "0.6.0-beta.0",
        "0.6.2-alpha.1",
        "0.6.2-beta.1",
    ],
)
def test_no_other_version_is_released(line: Repository, version: str) -> None:
    status, printed, _ = line.run("branch", version)

    assert status != 0
    assert f"{version} is no release version" in printed, printed


@pytest.mark.parametrize(
    ("version", "ref", "pep440"),
    [
        ("0.6.0-beta.1", "release/0.6", "0.6.0b1"),
        ("0.5.0", "release/0.5", "0.5.0"),
        ("0.5.1", "release/0.5", "0.5.1"),
    ],
)
def test_a_release_on_its_branch_is_planned_with_what_the_jobs_after_need(
    line: Repository, version: str, ref: str, pep440: str
) -> None:
    if ref == "release/0.6":
        line.branches.append("release/0.6")
        line.git("switch", "-q", "-c", "release/0.6", "main")
    else:
        line.commit("feat(core): maintainers decide what lands on release branches")

    status, printed, outputs = line.plan(version, ref=ref)

    assert status == 0, printed
    assert outputs.splitlines() == [
        f"version={version}",
        f"branch={ref}",
        f"sha={line.tip()}",
        f"pep440={pep440}",
    ]


def _wrong_ref(line: Repository) -> str:
    return "0.6.0-beta.1 is released from release/0.6"


def _tagged(line: Repository) -> str:
    line.tag("v0.6.0-beta.1", line.tip())
    return "v0.6.0-beta.1 exists already"


def _on_pypi(line: Repository) -> str:
    assert line.pypi is not None
    line.pypi["0.6.0b1"] = [("hmz-0.6.0b1.tar.gz", "0" * 64)]
    return "PyPI has hmz 0.6.0b1 already"


def _half_on_pypi(package: str) -> Any:
    def make(line: Repository) -> str:
        _on_pypi(line)
        line.pypi_package = package
        return f"PyPI has {package} 0.6.0b1 already"

    return make


def _pypi_silent(line: Repository) -> str:
    line.pypi_silent_on = "hmz-drivers"
    return "PyPI did not say which files of hmz-drivers"


def _pypi_empty(line: Repository) -> str:
    assert line.pypi is not None
    line.pypi["0.6.0b1"] = []
    return "PyPI has hmz 0.6.0b1 already"


def _pypi_down(line: Repository) -> str:
    line.pypi = None
    return "PyPI did not say"


def _pypi_broken(how: str) -> Any:
    def make(line: Repository) -> str:
        line.pypi_broken = how
        return "PyPI did not say"

    return make


def _github(fails: list[str], answers: dict[str, Any]) -> Any:
    def make(line: Repository) -> str:
        line.fails, line.answers = fails, answers
        return "GitHub did not say whether tags/v0.6.0-beta.1 exists"

    return make


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(_wrong_ref, id="dispatched on main, not its line"),
        pytest.param(_tagged, id="its tag exists"),
        pytest.param(_on_pypi, id="PyPI has it"),
        pytest.param(_pypi_empty, id="PyPI has it, with no file"),
        # `hmz` is uploaded last, so a release that failed half-way is told by the others.
        *(
            pytest.param(_half_on_pypi(package), id=f"PyPI has its {package}")
            for package in sorted(PACKAGES - {"hmz"})
        ),
        pytest.param(_pypi_silent, id="PyPI does not answer about one package"),
        pytest.param(_pypi_down, id="PyPI does not answer"),
        pytest.param(_pypi_broken("truncated"), id="PyPI's answer cut short"),
        pytest.param(_pypi_broken("transfer"), id="PyPI's transfer failing"),
        pytest.param(
            _github(["matching-refs/tags"], {}), id="the tag's lookup failing"
        ),
        pytest.param(
            _github([], {"matching-refs/tags": {}}),
            id="the tag's lookup saying nothing",
        ),
    ],
)
def test_a_release_the_rules_refuse_is_planned_no_further(
    line: Repository, make: Any
) -> None:
    line.branches.append("release/0.6")
    line.git("switch", "-q", "-c", "release/0.6", "main")
    names = make(line)
    ref = "main" if make is _wrong_ref else "release/0.6"

    status, printed, outputs = line.plan("0.6.0-beta.1", ref=ref)

    assert status != 0
    assert names in printed, printed
    assert outputs == ""


def test_every_package_is_one_of_a_release(line: Repository) -> None:
    status, printed, _ = line.run("packages")

    assert status == 0, printed
    assert sorted(printed.split()) == sorted(PACKAGES)


def test_pypi_lists_the_files_it_holds_of_a_version(line: Repository) -> None:
    assert line.pypi is not None
    line.pypi["0.5.0"] = [
        ("hmz-0.5.0.tar.gz", "b" * 64),
        ("hmz-0.5.0-py3-none-any.whl", "a" * 64),
    ]

    held = line.run("pypi", "0.5.0")
    none = line.run("pypi", "0.5.1")

    assert held[:2] == (
        0,
        f"{'a' * 64}  hmz-0.5.0-py3-none-any.whl\n{'b' * 64}  hmz-0.5.0.tar.gz\n",
    )
    assert none[:2] == (0, "")


@pytest.mark.parametrize(
    ("title", "valid"),
    [
        ("feat(core): add new mode", True),
        ("fix: handle edge case", True),
        ("refactor(ci)!: drop legacy flag", True),
        ("docs(maintainer): update ci guide", True),
        ("chore(deps): bump ruff", True),
        ("revert: undo previous change", True),
        ("Update README", False),
        ("feat:no space after colon", False),
        ("feature(core): unknown type", False),
        ("feat(): empty scope", False),
        ("fix(core): ", False),
    ],
)
def test_pr_title_checks_conventional_commits(
    line: Repository, title: str, valid: bool
) -> None:
    status, printed, _ = line.run("pr-title", title)

    assert (status == 0) == valid, printed


def test_notes_generates_user_facing_grouped_changelog(line: Repository) -> None:
    line.git("switch", "-q", "-c", "release/0.6", "main")
    line.commit("docs: internal doc tweak")
    line.commit("chore(ci): tidy workflow")
    line.commit("not a conventional commit")
    line.commit("feat(cli)!: remove legacy flag")
    line.commit("perf(daemon): speed up rpc")
    line.commit("revert(core): undo flaky change")
    line.commit("fix(web): repair theme toggle\n\nBREAKING CHANGE: config key renamed")

    status, printed, _ = line.run("notes", "0.6.0-beta.1", line.tip())

    assert status == 0, printed
    assert "### Breaking Changes" in printed
    assert "- **cli**: remove legacy flag (" in printed
    assert "- **web**: repair theme toggle (" in printed
    assert "### Features" in printed
    assert "- **core**: what 0.6 adds (" in printed
    assert "### Bug Fixes" in printed
    assert "- **core**: a fix (" in printed
    assert "### Performance" in printed
    assert "- **daemon**: speed up rpc (" in printed
    assert "### Reverts" in printed
    assert "- **core**: undo flaky change (" in printed
    assert "internal doc tweak" not in printed
    assert "tidy workflow" not in printed
    assert "not a conventional commit" not in printed
    assert (
        "**Full Changelog**: https://github.com/humanfia/humanize/compare/v0.5.0-beta.1...v0.6.0-beta.1"
        in printed
    )


def test_notes_falls_back_when_no_user_facing_commits(line: Repository) -> None:
    line.commit("docs(ci): refresh maintainer guide")
    line.commit("ci: adjust cache key")

    status, printed, _ = line.run("notes", "0.5.0", line.tip())

    assert status == 0, printed
    assert printed.startswith("No user-facing changes.\n")
    assert "compare/v0.5.0-beta.1...v0.5.0" in printed
