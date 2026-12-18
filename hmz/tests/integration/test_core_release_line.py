"""What a release line takes, `.github/scripts/release-line.sh`, in a repository made up here.

`tag` is publish.yml's gate for a version that goes on `release/X.Y`: every commit since the
line's previous published release must be a fix, docs, test, ci or revert commit. `pr` is the
check of a pull request into a release branch: its title and every commit too, each also picked
from `main` with `git cherry-pick -x`. The repository is laid out as CI checks one out: `main` as
`origin/main`, the line's branch, and every tag, the pushed one among them. A stand-in for `gh`
lists the releases GitHub has published, through the check's own `--jq`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("bash", "git", "jq")),
    reason="needs bash, git and jq",
)

#: The check, in the repository `hmz/tests/` is in.
SCRIPT = Path(__file__).resolve().parents[3] / ".github/scripts/release-line.sh"

#: `gh api --paginate PATH --jq PROGRAM`, answered from the releases in $RELEASES.
_STAND_IN = """#!/usr/bin/env bash
while (($#)); do
  if [[ $1 == --jq ]]; then program=$2; shift; fi
  shift
done
exec jq -r "$program" "$RELEASES"
"""


class Repository:
    """`main`: 0.5's alpha and first beta, a fix, a feature; and `release/0.5` cut at the beta."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.path = home / "clone"
        self.path.mkdir()
        (home / "bin").mkdir()
        (home / "bin/gh").write_text(_STAND_IN)
        (home / "bin/gh").chmod(0o755)
        #: The releases GitHub lists, as its API gives them.
        self.releases: list[dict[str, object]] = []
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

    def check(self, *args: str, tag: str = "", sha: str = "") -> tuple[int, str]:
        """Runs the check with `args`, for the tag `tag` on `sha`; its status and its output."""
        releases = self.home / "releases.json"
        releases.write_text(json.dumps(self.releases))
        done = subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=self.path,
            env={
                **self.env,
                "GH_TOKEN": "stand-in",
                "GITHUB_REPOSITORY": "humanfia/humanize",
                "GITHUB_REF_NAME": tag,
                "GITHUB_SHA": sha,
                "RELEASES": str(releases),
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return done.returncode, done.stdout + done.stderr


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
    tip = line.commit("docs(release): add the release notes of 0.5.0")
    # CI fetches every tag, the pushed one among them, which GitHub has not published yet.
    line.tag("v0.5.0", tip)

    status, printed = line.check("tag", tag="v0.5.0", sha=tip)

    assert "v0.5.0 follows v0.5.0-beta.1," in printed, printed
    assert (status == 0) == takes, printed
    assert (odd in printed) != takes, printed


def test_the_previous_release_is_the_nearest_published_one_of_its_line(
    line: Repository,
) -> None:
    # 0.5.0, tagged without a message as releases up to 0.4.0 were; then, nearer, a release of
    # another line, 0.50, which only starts with this one's name, and a candidate the gate
    # refused, which GitHub lists only as an answer that does not say it is no draft; and the
    # pushed tag, published already, as when its gate runs again.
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
    tip = line.commit("fix(core): a fix")
    line.tag("v0.5.1", tip, published=True)

    patch = line.check("tag", tag="v0.5.1", sha=tip)
    stray = line.check("tag", tag="v0.6.1", sha=tip)

    assert "v0.5.1 follows v0.5.0," in patch[1], patch[1]
    assert patch[0] != 0
    assert f"{refused} is not a fix" in patch[1], patch[1]
    assert stray[0] != 0
    assert "v0.6.1 follows no published release of 0.6" in stray[1], stray[1]


def test_no_alpha_is_a_previous_release(line: Repository) -> None:
    # The first beta's run failed before GitHub published it: only the alpha before it was.
    line.releases.remove({"tag_name": "v0.5.0-beta.1", "draft": False})
    tip = line.pick(line.fix)
    line.tag("v0.5.0-beta.2", tip)

    status, printed = line.check("tag", tag="v0.5.0-beta.2", sha=tip)

    assert status != 0
    assert "v0.5.0-beta.2 follows no published release of 0.5" in printed, printed


def test_a_pull_request_into_a_line_takes_only_fixes_picked_from_main(
    line: Repository,
) -> None:
    base = line.git("rev-parse", "HEAD")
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

    good = line.check("pr", base, picked, "fix(core): a fix")
    titled = line.check("pr", base, picked, "feat(core): a feature")
    bad = line.check("pr", base, retitled, "fix(core): fixes")
    # A head the clone does not hold has no commits git can list: that never passes.
    unread = line.check("pr", base, "f" * 40, "fix(core): a fix")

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
    assert "Every commit" not in unread[1], unread[1]
