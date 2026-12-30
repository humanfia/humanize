"""Where flows come from: `verses`, with git stood in for wherever it would run."""

from __future__ import annotations

import subprocess
import tarfile
from pathlib import Path
from typing import Any

import pytest

from hmz.model.verses import LOCAL, MINE, OFFICIAL, USER
from hmz.places import data
from hmz.runtime.flowing import verses
from hmz.runtime.flowing.index import kept
from hmz.runtime.flowing.verses import (
    TAGS,
    Flowverse,
    add,
    edited,
    fetch,
    flows,
    flowverses,
    holds,
    named,
    nearest,
    origin,
    problem,
    remove,
    skipped,
    spelled,
    standing,
    under,
)
from tests.support.daemon.doubles_u10 import (
    flow_dir,
    flow_file,
    manifest,
    ref,
    settle,
    verse,
)

THEIRS = "git+file:///srv/theirs.git"


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    return settle(monkeypatch, tmp_path)


class Git:
    """`clone` and `refresh`, stood in for: a clone is a directory holding a flowverse."""

    def __init__(self) -> None:
        self.cloned: list[tuple[str, Path, str | None]] = []
        self.refreshed: list[tuple[Path, str | None, str]] = []
        self.fails = False
        self.holds = "flowverse"
        self.inside = ""

    def clone(
        self, url: str, at: Path, ref: str | None = None, *, theirs: bool = False
    ) -> None:
        assert not theirs, "the user named it"
        if self.fails:
            raise OSError("fatal: repository not found")
        self.cloned.append((url, at, ref))
        (at / ".git").mkdir(parents=True, exist_ok=True)
        if self.holds == "flowverse":
            verse(at / self.inside)
        elif self.holds:
            (at / "hmz.toml").write_text(manifest("x"))

    def refresh(
        self, at: Path, ref: str | None = None, *, url: str, theirs: str = ""
    ) -> None:
        assert not theirs, "the user named it"
        self.refreshed.append((at, ref, url))


@pytest.fixture
def git(monkeypatch: pytest.MonkeyPatch, project: Path) -> Git:
    del project
    held = Git()
    monkeypatch.setattr(verses, "clone", held.clone)
    monkeypatch.setattr(verses, "refresh", held.refresh)
    return held


def _named(name: str) -> Flowverse:
    """The flowverse called this, which a test knows is there."""
    one = named(name)
    assert one is not None
    return one


# ------------------------------------------------------------------------------ names


def test_spelled_keeps_a_relative_path_a_path() -> None:
    assert spelled("x") == "x"
    assert spelled(Path("x")) == "./x"
    assert spelled(Path("/a/x")) == "/a/x"


# ------------------------------------------------------------------------- the places


def test_three_places_are_always_there(project: Path) -> None:
    listed = flowverses()
    assert [one.name for one in listed] == [OFFICIAL, LOCAL, USER]
    official, local, user = listed
    assert (official.url, official.fetched, official.fixed, official.kind) == (
        verses.OFFICIAL_URL,
        False,
        True,
        "git",
    )
    assert verses.OFFICIAL_URL == "git+https://github.com/humanfia/flowverse"
    assert local == Flowverse(LOCAL, "", Path(".hmz/flows"), fetched=True, fixed=True)
    assert user.at == data() / "flows"
    assert [one.name for one in nearest()] == [USER, OFFICIAL]
    assert set(MINE) == {LOCAL, USER}


def test_a_flowverse_ref_of_yours_names_a_flowverse(project: Path) -> None:
    there = verse(project.parent / "there")
    ref(data() / "flows" / "zeta", "git+file:///srv/z")
    ref(data() / "flows" / "deep" / "down" / "alpha", str(there))
    ref(project / ".hmz" / "flows" / "near", "https://x.test/v.tar.gz")
    (under() / "orphan").mkdir(parents=True)
    listed = flowverses()
    assert [one.name for one in listed] == [
        OFFICIAL,
        "alpha",
        "near",
        "zeta",
        "orphan",
        LOCAL,
        USER,
    ]
    alpha, near, zeta, orphan = listed[1:5]
    assert (alpha.kind, alpha.at, alpha.fetched, alpha.fixed) == (
        "path",
        there,
        True,
        False,
    )
    assert alpha.ref == data() / "flows" / "deep" / "down" / "alpha"
    assert (near.kind, near.at.name, near.fetched) == ("archive", "v.tar.gz", False)
    assert (zeta.kind, zeta.fetched) == ("git", False)
    assert (orphan.url, orphan.fetched, orphan.ref) == ("", False, None)
    assert named("alpha") == alpha
    assert named("nothing") is None


