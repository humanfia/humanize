"""What a flowverse lists and installing out of one: `index`, with git stood in for."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from hmz.daemon._internal.model.verses import LOCAL, USER
from hmz.daemon._internal.places import data
from hmz.flows import FlowNotFound
from hmz.runtime.flowing import loading, verses
from hmz.runtime.flowing.index import (
    CURRENT,
    RECORD,
    Entry,
    Installed,
    Update,
    Version,
    fetched,
    index,
    install,
    installed,
    kept,
    uninstall,
    updates,
)
from hmz.runtime.flowing.verses import TAGS, fetch, under
from tests.support.daemon.doubles_u10 import (
    flow_dir,
    manifest,
    ref,
    settle,
    verse,
)

if TYPE_CHECKING:
    from pathlib import Path

THEIRS = "theirs"

#: Where the refs' repository is, as their URLs name it.
REPO = "file:///srv/flows"
#: And one that only a flowverse of the project's names.
OTHERS = "file:///srv/other"

#: A commit per tag, as `git ls-remote --tags` would say.
TAGGED = [
    ("v1.0.0", "1" * 40),
    ("v1.1.0", "2" * 40),
    ("v2.0.0-rc.1", "3" * 40),
    ("x-v1.5.0", "4" * 40),
    ("y-v9.0.0", "5" * 40),
    ("other", "6" * 40),
]


class Tags:
    """`verses.tags`, stood in for: what a repository tags, and who asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.tagged = list(TAGGED)
        self.fails = False

    def __call__(self, url: str, *, theirs: bool = False) -> list[tuple[str, str]]:
        assert theirs == (url == OTHERS), "only what a project names is not the user's"
        self.asked.append(url)
        if self.fails:
            raise OSError("fatal: could not read from remote repository")
        return list(self.tagged)


@pytest.fixture
def tags(monkeypatch: pytest.MonkeyPatch) -> Tags:
    held = Tags()
    monkeypatch.setattr(verses, "tags", held)
    return held


@pytest.fixture
def theirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tags: Tags) -> Path:
    """A flowverse called `theirs`, a directory a ref of yours names: its `flows/`."""
    del tags
    settle(monkeypatch, tmp_path)
    root = verse(tmp_path / "theirs")
    ref(data() / "flows" / THEIRS, str(root))
    return root / "flows"


@pytest.fixture
def checkouts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, str]]:
    """`loading.pinned`, answering with a checkout per commit holding the flow `x` in `x/`.

    And at its root, as a repository of one flow would.
    """
    fetched: list[tuple[str, str]] = []
    commits = dict(TAGGED)

    def pinned(url: str, rev: str | None, *, theirs: bool) -> Path:
        assert theirs == (url == OTHERS), "only what a project names is not the user's"
        if url.endswith("/gone"):
            raise FlowNotFound(f"{url} could not be fetched")
        fetched.append((url, rev or ""))
        sha = rev if rev and len(rev) == 40 else commits.get(rev or "", "f" * 40)
        at = tmp_path / "pinned" / sha
        if not at.exists():
            flow_dir(at, "x")
            (at / "hmz.toml").write_text(manifest("x"))
        return at

    def cached(url: str, commit: str) -> Path | None:
        del url
        at = tmp_path / "pinned" / commit
        return at if at.is_dir() else None

    monkeypatch.setattr(loading, "pinned", pinned)
    monkeypatch.setattr(loading, "cached", cached)
    return fetched


# ----------------------------------------------------------------------------- reading


def test_a_flow_held_has_one_version_and_a_flow_ref_its_tags(theirs: Path) -> None:
    flow_dir(theirs / "deep" / "er", "inner")
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    listed = index(THEIRS)
    assert listed.error == ""
    assert [one.id for one in listed.flows] == ["inner", "x"]
    inner, x = listed.flows
    assert (inner.kind, inner.path, inner.url) == (
        "flow",
        "flows/deep/er/inner",
        str(theirs.parent),
    )
    assert inner.versions == (Version(CURRENT, False, False, ""),)
    assert inner.default() == inner.versions[0]
    assert (x.kind, x.url, x.path) == ("ref", f"git+{REPO}#x", "")
    assert [one.version for one in x.versions] == [
        "v2.0.0-rc.1",
        "x-v1.5.0",
        "v1.1.0",
        "v1.0.0",
        "other",
    ]
    assert [one.semver for one in x.versions] == [True] * 4 + [False]
    assert x.versions[0].prerelease
    assert x.versions[0].commit == "3" * 40
    chosen = x.default()
    assert chosen is not None
    assert chosen.version == "x-v1.5.0"


