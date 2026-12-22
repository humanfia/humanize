"""The release rules, `.github/scripts/release-line.sh`, against a repository and a GitHub made up.

`plan` is publish.yml's first step on a dispatch: the version, the branch it goes on, its tag and
PyPI not having it yet, its notes, and on `release/X.Y` every commit since the line's previous
published release a fix, docs, test, ci or revert commit. `pr` is the check of a pull request into
a release branch: its title and every commit too, each also picked from `main` with
`git cherry-pick -x`. The repository is laid out as CI checks one out: `main` as `origin/main`,
the line's branch, and every tag. Stand-ins for `gh` and `curl` answer from a world each test makes
up: GitHub's releases and refs, and the files PyPI holds of each version.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("bash", "git", "jq")),
    reason="needs bash, git and jq",
)

#: The rules, in the repository `hmz/tests/` is in.
SCRIPT = Path(__file__).resolve().parents[2] / ".github/scripts/release-line.sh"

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

#: `curl -s -w '\\n%{http_code}' https://pypi.org/pypi/hmz/<version>/json`: PyPI's answer.
_CURL = """
import json, os, sys
world = json.load(open(os.environ["WORLD"]))
version = sys.argv[-1].split("/")[-2]
if world["pypi_broken"] == "transfer":
    print('{"urls": [', end="")
    sys.exit(18)
if world["pypi_broken"] == "truncated":
    print('{"urls": [\\n200', end="")
elif world["pypi"] is None:
    print("upstream unavailable\\n503", end="")
elif version in world["pypi"]:
    files = [{"filename": name, "digests": {"sha256": digest}}
             for name, digest in world["pypi"][version]]
    print(json.dumps({"urls": files}) + "\\n200", end="")
else:
    print("{}\\n404", end="")
"""


class Repository:
    """`main`: 0.5's alpha and first beta, a fix, a feature; and `release/0.5` cut at the beta."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.path = home / "clone"
        self.path.mkdir()
        (home / "bin").mkdir()
        for name, source in (("gh", _GH), ("curl", _CURL)):
            (home / "bin" / name).write_text(f"#!{sys.executable} -I\n{source}")
            (home / "bin" / name).chmod(0o755)
        #: The releases GitHub lists, as its API gives them.
        self.releases: list[dict[str, Any]] = []
        #: The branches GitHub has, beyond `main`.
        self.branches: list[str] = ["release/0.5"]
        #: The files PyPI holds of each version, as (name, sha256); None: PyPI does not answer.
        self.pypi: dict[str, list[tuple[str, str]]] | None = {}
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
        self.tag(
            "v0.5.0-alpha.1",
            self.commit("feat(core): 0.5's first part"),
            published=True,
        )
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

    def pick(self, commit: str) -> str:
        """`commit` picked onto the branch checked out with `git cherry-pick -x`; the pick's id."""
        self.git("cherry-pick", "-x", "--allow-empty", commit)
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
    ("message", "takes"),
    [
        ("fix(core): a fix", True),
        ("fix: a fix of no one package", True),
        ("docs(release): add the release notes of 0.5.0", True),
        ("test(core): hold the fix", True),
        ("ci: keep releasing", True),
        ('revert: "fix(core): a fix"', True),
        ("feat(core): a feature", False),
        ("refactor(core): move code", False),
        ("perf(core): be faster", False),
        ("style: format", False),
        ("build(deps): bump a dependency", False),
        ("chore(deps): bump a dependency", False),
        ("fix(core)!: drop a call", False),
        ("fix(core): drop a call\n\nBREAKING CHANGE: the call is gone", False),
        ('Revert "fix(core): a fix"', False),
        ("fixup! fix(core): a fix", False),
    ],
)
def test_a_version_on_its_line_carries_only_fixes_since_the_previous_release(
    line: Repository, message: str, takes: bool
) -> None:
    line.commit("fix(core): a fix taken before")
    odd = line.commit(message)

    status, printed, outputs = line.plan("0.5.0")

    assert "0.5.0 follows v0.5.0-beta.1," in printed, printed
    assert (status == 0) == takes, printed
    assert (odd in printed) != takes, printed
    assert bool(outputs) == takes, outputs


