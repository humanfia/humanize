"""Which commit of a repository a rev names, with a real git.

As `pinned` checks it out, and as a flowverse added at it is fetched.

Each repository is one on this disk, reached by a `file://` URL as any remote is.
"""

from __future__ import annotations

import shutil
import subprocess
import traceback
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.flows import FlowNotFound
from hmz.runtime.flowing import skills, verses
from hmz.runtime.flowing.loading import pinned

if TYPE_CHECKING:
    from collections.abc import Callable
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

    def is_a_flowverse(self) -> None:
        """Has every ref made from here on hold what a flowverse is known by."""
        said = 'format = "0"\ntype = "flowverse"\nname = "Theirs"\nflows = "."\n'
        (self._at / "hmz.toml").write_text(said)
        self.git("add", "hmz.toml")
        self.first = self._commits("flowverse")

    def refers(self, name: str) -> str:
        """Makes a ref by its full name, at a commit no other ref is at."""
        self.git("checkout", "-q", "--detach", self.first)
        made = self._commits(name)
        self.git("update-ref", name, made)
        self.git("checkout", "-q", "trunk")
        return made

    def packs(self, name: bytes) -> str:
        """Makes a ref whose name no file here need be able to have."""
        made = self.refers("refs/heads/packed")
        with (self._at / ".git" / "packed-refs").open("ab") as packed:
            packed.write(made.encode() + b" " + name + b"\n")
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


def test_a_branch_a_clone_on_this_machine_keeps_of_its_remote_is_that_one(
    repository: Repository,
) -> None:
    main = repository.refers("refs/heads/main")
    repository.git("update-ref", "refs/remotes/origin/main", repository.first)
    assert stands(repository, "origin/main") == repository.first
    assert stands(repository, "main") == main


@pytest.mark.parametrize("under", ["refs/heads", "refs/tags"])
def test_a_branch_or_a_tag_is_taken_before_what_is_kept_of_a_remote(
    repository: Repository, under: str
) -> None:
    repository.git("update-ref", "refs/remotes/origin/main", repository.first)
    made = repository.refers(f"{under}/origin/main")
    assert stands(repository, "origin/main") == made


@pytest.mark.parametrize(
    "rev",
    [
        "origin/main",
        "origin",
        "remotes/origin/main",
        "refs/remotes/origin/main",
        "main~0",
        "trunk~0",
        "HEAD^0",
        "@",
        ":/first",
        "v1-0-g{commit}",
        "v2^{{}}",
        "refs/tags/v2^{{}}",
    ],
)
def test_what_only_a_clone_would_make_something_of_is_none(
    repository: Repository, rev: str
) -> None:
    commit = repository.refers("refs/heads/main")
    repository.tags("v2")
    with pytest.raises(FlowNotFound, match="there is no such ref"):
        pinned(repository.url, rev.format(commit=commit[:12]))


def test_a_name_is_read_whole_whatever_git_lets_it_hold(repository: Repository) -> None:
    main = repository.refers("refs/heads/main")
    parted = repository.refers("refs/heads/main\u2028x/main")
    ends = repository.refers("refs/heads/ends\u2028")
    repository.packs(b"refs/heads/\xff/main")
    assert stands(repository, "main") == main
    assert stands(repository, "main\u2028x/main") == parted
    assert stands(repository, "ends\u2028") == ends


def test_a_tag_is_listed_whole_whatever_git_lets_it_hold(
    repository: Repository,
) -> None:
    release = repository.refers("refs/tags/v1.0.0")
    parted = repository.refers("refs/tags/v1.0.0\u2028x")
    packed = repository.packs(b"refs/tags/\xff")
    assert verses.tags(repository.url) == [
        ("v1.0.0", release),
        ("v1.0.0\u2028x", parted),
        ("\ufffd", packed),
    ]


@pytest.fixture
def flowverse(repository: Repository) -> Repository:
    repository.is_a_flowverse()
    return repository


def fetched(name: str) -> str:
    """The commit a flowverse is at once it is fetched again."""
    return verses.standing(verses.fetch(name).at)


