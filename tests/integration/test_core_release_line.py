"""The release rules, `.github/scripts/release-line.sh`, against a repository and a GitHub made up.

`plan` is publish.yml's first step on a dispatch: from a line (`X.Y`) and a stage (`alpha`, `beta`
or `release`) it tells the version, or on `main` the branch that goes from, which `send` has it
released from; or refuses them: a line that follows no other, or a stage out of order. `pr-title`
validates Conventional Commit pull request titles, and `notes` generates user-facing Markdown notes
from Conventional Commits since the previous published release. Stand-ins for `gh` and `curl`
answer from a world each test makes up: GitHub's releases and refs, and the files PyPI holds of
each version.
"""

from __future__ import annotations

import json
import os
import random
import re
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
if sys.argv[1] == "workflow" or "-f" in sys.argv:
    if any(failing in " ".join(sys.argv) for failing in world["fails"]):
        sys.exit("gh: Unexpected inputs provided (HTTP 422)")
    print(json.dumps(sys.argv[1:]), file=open(os.environ["WORLD"] + ".sent", "a"))
    sys.exit()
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

#: `curl -s -w '\\n%{http_code}' [-H ...] URL`: PyPI's answer, of
#: `https://pypi.org/simple/<package>/`, which lists its versions, and of
#: `https://pypi.org/pypi/<package>/<version>/json`, its files of one.
_CURL = """
import json, os, sys
world = json.load(open(os.environ["WORLD"]))
parts = sys.argv[-1].split("/")
index = parts[3] == "simple"
package, version = parts[4], parts[5]
if world["pypi_broken"] == "transfer":
    print('{"urls": [', end="")
    sys.exit(18)
if world["pypi_broken"] == "truncated":
    print('{"urls": [\\n200', end="")
elif world["pypi"] is None or package == world["pypi_silent_on"]:
    print("upstream unavailable\\n503", end="")
elif index and "Accept: application/vnd.pypi.simple.v1+json" not in sys.argv:
    print("<!DOCTYPE html>\\n200", end="")
elif index and world["pypi"] and package == world["pypi_package"]:
    listed = [one for one in world["pypi"] if one not in world["pypi_unlisted"]]
    print(json.dumps({"versions": listed}) + "\\n200", end="")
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
            (home / "bin" / name).write_text(f"#!{sys.executable} -IS\n{source}")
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
        #: The versions of those that PyPI's list of them leaves out, as before it has caught up.
        self.pypi_unlisted: list[str] = []
        #: The tags GitHub has that the clone does not.
        self.unfetched: list[str] = []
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
        refs += [f"refs/tags/{name}" for name in self.unfetched]
        world.write_text(
            json.dumps(
                {
                    "releases": self.releases,
                    "refs": refs,
                    "pypi": self.pypi,
                    "pypi_broken": self.pypi_broken,
                    "pypi_package": self.pypi_package,
                    "pypi_unlisted": self.pypi_unlisted,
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
                "GITHUB_SERVER_URL": "https://github.com",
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

    def plan(self, line: str, stage: str, ref: str = "") -> tuple[int, str, str]:
        """`plan` for `stage` of `line`, dispatched on `ref` (by default where it goes from)."""
        ref = ref or ("main" if stage == "alpha" else f"release/{line}")
        return self.run("plan", line, stage, ref=f"refs/heads/{ref}", sha=self.tip())

    def planned(self, line: str, stage: str, ref: str = "") -> str:
        """The version `plan` gives, which is to be one."""
        status, printed, outputs = self.plan(line, stage, ref)
        assert status == 0, printed
        return outputs.splitlines()[0].removeprefix("version=")

    def released(self, *versions: str) -> None:
        """Each of `versions` tagged, on a commit of its own, and then one that is in none."""
        for version in versions:
            self.tag(f"v{version}", self.commit(f"fix: what {version} has"))
        self.commit("fix: what no release has")

    def send(self, branch: str, cut: str) -> tuple[int, str, list[list[str]]]:
        """`send` of 0.6's beta to `branch`: status, output, and what `gh` was had to do."""
        sent = self.home / "world.json.sent"
        sent.write_text("")
        status, printed, _ = self.run(
            "send", "0.6", "beta", branch, cut, ref="refs/heads/main", sha=self.tip()
        )
        return (
            status,
            printed,
            [json.loads(one) for one in sent.read_text().splitlines()],
        )

    def tip(self) -> str:
        """The commit checked out."""
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def line(tmp_path: Path) -> Repository:
    """The repository, `release/0.5` checked out at its first beta."""
    return Repository(tmp_path)