def test_the_previous_release_is_the_nearest_published_one_of_its_line(
    line: Repository,
) -> None:
    # 0.5.0, tagged without a message as releases up to 0.4.0 were; then, nearer, a release of
    # another line, 0.50, which only starts with this one's name, a candidate whose run failed,
    # which GitHub lists only as an answer that does not say it is no draft, and a beta of a
    # patch, which is no release; and the version itself, published already, as when its run
    # is dispatched again by mistake.
    line.tag(
        "v0.5.0",
        line.commit("feat(core): before 0.5.0"),
        published=True,
        annotated=False,
    )
    line.tag("v0.50.0", line.commit("fix(core): after 0.5.0"), published=True)
    refused = line.commit("feat(core): taken by mistake")
    line.tag("v0.5.1-rc.1", refused)
    line.releases.append({"tag_name": "v0.5.1-rc.1"})
    line.tag("v0.5.1-beta.1", line.commit("fix(core): one more"), published=True)
    line.releases.append({"tag_name": "v0.5.1", "draft": False})
    line.commit("fix(core): a fix")

    patch = line.plan("0.5.1")
    stray = line.plan("0.6.1", ref="release/0.6")

    assert "0.5.1 follows v0.5.0," in patch[1], patch[1]
    assert patch[0] != 0
    assert f"{refused} is not a fix" in patch[1], patch[1]
    assert stray[0] != 0
    assert "0.6.1 follows no published release of 0.6" in stray[1], stray[1]


def test_no_alpha_is_a_previous_release(line: Repository) -> None:
    # The first beta's run failed before GitHub published it: only the alpha before it was.
    line.releases.remove({"tag_name": "v0.5.0-beta.1", "draft": False})
    line.pick(line.fix)

    status, printed, _ = line.plan("0.5.0-beta.2")

    assert status != 0
    assert "0.5.0-beta.2 follows no published release of 0.5" in printed, printed


@pytest.mark.parametrize(
    ("version", "cut", "branch"),
    [
        ("0.6.0-alpha.1", True, "main"),
        ("0.6.0-alpha.12", False, "main"),
        ("0.6.0-beta.1", False, "main"),
        ("0.6.0-beta.2", False, "main"),
        ("0.6.0-beta.2", True, "release/0.6"),
        ("0.6.0-beta.1", True, "release/0.6"),
        ("0.6.0-rc.1", False, "release/0.6"),
        ("0.6.0", True, "release/0.6"),
        ("0.6.2", True, "release/0.6"),
        ("0.6.2-rc.1", True, "release/0.6"),
    ],
)
def test_a_beta_goes_on_main_until_its_line_is_cut_and_every_later_version_on_the_line(
    line: Repository, version: str, cut: bool, branch: str
) -> None:
    if cut:
        line.branches.append("release/0.6")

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
        "0.6.0-beta.0",
        "0.6.2-alpha.1",
        "0.6.2-beta.1",
    ],
)
def test_no_other_version_is_released(line: Repository, version: str) -> None:
    status, printed, _ = line.run("branch", version)

    assert status != 0
    assert f"{version} is no release version" in printed, printed


def test_a_release_on_main_is_planned_with_what_the_jobs_after_need(
    line: Repository,
) -> None:
    line.git("switch", "-q", "main")

    status, printed, outputs = line.plan("0.6.0-alpha.1", ref="main")

    assert status == 0, printed
    assert outputs.splitlines() == [
        "version=0.6.0-alpha.1",
        "branch=main",
        f"sha={line.tip()}",
        "pep440=0.6.0a1",
    ]


def _wrong_ref(line: Repository) -> str:
    line.branches.append("release/0.6")
    return "0.6.0-rc.1 is released from release/0.6"


def _tagged(line: Repository) -> str:
    line.tag("v0.6.0-rc.1", line.tip())
    return "v0.6.0-rc.1 exists already"


