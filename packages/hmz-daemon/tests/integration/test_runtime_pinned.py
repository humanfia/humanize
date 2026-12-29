"""Which commit of a repository a rev names, as `pinned` checks it out, with a real git.

Each repository is one on this disk, reached by a `file://` URL as any remote is.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import TYPE_CHECKING, Any

import pytest

from hmz.flows import FlowNotFound
from hmz.runtime.flowing import verses
from hmz.runtime.flowing.loading import pinned

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


class Repository:
    """A repository each of whose refs is at a commit of its own."""

    def __init__(self, at: Path) -> None:
        self.url = at.as_uri()
        self._at = at
        at.mkdir()
        self.git("init", "-q", "--initial-branch=trunk")
        self.first = self._commits("first")

    def git(self, *said: str) -> str:
        who = ("-c", "user.name=t", "-c", "user.email=t@t.test")
        return subprocess.run(
            ["git", "-C", str(self._at), *who, "-c", "tag.gpgsign=false", *said],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _commits(self, message: str) -> str:
        """Makes one more commit, whose message tells it from one made in the same second."""
        self.git("commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", message)
        return self.git("rev-parse", "HEAD")

    def refers(self, name: str) -> str:
        """Makes a ref by its full name, at a commit no other ref is at."""
        self.git("checkout", "-q", "--detach", self.first)
        made = self._commits(name)
        self.git("update-ref", name, made)
        self.git("checkout", "-q", "trunk")
        return made

    def tags(self, name: str) -> str:
        """Makes an annotated tag, and answers the commit it is of."""
        made = self.refers(f"refs/heads/for-{name}")
        self.git("tag", "-a", "-m", "x", name, made)
        assert self.git("rev-parse", f"refs/tags/{name}") != made
        return made


@pytest.fixture
def repository(tmp_path: Path) -> Repository:
    return Repository(tmp_path / "flows")


def stands(repository: Repository, rev: str | None) -> str:
    """The commit a rev is checked out at, which is the one its directory is named by."""
    at = pinned(repository.url, rev)
    said = ["git", "-C", str(at), "rev-parse", "HEAD"]
    ran = subprocess.run(said, capture_output=True, text=True, check=True)
    assert ran.stdout.strip() == at.name
    return at.name


@pytest.mark.parametrize("other", ["feature/main", "zz/main"])
@pytest.mark.parametrize("other_first", [True, False])
@pytest.mark.parametrize("under", ["refs/heads", "refs/tags"])
def test_a_name_is_not_taken_for_the_end_of_another(
    repository: Repository, under: str, other: str, *, other_first: bool
) -> None:
    names = ["main", other]
    made = {
        name: repository.refers(f"{under}/{name}")
        for name in (reversed(names) if other_first else names)
    }
    assert {name: stands(repository, name) for name in names} == made


def test_a_branch_is_not_taken_for_the_end_of_an_annotated_tag(
    repository: Repository,
) -> None:
    main = repository.refers("refs/heads/main")
    release = repository.tags("release/main")
    assert stands(repository, "main") == main
    assert stands(repository, "release/main") == release


def test_a_name_that_is_only_the_end_of_another_is_none(
    repository: Repository,
) -> None:
    repository.refers("refs/heads/feature/main")
    with pytest.raises(FlowNotFound, match="could not be fetched"):
        pinned(repository.url, "main")


def test_the_default_branch_is_not_taken_for_a_branch_ending_in_head(
    repository: Repository,
) -> None:
    repository.refers("refs/heads/feature/HEAD")
    assert stands(repository, None) == repository.first
    assert stands(repository, "HEAD") == repository.first


@pytest.mark.parametrize("annotated", [True, False])
def test_a_branch_is_taken_before_a_tag_of_its_name(
    repository: Repository, *, annotated: bool
) -> None:
    tag = repository.tags("both") if annotated else repository.refers("refs/tags/both")
    branch = repository.refers("refs/heads/both")
    assert stands(repository, "both") == branch
    assert stands(repository, "tags/both") == tag
    assert stands(repository, "refs/tags/both") == tag
    assert stands(repository, "heads/both") == branch
    assert stands(repository, "refs/heads/both") == branch


@pytest.mark.parametrize("name", ["tags/both", "stash"])
def test_a_branch_is_taken_before_any_other_ref_of_its_name(
    repository: Repository, name: str
) -> None:
    branch = repository.refers(f"refs/heads/{name}")
    repository.refers(f"refs/{name}")
    assert stands(repository, name) == branch


def test_a_branch_and_a_tag_of_one_name_are_taken_as_a_flowverse_is_cloned(
    repository: Repository, tmp_path: Path
) -> None:
    repository.refers("refs/tags/both")
    repository.refers("refs/heads/both")
    clone = tmp_path / "clone"
    verses.clone(repository.url, clone, "both")
    assert stands(repository, "both") == verses.standing(clone)


def test_an_annotated_tag_is_the_commit_it_is_of_and_is_fetched_once(
    repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    commit = repository.tags("v1.0.0")
    assert stands(repository, "v1.0.0") == commit
    ran: Any = subprocess.run
    asked: list[str] = []

    def tells(said: list[str], **how: Any) -> subprocess.CompletedProcess[str]:
        asked.extend(said)
        return ran(said, **how)

    monkeypatch.setattr(subprocess, "run", tells)
    assert pinned(repository.url, "v1.0.0").name == commit
    assert "ls-remote" in asked
    assert "clone" not in asked


def test_a_commit_is_itself_in_full_and_in_short(repository: Repository) -> None:
    commit = repository.refers("refs/heads/main")
    repository.refers(f"refs/heads/feature/{commit[:12]}")
    assert stands(repository, commit) == commit
    assert stands(repository, commit[:12]) == commit


def test_a_branch_named_as_a_short_commit_is_the_branch(repository: Repository) -> None:
    commit = repository.refers("refs/heads/main")
    branch = repository.refers(f"refs/heads/{commit[:12]}")
    assert stands(repository, commit[:12]) == branch