@pytest.mark.parametrize(
    ("before", "asked", "stage", "version", "pep440"),
    [
        # The next number of the stage the line is at.
        (["0.6.0-alpha.1"], "0.6", "alpha", "0.6.0-alpha.2", "0.6.0a2"),
        (["0.6.0-beta.1"], "0.6", "beta", "0.6.0-beta.2", "0.6.0b2"),
        (["0.6.0"], "0.6", "release", "0.6.1", "0.6.1"),
        # By number, not by letter, and after the newest where one is left out.
        (
            ["0.6.0-alpha.9", "0.6.0-alpha.10"],
            "0.6",
            "alpha",
            "0.6.0-alpha.11",
            "0.6.0a11",
        ),
        (["0.6.9", "0.6.10"], "0.6", "release", "0.6.11", "0.6.11"),
        (["0.6.0-beta.3"], "0.6", "beta", "0.6.0-beta.4", "0.6.0b4"),
        # On to a later stage, one left out or not.
        (["0.6.0-alpha.4"], "0.6", "beta", "0.6.0-beta.1", "0.6.0b1"),
        (["0.6.0-beta.4"], "0.6", "release", "0.6.0", "0.6.0"),
        # A new line, from its first alpha or beta: the next minor, or the next major.
        ([], "0.6", "alpha", "0.6.0-alpha.1", "0.6.0a1"),
        ([], "0.6", "beta", "0.6.0-beta.1", "0.6.0b1"),
        ([], "1.0", "alpha", "1.0.0-alpha.1", "1.0.0a1"),
        # Lines go on side by side, each by its own numbers.
        (["0.6.0-alpha.3"], "0.5", "beta", "0.5.0-beta.2", "0.5.0b2"),
        (["0.6.0-alpha.3"], "0.7", "alpha", "0.7.0-alpha.1", "0.7.0a1"),
        (["0.6.0", "0.7.0-beta.1"], "0.6", "release", "0.6.1", "0.6.1"),
        (["1.0.0-alpha.1"], "0.6", "alpha", "0.6.0-alpha.1", "0.6.0a1"),
        # One line's numbers are not another's that starts the same.
        (["0.6.0", "0.60.0"], "0.6", "release", "0.6.1", "0.6.1"),
    ],
)
def test_the_version_follows_from_the_line_and_the_stage(
    line: Repository,
    before: list[str],
    asked: str,
    stage: str,
    version: str,
    pep440: str,
) -> None:
    line.released(*before)

    status, printed, outputs = line.plan(asked, stage)

    assert status == 0, printed
    assert version in printed
    assert outputs.splitlines() == [
        f"version={version}",
        f"sha={line.tip()}",
        f"pep440={pep440}",
    ]