def test_a_flow_ref_into_a_repository_of_several_lists_no_tag_of_another(
    theirs: Path, tags: Tags
) -> None:
    tags.tagged = [
        ("a-v1.0.0", "1" * 40),
        ("b-v2.0.0", "2" * 40),
        ("v0.1.0", "3" * 40),
        ("other", "4" * 40),
    ]
    ref(theirs / "a", f"git+{REPO}#flows/a", "flow")
    ref(theirs / "whole", f"git+{REPO}/whole", "flow")
    listed = index(THEIRS)
    a, whole = listed.flows
    assert [one.version for one in a.versions] == ["a-v1.0.0", "v0.1.0", "other"]
    assert [one.semver for one in a.versions] == [True, True, False]
    # Without a `#<dir>` the repository is one flow's, and every tag is its.
    assert [one.version for one in whole.versions] == [
        "v0.1.0",
        "a-v1.0.0",
        "b-v2.0.0",
        "other",
    ]
    assert listed.skipped == ()


def test_a_flow_is_listed_with_its_entry_points(
    theirs: Path, checkouts: list[tuple[str, str]]
) -> None:
    del checkouts
    flow_dir(theirs, "pair", keys=("x", "y"))
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    ref(theirs / "far", "https://x.test/far.tar.gz", "flow")
    listed = index(THEIRS)
    pair = listed.find("pair")
    x = listed.find("x")
    far = listed.find("far")
    assert pair is not None
    assert x is not None
    assert far is not None
    assert pair.entries == (Entry("x", "", ""), Entry("y", "", ""))
    # Not fetched to be listed: a ref's are known once its default version is here.
    assert x.entries == ()
    assert far.entries == ()
    install(THEIRS, "x")
    again = index(THEIRS).find("x")
    assert again is not None
    assert again.entries == (Entry("x", "", ""),)


def test_a_flow_ref_to_a_path_is_listed_with_its_entry_points(theirs: Path) -> None:
    flow_dir(theirs.parent.parent / "elsewhere", "near", keys=("one", "two"))
    ref(theirs / "near", str(theirs.parent.parent / "elsewhere" / "near"), "flow")
    near = index(THEIRS).find("near")
    assert near is not None
    assert [one.key for one in near.entries] == ["one", "two"]