def test_a_flowverse_is_fetched_again_at_the_branch_it_was_added_at(
    flowverse: Repository,
) -> None:
    for name in ("both", "tags/x"):
        flowverse.refers(f"refs/tags/{name.removeprefix('tags/')}")
        branch = flowverse.refers(f"refs/heads/{name}")
        verse = name.replace("/", "-")
        added = verses.add(f"git+{flowverse.url}@{name}", verse)
        assert verses.standing(added.at) == branch
        assert fetched(verse) == branch
        flowverse.is_a_flowverse()  # Another commit to be at, made in the same second or not.
        moved = flowverse.refers(f"refs/heads/{name}")
        assert moved != branch
        assert fetched(verse) == moved


@pytest.mark.parametrize("annotated", [True, False])
def test_a_flowverse_is_fetched_again_at_the_tag_it_was_added_at(
    flowverse: Repository, *, annotated: bool
) -> None:
    tag = flowverse.tags("v1") if annotated else flowverse.refers("refs/tags/v1")
    for verse, ref in (("short", "v1"), ("whole", "refs/tags/v1"), ("commit", tag)):
        added = verses.add(f"git+{flowverse.url}@{ref}", verse)
        assert verses.standing(added.at) == tag
        assert fetched(verse) == tag


def test_a_flowverse_follows_the_default_branch_where_none_is_named(
    flowverse: Repository,
) -> None:
    flowverse.refers("refs/heads/feature/HEAD")
    verses.add(f"git+{flowverse.url}", "theirs")
    flowverse.is_a_flowverse()
    assert fetched("theirs") == flowverse.first


@pytest.mark.parametrize("ref", ["origin", "+main", "gone", "cafe"])
def test_a_flowverse_whose_branch_is_gone_stays_as_it_was_fetched(
    flowverse: Repository, ref: str
) -> None:
    flowverse.refers("refs/heads/main")
    # Which git makes of the name of a remote that a repository keeps.
    for remote in ("origin", "cafe"):
        flowverse.refers(f"refs/remotes/{remote}/HEAD")
    branch = flowverse.refers(f"refs/heads/{ref}")
    added = verses.add(f"git+{flowverse.url}@{ref}", "theirs")
    assert fetched("theirs") == branch
    flowverse.git("update-ref", "-d", f"refs/heads/{ref}")

    with pytest.raises(OSError, match="could not be fetched: there is no such ref"):
        verses.fetch("theirs")

    assert verses.standing(added.at) == branch


#: What signs each URL below in, no word of which may be shown.
_SIGNED = ["me:TOKEN", "TOKEN", "me:p@TOKEN"]


def _said(failed: BaseException) -> str:
    """Everything a failure says, with what it was raised from, as a log has it."""
    return "".join(traceback.format_exception(failed, limit=0))


@pytest.mark.parametrize("signed", _SIGNED)
@pytest.mark.parametrize(
    ("rev", "said"),
    [
        (None, "https://***@127.0.0.1:1/r could not be reached: "),
        ("a" * 40, f"https://***@127.0.0.1:1/r@{'a' * 40} could not be fetched: "),
        ("-x", "https://***@127.0.0.1:1/r@-x could not be fetched: "),
    ],
)
def test_what_signs_in_to_a_repository_that_is_not_reached_is_not_shown(
    rev: str | None, said: str, signed: str
) -> None:
    with pytest.raises(FlowNotFound) as failed:
        pinned(f"https://{signed}@127.0.0.1:1/r", rev)
    assert str(failed.value).startswith(said)
    assert "TOKEN" not in _said(failed.value)


def test_what_signs_in_is_not_shown_where_there_is_nowhere_to_keep_a_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hmz.places.machine", mock.Mock(side_effect=OSError("taken")))
    with pytest.raises(FlowNotFound) as failed:
        pinned("https://me:TOKEN@h.test/r", None)
    assert str(failed.value) == "https://***@h.test/r could not be fetched: taken"