def test_a_relative_path_is_read_from_the_ref(project: Path) -> None:
    verse(data() / "flows" / "v" / "content")
    ref(data() / "flows" / "v", "./content")
    one = named("v")
    assert one is not None
    assert one.at == data() / "flows" / "v" / "content"
    assert one.fetched
    del project


def test_a_flowverse_ref_whose_name_is_taken_is_passed_over(project: Path) -> None:
    ref(project / ".hmz" / "flows" / "same", "git+file:///srv/a")
    user = ref(data() / "flows" / "deep" / "same", "git+file:///srv/b")
    ref(data() / "flows" / "official", "git+file:///srv/c")
    ref(data() / "flows" / "x" / "deeper", "git+file:///srv/d")
    ref(data() / "flows" / "deeper", "git+file:///srv/e")
    one = named("same")
    assert one is not None
    assert one.url == "git+file:///srv/b"
    assert origin(one) == "user"
    passed = {one.at: one.why for one in skipped()}
    assert str(user) in passed[Path(".hmz/flows/same")]
    assert _named("deeper").url == "git+file:///srv/e"
    assert _named(OFFICIAL).url == verses.OFFICIAL_URL
    whys = passed.values()
    assert len(whys) == 3
    assert any("always a flowverse" in why for why in whys)
    assert sum("names a flowverse" in why for why in whys) == 2


def test_holds_says_where_each_place_keeps_its_flows(project: Path) -> None:
    del project
    official, local, user = flowverses()
    assert holds(official) == kept(OFFICIAL)
    assert holds(local) == local.at
    assert holds(user) == user.at


def test_flows_lists_what_each_place_has_to_run(project: Path) -> None:
    del project
    local = named(LOCAL)
    assert local is not None
    assert flows(local) == []
    flow_dir(local.at, "b_flow")
    flow_file(local.at / "deep", "a_flow")
    flow_file(local.at, "_helper")
    (local.at / "not_a_flow").mkdir()
    assert flows(local) == ["a_flow", "b_flow"]
    official = named(OFFICIAL)
    assert official is not None
    assert flows(official) == []
    flow_dir(kept(OFFICIAL), "goal")
    assert flows(official) == ["goal"]


def test_problem_says_why_a_flowverse_lists_nothing(git: Git, project: Path) -> None:
    official = named(OFFICIAL)
    assert official is not None
    assert problem(official) == ""
    git.holds = ""
    fetch(OFFICIAL)
    assert "has no hmz.toml" in problem(_named(OFFICIAL))
    flowish = project.parent / "flowish"
    flowish.mkdir()
    (flowish / "hmz.toml").write_text(manifest("x"))
    ref(data() / "flows" / "f", str(flowish))
    assert "is a flow, not a flowverse" in problem(_named("f"))
    ref(data() / "flows" / "g", str(project.parent / "nowhere"))
    assert "nothing at" in problem(_named("g"))
    (under() / "orphan").mkdir(parents=True)
    assert "remove it" in problem(_named("orphan"))
    assert problem(_named(LOCAL)) == ""


# ------------------------------------------------------------------- add, fetch, remove


def test_add_writes_a_flowverse_ref_and_fetches_it(git: Git) -> None:
    git.inside = "sub"
    one = add(" git+file:///srv/theirs.git@main#sub ")
    assert one.name == "sub"
    assert one.kind == "git"
    assert one.fetched
    assert git.cloned == [("file:///srv/theirs.git", one.at, "main")]
    said = (data() / "flows" / "sub" / "hmz.toml").read_text()
    assert 'type = "ref"' in said
    assert 'of = "flowverse"' in said
    assert 'url = "git+file:///srv/theirs.git@main#sub"' in said
    git.inside = ""
    assert add(THEIRS, "mine").name == "mine"
    assert add(THEIRS.replace("theirs", "else")).name == "else"