def test_a_version_found_bad_while_a_listing_asks_is_kept(
    theirs: Path,
    tags: Tags,
    checkouts: list[tuple[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del checkouts
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    (tmp_path / "pinned" / ("2" * 40)).mkdir(parents=True)
    inside: list[bool] = []

    def slow(url: str, *, theirs: bool) -> list[tuple[str, str]]:
        # While this listing waits on the repository, an install finds v1.1.0 holds no x.
        if not inside:
            inside.append(True)
            with pytest.raises(ValueError, match="holds no flow"):
                install(THEIRS, "x", "v1.1.0")
        return tags(url, theirs=theirs)

    monkeypatch.setattr(verses, "tags", slow)
    index(THEIRS)
    flow = index(THEIRS).find("x")
    assert flow is not None
    assert flow.version("v1.1.0") is None


def test_a_ref_found_to_hold_no_flow_is_passed_over_after(
    theirs: Path, checkouts: list[tuple[str, str]], tmp_path: Path
) -> None:
    ref(theirs / "x", f"git+{REPO}@v1.1.0#x", "flow")
    (tmp_path / "pinned" / ("2" * 40)).mkdir(parents=True)
    with pytest.raises(ValueError, match="holds no flow"):
        install(THEIRS, "x")
    assert len(checkouts) == 1
    listed = index(THEIRS)
    flow = listed.find("x")
    assert flow is not None
    assert flow.versions == ()
    assert [one.why.partition(":")[0] for one in listed.skipped] == ["v1.1.0"]
    with pytest.raises(ValueError, match="no version"):
        install(THEIRS, "x")
    assert len(checkouts) == 1
    fetch(THEIRS)
    again = index(THEIRS).find("x")
    assert again is not None
    assert [one.version for one in again.versions] == ["v1.1.0"]


def test_a_flow_ref_naming_a_ref_has_that_one_version(theirs: Path, tags: Tags) -> None:
    ref(theirs / "a", f"git+{REPO}@v3.0.0#x", "flow")
    ref(theirs / "b", f"git+{REPO}/y.git@main", "flow")
    ref(theirs / "c", "https://x.test/z.tar.gz", "flow")
    x, y, z = index(THEIRS).flows
    assert x.versions == (Version("v3.0.0", True, False, "v3.0.0"),)
    assert y.versions == (Version("main", False, False, "main"),)
    assert z.versions == (Version(CURRENT, False, False, ""),)
    assert (x.id, y.id, z.id) == ("x", "y", "z")
    assert tags.asked == []


def test_the_tags_are_asked_once_per_fetch(theirs: Path, tags: Tags) -> None:
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    index(THEIRS)
    index(THEIRS)
    assert tags.asked == [REPO]
    assert index(THEIRS, resolve=False).flows[0].versions
    fetch(THEIRS)
    assert not (under() / THEIRS / TAGS).exists()
    assert index(THEIRS, resolve=False).flows[0].versions == ()
    index(THEIRS)
    assert tags.asked == [REPO, REPO]


def test_what_cannot_be_listed_is_skipped_with_why(theirs: Path, tags: Tags) -> None:
    flow_dir(theirs / "one", "same")
    flow_dir(theirs / "two", "same")
    (theirs / "broken").mkdir()
    (theirs / "broken" / "hmz.toml").write_text('format = "0"\ntype = "nope"\n')
    ref(theirs / "verse", "git+file:///srv/v", "flowverse")
    ref(theirs / "bad", "git+file:///srv/Bad", "flow")
    ref(theirs / "far", f"git+{REPO}#far", "flow")
    tags.fails = True
    listed = index(THEIRS)
    assert [one.id for one in listed.flows] == ["same"]
    whys = {one.at.name: one.why for one in listed.skipped}
    assert set(whys) == {"same", "broken", "verse", "bad", "far"}
    assert "a flow called same already" in whys["same"]
    assert "names no flow id" in whys["bad"]
    assert "could not read" in whys["far"]
    tags.fails = False
    again = {one.at.name: one.why for one in index(THEIRS).skipped}
    assert "could not read" in again["far"]
    assert tags.asked == [REPO]
    fetch(THEIRS)
    tags.tagged = []
    assert (
        "has no tags" in {one.at.name: one.why for one in index(THEIRS).skipped}["far"]
    )


def test_a_flowverse_with_no_flowverse_at_its_root_says_why(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settle(monkeypatch, tmp_path)
    (tmp_path / "empty").mkdir()
    ref(data() / "flows" / "empty", str(tmp_path / "empty"))
    assert "has no hmz.toml" in index("empty").error
    (tmp_path / "flowish").mkdir()
    (tmp_path / "flowish" / "hmz.toml").write_text(manifest("x"))
    ref(data() / "flows" / "flowish", str(tmp_path / "flowish"))
    assert "is a flow, not a flowverse" in index("flowish").error
    assert index("official").error == ""
    assert index("official").flows == ()
    assert index("nothing").verse == "nothing"


def test_your_own_list_only_what_they_skip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = settle(monkeypatch, tmp_path)
    ref(data() / "flows" / "official", "git+file:///srv/o")
    ref(project / ".hmz" / "flows" / "x", "git+file:///srv/x", "flow")
    assert [one.at.name for one in index(USER).skipped] == ["official"]
    assert [one.at.name for one in index(LOCAL).skipped] == ["x"]
    assert index(USER).flows == ()


# ----------------------------------------------------------------------------- installing


def test_install_copies_a_flow_held_into_place_with_its_record(theirs: Path) -> None:
    entry = flow_dir(theirs / "deep", "inner")
    (entry.parent / "__pycache__").mkdir()
    (done,) = install(THEIRS, "inner")
    assert done == Installed(
        verse=THEIRS,
        id="inner",
        version=CURRENT,
        url=str(theirs.parent),
        path="flows/deep/inner",
    )
    at = kept(THEIRS) / "inner"
    assert (at / "__init__.py").read_text() == entry.read_text()
    assert not (at / "__pycache__").exists()
    assert json.loads((at / RECORD).read_text())["version"] == CURRENT
    assert installed(THEIRS) == [done]
    assert installed() == [done]
    assert done.called == "@theirs/inner"
    assert install(THEIRS, "inner") == [done]


def test_install_takes_the_newest_tag_in_order_or_the_one_named(
    theirs: Path, checkouts: list[tuple[str, str]]
) -> None:
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    (done,) = install(THEIRS, "x")
    assert (done.version, done.commit, done.url, done.path) == (
        "x-v1.5.0",
        "4" * 40,
        f"git+{REPO}#x",
        "x",
    )
    assert checkouts == [(REPO, "4" * 40)]
    assert install(THEIRS, "x") == [done]
    assert len(checkouts) == 1
    (other,) = install(THEIRS, "x", "other")
    assert other.version == "other"
    assert installed(THEIRS) == [other]


def test_updates_offer_only_newer_versions_in_order(
    theirs: Path, checkouts: list[tuple[str, str]]
) -> None:
    del checkouts
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    flow_dir(theirs, "inner")
    (old,) = install(THEIRS, "x", "v1.0.0")
    install(THEIRS, "inner")
    assert updates() == [Update(old, "x-v1.5.0")]
    install(THEIRS, "x", "v2.0.0-rc.1")
    assert updates() == []
    install(THEIRS, "x", "other")
    assert updates() == []


def test_an_unreadable_source_leaves_other_updates_available(
    theirs: Path, tmp_path: Path, checkouts: list[tuple[str, str]]
) -> None:
    del checkouts
    other = verse(tmp_path / "other")
    ref(data() / "flows" / "other", str(other))
    for flows in (theirs, other / "flows"):
        ref(flows / "x", f"git+{REPO}#x", "flow")
    (old,) = install(THEIRS, "x", "v1.0.0")
    (healthy,) = install("other", "x", "v1.0.0")
    broken = old.model_copy(update={"url": f"git+{REPO}#../x"})
    (old.at / RECORD).write_text(broken.model_dump_json())

    assert updates() == [Update(healthy, "x-v1.5.0")]
    with pytest.raises(ValueError, match="uninstall and reinstall"):
        install(THEIRS, "x")
    assert installed(THEIRS) == [broken]
    assert uninstall(THEIRS, "x")


def test_a_legacy_absolute_link_and_its_target_are_one_source(theirs: Path) -> None:
    flow_dir(theirs, "inner")
    (old,) = install(THEIRS, "inner")
    link = theirs.parent.with_name("linked")
    link.symlink_to(theirs.parent, target_is_directory=True)
    # Earlier releases kept the path as written.
    (old.at / RECORD).write_text(
        old.model_copy(update={"url": str(link)}).model_dump_json()
    )
    assert install(THEIRS, "inner") == [old]


def test_a_new_login_at_the_same_repository_preserves_updates(
    theirs: Path, checkouts: list[tuple[str, str]]
) -> None:
    del checkouts
    ref(theirs / "x", "git+https://first@EXAMPLE.org/flows/#x", "flow")
    (old,) = install(THEIRS, "x", "v1.0.0")
    ref(theirs / "x", "git+https://second@example.org/flows#x", "flow")
    assert updates() == [Update(old, "x-v1.5.0")]
    assert install(THEIRS, "x")[0].version == "x-v1.5.0"
    ref(theirs / "x", "git+https://example.org/flows#other/x", "flow")
    with pytest.raises(ValueError, match="different source"):
        install(THEIRS, "x")


def test_moving_a_pin_requires_choosing_the_new_source(
    theirs: Path, checkouts: list[tuple[str, str]]
) -> None:
    del checkouts
    repo = "git+https://reader@example.org/flows"
    ref(theirs / "x", f"{repo}@v1.0.0#x", "flow")
    (old,) = install(THEIRS, "x")
    ref(theirs / "x", f"{repo}@v1.1.0#x", "flow")
    assert updates() == []
    with pytest.raises(ValueError, match="different source") as refused:
        install(THEIRS, "x", "v1.1.0")
    message = str(refused.value)
    assert "reader" not in message
    assert "@v1.0.0#x" in message
    assert "@v1.1.0#x" in message
    assert installed() == [old]
    assert uninstall(THEIRS, "x")
    assert install(THEIRS, "x")[0].version == "v1.1.0"


def test_a_workspace_cannot_redirect_an_installed_flow_without_a_user_ref(
    theirs: Path, checkouts: list[tuple[str, str]], tmp_path: Path
) -> None:
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    (old,) = install(THEIRS, "x", "v1.0.0")
    (data() / "flows" / THEIRS / "hmz.toml").unlink()
    other = verse(tmp_path / "other")
    ref(tmp_path / "project" / ".hmz" / "flows" / THEIRS, str(other))
    changed = f"git+{OTHERS}#x"
    ref(other / "flows" / "x", changed, "flow")

    assert updates() == []
    # Both the default install and a version an update button selected must check
    # the origin, even when the other repository advertises the very same commit.
    for version in ("", "v1.0.0", "x-v1.5.0"):
        with pytest.raises(ValueError, match="different source"):
            install(THEIRS, "x", version)
    assert installed() == [old]
    assert checkouts == [(REPO, "1" * 40)]
    assert uninstall(THEIRS, "x")
    (fresh,) = install(THEIRS, "x")
    assert fresh.url == changed


def test_a_version_holding_no_such_flow_is_refused_and_passed_over_after(
    theirs: Path, checkouts: list[tuple[str, str]], tmp_path: Path
) -> None:
    del checkouts
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    ref(theirs / "y", f"git+{REPO}#y", "flow")
    (tmp_path / "pinned" / ("2" * 40)).mkdir(parents=True)
    with pytest.raises(ValueError, match="holds no flow"):
        install(THEIRS, "x", "v1.1.0")
    skipped = index(THEIRS).skipped
    assert [one.why.partition(":")[0] for one in skipped] == ["v1.1.0"]
    flow = index(THEIRS).find("x")
    assert flow is not None
    assert flow.version("v1.1.0") is None
    # Only for x: the same commit may hold another flow of the repository.
    sibling = index(THEIRS).find("y")
    assert sibling is not None
    assert sibling.version("v1.1.0") is not None
    assert installed(THEIRS) == []


@pytest.mark.parametrize(
    ("verse_", "flow", "version", "raised", "says"),
    [
        ("nothing", "x", "", ValueError, "no flowverse called"),
        (LOCAL, "x", "", ValueError, "of your own"),
        ("official", "x", "", ValueError, "not been fetched"),
        (THEIRS, "none", "", ValueError, "lists no flow called none"),
        (THEIRS, "x", "v9.9.9", ValueError, "no version v9.9.9"),
        (THEIRS, "only", "", ValueError, "no version in order"),
        (THEIRS, "gone", "", OSError, "could not be fetched"),
        (THEIRS, "named", "", ValueError, "calls it x"),
    ],
)
def test_install_refuses(
    theirs: Path,
    tags: Tags,
    checkouts: list[tuple[str, str]],
    verse_: str,
    flow: str,
    version: str,
    raised: type[Exception],
    says: str,
) -> None:
    del checkouts
    tags.tagged = [("a", "a" * 40), ("b", "b" * 40), ("v1.0.0", "1" * 40)]
    ref(theirs / "x", f"git+{REPO}#x", "flow")
    ref(theirs / "gone", "git+file:///srv/gone", "flow")
    ref(theirs / "named", f"git+{REPO}/named", "flow")
    ref(theirs / "only", f"git+{REPO}#only", "flow")
    if flow == "only":
        tags.tagged = tags.tagged[:2]
    with pytest.raises(raised, match=says):
        install(verse_, flow, version)
    assert installed() == []


def test_a_ref_is_listed_by_its_of_and_checked_when_installed(theirs: Path) -> None:
    elsewhere = theirs.parent.parent / "elsewhere"
    flow_dir(elsewhere, "real")
    ref(elsewhere / "chained", str(elsewhere / "real"), "flow")
    ref(theirs / "chained", str(elsewhere / "chained"), "flow")
    ref(theirs / "real", str(elsewhere / "real"), "env-driver")

    listed = index(THEIRS)
    # Listed by what `of` says, nothing fetched: one a flow, the other an env driver.
    assert [(one.id, one.kind) for one in listed.flows] == [("chained", "ref")]
    assert [(one.id, one.kind) for one in listed.drivers] == [("real", "ref")]
    with pytest.raises(ValueError, match="a ref is followed once, never on to another"):
        install(THEIRS, "chained")
    with pytest.raises(ValueError, match="is a flow, not the env-driver its ref says"):
        fetched(THEIRS, "real", driver=True)
    assert installed() == []


def test_uninstall_takes_a_flow_away(theirs: Path) -> None:
    flow_dir(theirs, "inner")
    install(THEIRS, "inner")
    assert uninstall(THEIRS, "inner") is True
    assert installed(THEIRS) == []
    assert uninstall(THEIRS, "inner") is False
    flow_dir(kept(THEIRS), "by_hand")
    assert uninstall(THEIRS, "by_hand") is False


def test_a_record_that_does_not_read_is_not_an_install(theirs: Path) -> None:
    del theirs
    at = flow_dir(kept(THEIRS), "x").parent
    (at / RECORD).write_text(json.dumps({"verse": THEIRS, "name": "x"}))
    assert installed() == []
    (at / RECORD).write_text(json.dumps({"verse": "other", "id": "x", "version": "v"}))
    assert installed() == []