@pytest.mark.parametrize(
    ("before", "asked", "stage", "says"),
    [
        ([], "0.7", "alpha", "0.7 follows no line"),
        ([], "2.0", "alpha", "2.0 follows no line"),
        ([], "1.1", "alpha", "1.1 follows no line"),
        ([], "0.4", "release", "0.4 follows no line"),
        ([], "0.0", "alpha", "0.0 follows no line"),
        ([], "0.5", "alpha", "0.5 is at beta already"),
        (["0.6.0-alpha.1", "0.6.0"], "0.6", "alpha", "0.6 is at release already"),
        (["0.6.0"], "0.6", "beta", "0.6 is at release already"),
        # Nothing is stable that was no beta, though it need not have been an alpha.
        ([], "0.6", "release", "0.6 has had no beta"),
        (["0.6.0-alpha.4"], "0.6", "release", "0.6 has had no beta"),
        *(
            ([], asked, "alpha", f"{asked} is no line")
            for asked in (
                "next",
                "6",
                "v0.6",
                "06.0",
                "0.06",
                "0.6.0",
                "0.6.0-alpha.1",
                "",
            )
        ),
        *(([], "0.6", stage, f"{stage} is no stage") for stage in ("rc", "Alpha", "")),
    ],
)
def test_a_line_or_a_stage_out_of_order_is_refused(
    line: Repository, before: list[str], asked: str, stage: str, says: str
) -> None:
    line.released(*before)

    status, printed, outputs = line.plan(asked, stage)

    assert status != 0
    assert says in printed, printed
    assert outputs == ""


@pytest.mark.parametrize(
    ("before", "branches", "stage", "branch", "cut"),
    [
        ([], [], "beta", "release/0.6", "true"),
        (["0.6.0-alpha.1"], [], "beta", "release/0.6", "true"),
        # Cut by hand, or by a run that got no further.
        ([], ["release/0.6"], "beta", "release/0.6", "false"),
        (["0.6.0-beta.1"], ["release/0.6"], "beta", "release/0.6", "false"),
        (["0.6.0-beta.1"], ["release/0.6"], "release", "release/0.6", "false"),
        (["0.6.0"], ["release/0.6"], "release", "release/0.6", "false"),
    ],
)
def test_what_goes_from_a_release_branch_is_sent_there_from_main(
    line: Repository,
    before: list[str],
    branches: list[str],
    stage: str,
    branch: str,
    cut: str,
) -> None:
    line.released(*before)
    line.branches = branches

    status, printed, outputs = line.plan("0.6", stage, "main")

    assert status == 0, printed
    assert branch in printed
    # No version: what a run is given one of, it builds.
    assert outputs.splitlines() == [f"branch={branch}", f"cut={cut}"]


def test_an_alpha_goes_from_main_whatever_branch_its_line_has(line: Repository) -> None:
    line.branches.append("release/0.6")

    assert line.planned("0.6", "alpha", "main") == "0.6.0-alpha.1"


@pytest.mark.parametrize(
    ("stage", "ref"),
    [
        ("alpha", "release/0.6"),
        ("beta", "release/0.5"),
        ("beta", "fix/something"),
        ("alpha", "fix/something"),
    ],
)
def test_no_other_branch_releases_or_sends(
    line: Repository, stage: str, ref: str
) -> None:
    status, printed, outputs = line.plan("0.6", stage, ref)

    assert status != 0
    assert "dispatch it on main" in printed, printed
    assert outputs == ""


@pytest.mark.parametrize("stage", ["beta", "release"])
def test_only_the_first_beta_cuts_a_branch(line: Repository, stage: str) -> None:
    """Of a line that is past it, `main` has gone on."""
    line.released("0.6.0-beta.1")

    status, printed, outputs = line.plan("0.6", stage, "main")

    assert status != 0
    assert "there is no release/0.6" in printed, printed
    assert outputs == ""


def test_a_branch_github_does_not_say_of_is_not_cut(line: Repository) -> None:
    line.fails = ["matching-refs/heads"]

    status, printed, outputs = line.plan("0.6", "beta", "main")

    assert status != 0
    assert "GitHub did not say whether heads/release/0.6 exists" in printed
    assert outputs == ""