def test_what_signs_in_is_not_shown_where_git_takes_too_long(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def runs(command: list[str], **_: Any) -> None:
        raise subprocess.TimeoutExpired(command, 120)

    monkeypatch.setattr(subprocess, "run", runs)
    with pytest.raises(FlowNotFound) as failed:
        pinned("https://me:TOKEN@h.test/r", None)
    assert "git ls-remote took longer than" in str(failed.value)
    assert "TOKEN" not in _said(failed.value)


@pytest.fixture
def refusing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An ssh that signs nobody in, and says so as OpenSSH does: by no URL."""
    ssh = tmp_path / "ssh"
    ssh.write_text(
        "#!/bin/sh\n"
        'for one; do case $one in *TOKEN*) echo "$one: Permission denied." >&2;; esac; done\n'
        "exit 255\n"
    )
    ssh.chmod(0o700)
    monkeypatch.setenv("GIT_SSH", str(ssh))
    monkeypatch.setenv("GIT_SSH_VARIANT", "ssh")


#: As they are: the suite refuses both for a repository that is not on this machine, which the
#: ssh here never reaches.
_CLONE, _TAGS = verses.clone, verses.tags

#: What signs a URL in over ssh, as git decodes it.
_DECODED = ["me:TOKEN", "me:p%40TOKEN", "a%40b:TOKEN", ":TOKEN", "a%40b:p%20TOKEN"]


@pytest.mark.usefixtures("refusing")
@pytest.mark.parametrize("signed", _DECODED)
@pytest.mark.parametrize("theirs", [True, False])
@pytest.mark.parametrize("rev", [None, "a" * 40])
def test_what_signs_in_is_not_shown_out_of_what_git_and_its_ssh_say(
    rev: str | None, signed: str, *, theirs: bool
) -> None:
    with pytest.raises(FlowNotFound) as failed:
        pinned(f"ssh://{signed}@h.test/r", rev, theirs=theirs)
    assert ": ***@h.test: Permission denied." in str(failed.value)
    assert "TOKEN" not in _said(failed.value)


@pytest.mark.usefixtures("refusing")
def test_what_signs_in_is_not_shown_where_a_slash_in_it_ends_the_host() -> None:
    with pytest.raises(FlowNotFound) as failed:
        pinned("ssh://me:TOKEN%2Fx@h.test/r", None)
    assert ": ***: Permission denied." in str(failed.value)
    assert "TOKEN" not in _said(failed.value)


#: What asks for a repository, given its URL and a directory.
_ASKS: dict[str, Callable[[str, Path], object]] = {
    "tags": lambda url, _: _TAGS(url),
    "their tags": lambda url, _: _TAGS(url, theirs=True),
    "clone": lambda url, at: _CLONE(url, at / "c"),
    "commit": lambda url, at: _CLONE(url, at / "c", "a" * 40, theirs=True),
    "refresh": lambda url, at: verses.refresh(at, "v1", url=url),
    "skills": lambda url, _: skills.fetched(url),
}


@pytest.mark.usefixtures("refusing")
@pytest.mark.parametrize("signed", _DECODED)
@pytest.mark.parametrize("asks", _ASKS)
def test_what_signs_in_is_not_shown_of_a_flowverse_or_skills_not_fetched(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    asks: str,
    signed: str,
) -> None:
    monkeypatch.setattr(verses, "clone", _CLONE)
    Repository(tmp_path / "at")
    with pytest.raises(OSError, match=r"\*\*\*@h.test: Permission denied.") as failed:
        _ASKS[asks](f"ssh://{signed}@h.test/r", tmp_path / "at")
    assert "TOKEN" not in _said(failed.value)


def test_what_signs_in_is_not_shown_where_git_takes_too_long_with_a_flowverse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def runs(command: list[str], **_: Any) -> None:
        raise subprocess.TimeoutExpired(command, 120)

    monkeypatch.setattr(subprocess, "run", runs)
    with pytest.raises(OSError, match="took longer than") as asked:
        _TAGS("https://me:TOKEN@h.test/r")
    with pytest.raises(OSError, match="took longer than") as cloned:
        _CLONE("https://me:TOKEN@h.test/r", tmp_path / "c")
    assert "TOKEN" not in _said(asked.value) + _said(cloned.value)