def _on_pypi(line: Repository) -> str:
    assert line.pypi is not None
    line.pypi["0.6.0rc1"] = [("hmz-0.6.0rc1.tar.gz", "0" * 64)]
    return "PyPI has hmz 0.6.0rc1 already"


def _pypi_empty(line: Repository) -> str:
    assert line.pypi is not None
    line.pypi["0.6.0rc1"] = []
    return "PyPI has hmz 0.6.0rc1 already"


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
        return "GitHub did not say whether tags/v0.6.0-rc.1 exists"

    return make


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(_wrong_ref, id="dispatched on main, not its line"),
        pytest.param(_tagged, id="its tag exists"),
        pytest.param(_on_pypi, id="PyPI has it"),
        pytest.param(_pypi_empty, id="PyPI has it, with no file"),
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
    line.git("switch", "-q", "-c", "release/0.6", line.beta)
    line.tag("v0.6.0-beta.1", line.beta, published=True)
    names = make(line)
    ref = "main" if make is _wrong_ref else "release/0.6"

    status, printed, outputs = line.plan("0.6.0-rc.1", ref=ref)

    assert status != 0
    assert names in printed, printed
    assert outputs == ""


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


def test_a_pull_request_into_a_line_takes_only_fixes_picked_from_main(
    line: Repository,
) -> None:
    base = line.tip()
    picked = line.pick(line.fix)
    unpicked = line.commit("fix(core): a fix made on the line")
    line.git("switch", "-q", "-c", "topic", line.beta)
    elsewhere = line.commit("fix(core): a fix not on main")
    # main's fix picked onto a branch first: its own last line names that branch's commit.
    relayed = line.pick(line.fix)
    line.git("switch", "-q", "release/0.5")
    off_main = line.pick(elsewhere)
    via_branch = line.pick(relayed)
    # main's feature, picked and given a fix's subject.
    retitled = line.commit(
        f"fix(core): what 0.6 adds\n\n(cherry picked from commit {line.feature})"
    )

    good = line.run("pr", base, picked, "fix(core): a fix")
    titled = line.run("pr", base, picked, "feat(core): a feature")
    bad = line.run("pr", base, retitled, "fix(core): fixes")
    # A head the clone does not hold has no commits git can list: that never passes.
    unread = line.run("pr", base, "f" * 40, "fix(core): a fix")

    assert good[0] == 0, good[1]
    assert titled[0] != 0
    assert "The title is not" in titled[1], titled[1]
    assert bad[0] != 0
    assert picked not in bad[1], bad[1]
    assert f"{unpicked} is not picked from a commit on main" in bad[1], bad[1]
    assert f"{off_main} is not picked from a commit on main" in bad[1], bad[1]
    assert f"{via_branch} is not picked from a commit on main" in bad[1], bad[1]
    assert f"{retitled} is picked from {line.feature}, which is not a fix" in bad[1], (
        bad[1]
    )
    assert unread[0] != 0
    assert "Every rule" not in unread[1], unread[1]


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
    line.git("switch", "-q", "main")
    line.commit("docs: internal doc tweak")
    line.commit("chore(ci): tidy workflow")
    line.commit("not a conventional commit")
    line.commit("feat(cli)!: remove legacy flag")
    line.commit("perf(daemon): speed up rpc")
    line.commit("revert(core): undo flaky change")
    line.commit("fix(web): repair theme toggle\n\nBREAKING CHANGE: config key renamed")

    status, printed, _ = line.run("notes", "0.6.0-alpha.1", line.tip())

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
        "**Full Changelog**: https://github.com/humanfia/humanize/compare/v0.5.0-beta.1...v0.6.0-alpha.1"
        in printed
    )


def test_notes_falls_back_when_no_user_facing_commits(line: Repository) -> None:
    line.commit("docs(ci): refresh maintainer guide")
    line.commit("ci: adjust cache key")

    status, printed, _ = line.run("notes", "0.5.0", line.tip())

    assert status == 0, printed
    assert printed.startswith("No user-facing changes.\n")
    assert "compare/v0.5.0-beta.1...v0.5.0" in printed