@pytest.mark.parametrize(
    ("branches", "cut", "cuts"),
    [
        ([], "true", True),
        # As where the run is rerun that cut it, and failed after.
        (["release/0.6"], "true", False),
        (["release/0.6"], "false", False),
    ],
)
def test_a_release_is_sent_once_its_branch_is_there(
    line: Repository, branches: list[str], cut: str, *, cuts: bool
) -> None:
    line.branches = branches

    status, printed, sent = line.send("release/0.6", cut)

    assert status == 0, printed
    if cuts:
        made = sent.pop(0)
        assert made[1] == "repos/humanfia/humanize/git/refs"
        assert {"ref=refs/heads/release/0.6", f"sha={line.tip()}"} <= set(made)
    (command,) = sent
    assert command[:3] == ["workflow", "run", "publish.yml"]
    assert command[command.index("--ref") + 1] == "release/0.6"
    assert {"version=0.6", "stage=beta"} <= set(command)


def test_nothing_is_sent_that_the_branch_does_not_take(line: Repository) -> None:
    """As where its publish.yml asks for a whole version still."""
    line.branches = ["release/0.6"]
    line.fails = ["publish.yml"]

    status, printed, sent = line.send("release/0.6", "false")

    assert status != 0
    assert "Unexpected inputs" in printed
    assert sent == []


def test_a_branch_nothing_was_released_from_is_no_line(line: Repository) -> None:
    line.branches.append("release/0.6")

    status, printed, _ = line.plan("0.7", "alpha", "main")

    assert status != 0
    assert "0.7 follows no line" in printed


@pytest.mark.parametrize("package", sorted(PACKAGES))
def test_a_number_only_pypi_has_is_taken(line: Repository, package: str) -> None:
    """As after a release that failed half-way, which has no tag."""
    line.pypi, line.pypi_package = {"0.6.0a1": [], "0.6.0a2": []}, package
    line.commit("fix: what no release has")

    assert line.planned("0.6", "alpha") == "0.6.0-alpha.3"
    assert line.planned("0.6", "beta") == "0.6.0-beta.1"
    assert line.planned("0.7", "alpha") == "0.7.0-alpha.1"


def test_a_commit_is_released_once_at_a_stage(line: Repository) -> None:
    """As where a run that ended well is run again from its start."""
    line.tag("v0.6.0-alpha.1", line.commit("feat: what 0.6 adds"))

    status, printed, outputs = line.plan("0.6", "alpha")

    assert status != 0
    assert "is v0.6.0-alpha.1 already" in printed, printed
    assert outputs == ""
    # The same commit goes on to the next stage, and to another line.
    assert line.planned("0.6", "beta") == "0.6.0-beta.1"
    assert line.planned("0.7", "alpha") == "0.7.0-alpha.1"


def test_any_order_of_releases_keeps_each_line_going_forward(line: Repository) -> None:
    """Whatever is asked next: a version is new, and is the one its line is to have, or refused."""
    chosen = random.Random(0)  # noqa: S311 -- the same releases on every run
    stages = ["alpha", "beta", "release"]
    held: dict[tuple[int, int], list[tuple[int, int]]] = {(0, 5): [(1, 1)]}
    seen = {"0.5.0-beta.1"}
    for _ in range(40):
        major, minor = chosen.choice([0, 0, 0, 1]), chosen.randrange(9)
        if major:
            minor %= 3
        stage = chosen.randrange(3)
        line.commit("fix: something")
        status, printed, outputs = line.plan(f"{major}.{minor}", stages[stage])
        own = held.get((major, minor), [])
        follows = (
            (major, minor - 1) in held
            if minor
            else any(one == major - 1 for one, _ in held)
        )
        unready = stage == 2 and not any(at > 0 for at, _ in own)
        if not (own or follows) or unready or any(at > stage for at, _ in own):
            assert status != 0, printed
            continue
        assert status == 0, printed
        numbers = [number for at, number in own if at == stage]
        first = 0 if stage == 2 else 1
        number = max(numbers) + 1 if numbers else first
        version = f"{major}.{minor}." + (
            str(number) if stage == 2 else f"0-{stages[stage]}.{number}"
        )
        assert outputs.splitlines()[0] == f"version={version}"
        assert version not in seen
        seen.add(version)
        held.setdefault((major, minor), []).append((stage, number))
        # Some leave a tag; some failed half-way, and only PyPI has them.
        if chosen.random() < 0.7:
            line.tag(f"v{version}", line.tip())
        else:
            assert line.pypi is not None
            pep440 = re.sub(r"-(a|b)[a-z]*\.", r"\1", version)
            line.pypi[pep440] = []
    assert len(seen) > 10