def test_add_takes_a_directory_or_an_archive_where_it_is(
    git: Git, project: Path
) -> None:
    there = verse(project.parent / "team-flows")
    one = add(str(there))
    assert (one.name, one.kind, one.at) == ("team-flows", "path", there)
    assert git.cloned == []
    archive = project.parent / "packed.tar.gz"
    with tarfile.open(archive, "w:gz") as packing:
        packing.add(there, arcname="top")
    one = add(str(archive))
    assert (one.name, one.kind) == ("packed", "path")
    assert problem(one) == ""


@pytest.mark.parametrize(
    ("url", "name", "says"),
    [
        ("  ", "", "no flowverse"),
        ("ftp://x.test/v", "", "is not"),
        ("owner/repo", "", "relative path"),
        ("relative/dir", "x", "relative path"),
        (THEIRS, OFFICIAL, "always listed"),
        (THEIRS, LOCAL, "always listed"),
        (THEIRS, USER, "always listed"),
        (THEIRS, "../up", "not a flowverse name"),
    ],
)
def test_add_refuses(git: Git, url: str, name: str, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        add(url, name)
    assert git.cloned == []
    assert not (data() / "flows").exists() or not any((data() / "flows").iterdir())


def test_add_refuses_a_name_taken(git: Git) -> None:
    add(THEIRS)
    with pytest.raises(ValueError, match="already a flowverse"):
        add(THEIRS)


@pytest.mark.parametrize("holds", ["", "flow"])
def test_add_refuses_what_is_no_flowverse_and_leaves_nothing(
    git: Git, holds: str
) -> None:
    git.holds = holds
    with pytest.raises(ValueError, match="is no flowverse"):
        add(THEIRS)
    assert not (under() / "theirs").exists()
    assert not (data() / "flows" / "theirs").exists()
    assert named("theirs") is None


def test_a_failed_add_leaves_nothing_behind(git: Git) -> None:
    git.fails = True
    with pytest.raises(OSError, match="not found"):
        add(THEIRS)
    assert not (under() / "theirs").exists()
    assert not (data() / "flows" / "theirs").exists()
    assert named("theirs") is None


def test_fetch_clones_official_the_first_time_and_refreshes_it_after(git: Git) -> None:
    first = fetch(OFFICIAL)
    assert first.fetched
    url = "https://github.com/humanfia/flowverse"
    assert git.cloned == [(url, first.at, None)]
    (under() / OFFICIAL / TAGS).write_text("{}")
    fetch(OFFICIAL)
    assert git.refreshed == [(first.at, None, url)]
    assert not (under() / OFFICIAL / TAGS).exists()


def test_a_clone_keeps_the_whole_source_but_uses_the_current_login(git: Git) -> None:
    directory = data() / "flows" / "team"
    ref(directory, "git+https://first@GitHub.com/org/repo.git@main#catalog")
    first = fetch("team")
    url = "https://second@github.com/org/repo"
    ref(directory, f"git+{url}@main#catalog")
    assert fetch("team").at == first.at
    assert git.refreshed == [(first.at, "main", url)]
    ref(directory, f"git+{url}@main#other")
    assert not _named("team").fetched
    assert fetch("team").at != first.at


def test_fetch_downloads_an_archive_again(
    git: Git, monkeypatch: pytest.MonkeyPatch
) -> None:
    del git

    def download(url: str, at: Path) -> None:
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(url)

    monkeypatch.setattr(verses, "download", download)
    ref(data() / "flows" / "web", "https://x.test/a/v.zip")
    first = fetch("web")
    assert first.fetched
    ref(data() / "flows" / "web", "https://x.test/b/v.zip")
    assert not _named("web").fetched
    second = fetch("web")
    assert second.at != first.at
    assert first.at.read_text() == "https://x.test/a/v.zip"
    assert second.at.read_text() == "https://x.test/b/v.zip"


@pytest.mark.parametrize(
    ("name", "says"),
    [("nothing", "no flowverse"), (LOCAL, "of your own"), ("bare", "names any more")],
)
def test_fetch_refuses(git: Git, name: str, says: str) -> None:
    del git
    (under() / "bare").mkdir(parents=True)
    with pytest.raises(ValueError, match=says):
        fetch(name)


def test_remove_takes_the_ref_what_was_fetched_and_its_flows_away(git: Git) -> None:
    add(THEIRS)
    flow_dir(kept("theirs"), "x")
    (data() / "flows" / "theirs" / "notes.md").write_text("mine")
    assert remove("theirs") is True
    assert not (under() / "theirs").exists()
    assert not (data() / "flows" / "theirs" / "hmz.toml").exists()
    assert (data() / "flows" / "theirs" / "notes.md").exists()
    assert remove("theirs") is False
    add(THEIRS, "again")
    assert remove("again") is True
    assert not (data() / "flows" / "again").exists()


def test_remove_takes_an_orphan_away(project: Path) -> None:
    del project
    (under() / "orphan" / "installed").mkdir(parents=True)
    assert remove("orphan") is True
    assert not (under() / "orphan").exists()


def test_remove_refuses_the_places_that_are_always_there(project: Path) -> None:
    del project
    for name in (OFFICIAL, LOCAL, USER):
        with pytest.raises(ValueError, match="always here"):
            remove(name)


# ------------------------------------------------------------------------------- git


class Runs:
    """`subprocess.run`, stood in for: git answering as a test says."""

    def __init__(self) -> None:
        self.asked: list[list[str]] = []
        self.heads: dict[str, str] = {}
        self.status = ""
        self.refs = ""
        self.missing = False
        self.fails = ""

    def __call__(self, argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        self.asked.append(argv)
        if self.missing:
            raise FileNotFoundError("git")
        said = argv[1:]
        if said[0] == "clone":
            if self.fails:
                return subprocess.CompletedProcess(argv, 128, "", self.fails)
            target = Path(said[-1])
            (target / ".git").mkdir(parents=True)
            self.heads[str(target)] = "f" * 40
            return subprocess.CompletedProcess(argv, 0, "", "")
        where, *rest = said[1:]
        if rest == ["rev-parse", "HEAD"]:
            head = self.heads.get(where)
            if head is None:
                return subprocess.CompletedProcess(argv, 128, "", "not a repository")
            return subprocess.CompletedProcess(argv, 0, f"{head}\n", "")
        if rest[0] == "status":
            return subprocess.CompletedProcess(argv, 0, self.status, "")
        if rest[0] == "ls-remote":
            return subprocess.CompletedProcess(argv, 0, self.refs, "")
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> Runs:
    held = Runs()
    monkeypatch.setattr(subprocess, "run", held)
    return held


def test_standing_and_edited_ask_git(runs: Runs, tmp_path: Path) -> None:
    runs.heads[str(tmp_path)] = "c" * 40
    assert standing(tmp_path) == "c" * 40
    assert standing(tmp_path / "other") == ""
    assert edited(tmp_path) is False
    runs.status = " M flows/x/hmz.toml\n"
    assert edited(tmp_path) is True
    runs.missing = True
    assert standing(tmp_path) == ""
    assert edited(tmp_path) is False


def test_refresh_fetches_and_resets(runs: Runs, tmp_path: Path) -> None:
    verses.refresh(tmp_path)
    assert [one[3:] for one in runs.asked] == [
        ["fetch", "--depth", "1", "origin", "HEAD"],
        ["reset", "--hard", "FETCH_HEAD"],
    ]


def test_refresh_fetches_a_ref_by_its_whole_name(runs: Runs, tmp_path: Path) -> None:
    runs.refs = f"{'a' * 40}\trefs/heads/x/v1\n{'b' * 40}\trefs/tags/v1\n"
    verses.refresh(tmp_path, "v1")
    assert runs.asked[1][3:] == ["fetch", "--depth", "1", "origin", "refs/tags/v1"]


@pytest.mark.parametrize("ref", ["refs/tags/v1", "a" * 40])
def test_refresh_looks_for_no_ref_that_is_named_whole(
    runs: Runs, tmp_path: Path, ref: str
) -> None:
    verses.refresh(tmp_path, ref)
    assert runs.asked[0][3:] == ["fetch", "--depth", "1", "origin", ref]


def test_refresh_fetches_nothing_where_there_is_no_such_ref(
    runs: Runs, tmp_path: Path
) -> None:
    runs.refs = f"{'a' * 40}\trefs/heads/x/v1\n"
    with pytest.raises(OSError, match="x@v1 could not be fetched: there is no such"):
        verses.refresh(tmp_path, "v1", url="file://u:p@/srv/x")
    assert [one[3] for one in runs.asked] == ["ls-remote"]


def test_tags_reads_ls_remote_peeling_annotated_ones(
    runs: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = (
        f"{'a' * 40}\trefs/tags/v1.0.0\n"
        f"{'b' * 40}\trefs/tags/v1.1.0\n"
        f"{'c' * 40}\trefs/tags/v1.1.0^{{}}\n"
        f"{'d' * 40}\trefs/heads/main\n"
    )

    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        runs.asked.append(argv)
        return subprocess.CompletedProcess(argv, 0, said, "")

    monkeypatch.setattr(subprocess, "run", run)
    assert verses.tags("file:///srv/x") == [("v1.0.0", "a" * 40), ("v1.1.0", "c" * 40)]
    assert runs.asked[-1] == ["git", "ls-remote", "--tags", "file:///srv/x"]


def test_tags_says_what_git_said(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 128, "", "fatal: nope")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(OSError, match="nope"):
        verses.tags("file:///srv/x")


def test_refresh_says_what_git_said(runs: Runs, tmp_path: Path) -> None:
    runs.missing = True
    with pytest.raises(OSError, match="git is not installed"):
        verses.refresh(tmp_path)


def test_clone_moves_a_whole_clone_into_place(runs: Runs, tmp_path: Path) -> None:
    at = tmp_path / "v" / "repo"
    verses.clone("file:///srv/x", at)
    assert (at / ".git").is_dir()
    assert [one.name for one in at.parent.iterdir()] == [at.name]
    assert runs.asked[0][:4] == ["git", "clone", "--depth", "1"]


def test_clone_takes_a_branch_or_a_tag(runs: Runs, tmp_path: Path) -> None:
    verses.clone("file:///srv/x", tmp_path / "repo", "v2")
    assert runs.asked[0][:6] == ["git", "clone", "--depth", "1", "--branch", "v2"]


def test_clone_clears_what_is_not_a_repository_out_of_the_way(
    runs: Runs, tmp_path: Path
) -> None:
    at = tmp_path / "repo"
    (at / "junk").mkdir(parents=True)
    verses.clone("file:///srv/x", at)
    assert (at / ".git").is_dir()
    assert not (at / "junk").exists()
    assert len(runs.asked) == 2


def test_clone_leaves_a_repository_somebody_else_cloned(
    runs: Runs, tmp_path: Path
) -> None:
    at = tmp_path / "repo"
    (at / "theirs").mkdir(parents=True)
    runs.heads[str(at)] = "b" * 40
    verses.clone("file:///srv/x", at)
    assert (at / "theirs").is_dir()
    assert [one.name for one in tmp_path.iterdir()] == [at.name]


def test_a_clone_that_fails_leaves_nothing(runs: Runs, tmp_path: Path) -> None:
    runs.fails = "fatal: could not read from remote repository"
    at = tmp_path / "repo"
    with pytest.raises(OSError, match="could not read"):
        verses.clone("file:///srv/x", at)
    assert list(tmp_path.iterdir()) == []


def test_your_flows_are_shown_where_they_are_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "me" / "kept"))
    assert verses.shown(USER) == "~/kept/hmz/flows"
    assert verses.shown(LOCAL) == ".hmz/flows"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "elsewhere"))
    assert verses.shown(USER) == str(tmp_path / "elsewhere" / "hmz" / "flows")


def test_who_named_a_flowverse_is_told_by_where_its_ref_is(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = settle(monkeypatch, tmp_path)
    ref(data() / "flows" / "mine", str(tmp_path / "v"))
    ref(project / ".hmz" / "flows" / "near", str(tmp_path / "v"))
    said = {one.name: origin(one) for one in flowverses()}
    assert said == {
        OFFICIAL: "builtin",
        "mine": "user",
        "near": "workspace",
        LOCAL: "",
        USER: "",
    }


#: As it is: the suite downloads nothing, and this names no host it could reach.
_DOWNLOAD = verses.download


def test_a_download_says_nothing_of_what_signs_in(tmp_path: Path) -> None:
    # The library takes what is after the first `:` for the port, and says what that is.
    with pytest.raises(OSError, match="could not be downloaded") as failed:
        _DOWNLOAD("https://me:TOKEN@127.0.0.1/a.zip", tmp_path / "a.zip")
    assert "TOKEN" not in str(failed.value)