def _tagged(line: Repository) -> str:
    line.unfetched.append("v0.6.0-beta.1")
    return "v0.6.0-beta.1 exists already"


def _unlisted(package: str) -> Any:
    def make(line: Repository) -> str:
        line.pypi, line.pypi_package = {"0.6.0b1": []}, package
        line.pypi_unlisted = ["0.6.0b1"]
        return f"PyPI has {package} 0.6.0b1 already"

    return make


def _pypi_silent(line: Repository) -> str:
    line.pypi_silent_on = "hmz-drivers"
    return "PyPI did not say which versions of hmz-drivers"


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
        pytest.param(_tagged, id="GitHub has its tag, and the clone does not"),
        *(
            pytest.param(
                _unlisted(package), id=f"PyPI has its {package}, not listed yet"
            )
            for package in sorted(PACKAGES)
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
def test_nothing_is_planned_where_the_version_may_be_taken(
    line: Repository, make: Any
) -> None:
    names = make(line)

    status, printed, outputs = line.plan("0.6", "beta")

    assert status != 0
    assert names in printed, printed
    assert outputs == ""


def test_every_package_is_one_of_a_release(line: Repository) -> None:
    status, printed, _ = line.run("packages")

    assert status == 0, printed
    assert sorted(printed.split()) == sorted(PACKAGES)


@pytest.mark.parametrize(
    "version",
    ["next", "0.6", "v0.6.0", "06.0.0", "0.6.0-rc.1", "0.6.0-alpha.0", "0.6.2-beta.1"],
)
def test_no_other_version_is_one_of_a_release(line: Repository, version: str) -> None:
    for asked in ("pypi", "notes"):
        status, printed, _ = line.run(asked, version, *["HEAD"] * (asked == "notes"))

        assert status != 0
        assert f"{version} is no release version" in printed, printed


def test_pypi_lists_the_files_it_holds_of_a_version(line: Repository) -> None:
    assert line.pypi is not None
    line.pypi["0.5.0"] = [
        ("hmz-0.5.0.tar.gz", "b" * 64),
        ("hmz-0.5.0-py3-none-any.whl", "a" * 64),
    ]

    held = line.run("pypi", "0.5.0")
    none = line.run("pypi", "0.5.1")
    line.pypi["0.6.0a2"] = [("hmz-0.6.0a2.tar.gz", "c" * 64)]
    alpha = line.run("pypi", "0.6.0-alpha.2")

    assert held[:2] == (
        0,
        f"{'a' * 64}  hmz-0.5.0-py3-none-any.whl\n{'b' * 64}  hmz-0.5.0.tar.gz\n",
    )
    assert none[:2] == (0, "")
    assert alpha[:2] == (0, f"{'c' * 64}  hmz-0.6.0a2.tar.gz\n")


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


@pytest.mark.parametrize(
    ("version", "since"),
    [
        ("0.6.0-alpha.2", "0.6.0-alpha.1"),
        ("0.6.0-beta.1", "0.6.0-alpha.1"),
        ("0.6.0", "0.6.0-alpha.1"),
        # A line's first is since the release before it, of whichever line.
        ("0.8.0-alpha.1", "0.7.0-alpha.1"),
    ],
)
def test_notes_are_since_the_release_before_it_of_its_line(
    line: Repository, version: str, since: str
) -> None:
    line.git("switch", "-q", "main")
    line.tag("v0.6.0-alpha.1", line.commit("feat: first"), published=True)
    line.tag("v0.7.0-alpha.1", line.commit("feat: second"), published=True)
    line.commit("feat: third")

    status, printed, _ = line.run("notes", version, line.tip())

    assert status == 0, printed
    assert f"compare/v{since}...v{version}" in printed
    assert "- first (" not in printed
    assert "- third (" in printed
