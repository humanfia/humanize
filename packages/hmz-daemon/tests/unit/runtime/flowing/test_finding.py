"""Where a flow is and what it is called: `finding`, over a project and a home in a temp dir."""

from __future__ import annotations

import tarfile
from pathlib import Path

import pytest

import hmz.daemon._internal.migration as _hmz_migration
from hmz.daemon._internal.model.verses import LOCAL, OFFICIAL, USER
from hmz.daemon._internal.places import data
from hmz.flows import FlowNotFound, FlowRefError
from hmz.runtime.flowing.finding import (
    ENTRY,
    Offer,
    about,
    at,
    entry,
    find,
    fork,
    found,
    held,
    inside,
    offered,
    offers,
    pointed,
    resolved,
    shown,
    skipped,
    within,
)
from hmz.runtime.flowing.index import RECORD, kept
from hmz.runtime.flowing.verses import named
from tests.support.daemon.doubles_u10 import (
    flow_dir,
    flow_file,
    manifest,
    settle,
    source,
    verse,
)


class Places:
    """This project's own flows, and yours."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.mine = project / ".hmz" / "flows"
        self.yours = data() / "flows"


@pytest.fixture
def places(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Places:
    return Places(settle(monkeypatch, tmp_path))


# ----------------------------------------------------------------- one directory


def _tarred(at: Path, into: Path) -> Path:
    """An archive of a flow's directory, its one top-level directory being the flow's."""
    archive = into / f"{at.name}.tar.gz"
    with tarfile.open(archive, "w:gz") as writing:
        writing.add(at, arcname=at.name)
    return archive


def test_entry_is_the_directory_holding_the_flow_of_that_id(tmp_path: Path) -> None:
    assert entry(tmp_path, "x") is None
    module = flow_file(tmp_path / "a" / "b", "x")
    assert entry(tmp_path, "x") == module.parent
    assert entry(tmp_path, "y") is None


def test_entry_opens_an_archive(tmp_path: Path) -> None:
    flow = flow_dir(tmp_path / "src", "zz_packed")
    (tmp_path / "flows").mkdir()
    _tarred(flow.parent, tmp_path / "flows")
    opened_ = entry(tmp_path / "flows", "zz_packed")
    assert opened_ is not None
    assert (opened_ / "hmz.toml").is_file()
    assert (opened_ / ENTRY).read_text() == flow.read_text()


def test_offered_lists_every_entry_point_however_deep(tmp_path: Path) -> None:
    assert offered(tmp_path / "nothing") == []
    flow_dir(tmp_path / "deep" / "down", "b", source("x", "y"), keys=("x", "y"))
    flow_file(tmp_path, "a")
    flow_file(tmp_path, "_private")
    flow_file(tmp_path / ".hidden", "c")
    (tmp_path / "plain").mkdir()
    (tmp_path / "notes.txt").write_text("")
    assert offered(tmp_path) == ["a", "b:x", "b:y"]


def test_held_skips_what_it_cannot_take_and_says_why(tmp_path: Path) -> None:
    flow_file(tmp_path, "a")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "hmz.toml").write_text("type = 1 = 2\n")
    twin = flow_file(tmp_path / "z", "a")
    (tmp_path / "far").mkdir()
    (tmp_path / "far" / "hmz.toml").write_text(
        'format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nurl = "git+https://h/r"\n'
    )
    (tmp_path / "verse").mkdir()
    (tmp_path / "verse" / "hmz.toml").write_text(
        'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "git+https://h/v"\n'
    )
    mine = held(tmp_path, mine=True)
    assert [said.id for _, said in mine.flows] == ["a"]
    assert [(at_.name, said.url) for at_, said in mine.refs] == [
        ("verse", "git+https://h/v")
    ]
    why = {one.at: one.why for one in mine.skipped}
    assert set(why) == {tmp_path / "broken", tmp_path / "far", twin.parent}
    assert "not TOML" in why[tmp_path / "broken"]
    assert "called a already" in why[twin.parent]
    theirs = held(tmp_path)
    assert theirs.refs == []
    assert (
        "not taken here"
        in {one.at: one.why for one in theirs.skipped}[tmp_path / "verse"]
    )


def test_within_looks_in_the_directory_a_place_keeps(places: Places) -> None:
    local = named(LOCAL)
    official = named(OFFICIAL)
    assert local is not None
    assert official is not None
    assert within(local, "zz_x") is None
    flow_file(places.mine, "zz_x")
    assert within(local, "zz_x") == Path(".hmz/flows/zz_x")
    assert within(official, "zz_ours") is None
    ours = flow_dir(kept(OFFICIAL), "zz_ours")
    assert within(official, "zz_ours") == ours.parent


def test_skipped_says_what_every_place_did_not_take(places: Places) -> None:
    (places.mine / "broken").mkdir(parents=True)
    (places.mine / "broken" / "hmz.toml").write_text("format = 0\n")
    ((whose, one),) = skipped()
    assert (whose, one.at) == (LOCAL, Path(".hmz/flows/broken"))
    assert "no type" in one.why


def test_pointed_lists_the_flowverse_refs_of_your_own(places: Places) -> None:
    at_ = places.yours / "team"
    at_.mkdir(parents=True)
    (at_ / "hmz.toml").write_text(
        'format = "0"\ntype = "ref"\n[ref]\nof = "flowverse"\nurl = "git+https://h/v"\n'
    )
    assert pointed() == [("team", "git+https://h/v")]


# ------------------------------------------------------------------------- finding


def test_a_bare_name_only_finds_user_and_installed_flows(places: Places) -> None:
    project = flow_dir(places.mine / "nested", "zz_both").parent
    assert find("zz_both") == ""
    with pytest.raises(FlowNotFound, match="@local/zz_both"):
        resolved("zz_both")
    installed = flow_dir(kept(OFFICIAL), "zz_both").parent
    assert find("zz_both") == str(installed.resolve())
    user = flow_dir(places.yours, "zz_both").parent
    assert find("zz_both") == str(user.resolve())
    assert find("@user/zz_both") == str(user.resolve())
    assert find("@local/zz_both:inner") == str(project.resolve())


@pytest.mark.parametrize(
    "name", ["zz_none", "@local/zz_none", "@nowhere/x", "a/b", "demo.py", "./zz_none"]
)
def test_find_is_empty_for_what_nothing_answers_to(places: Places, name: str) -> None:
    (places.project / "demo.py").write_text("")
    assert find(name) == ""


def test_find_takes_a_path_to_a_directory_or_an_archive(places: Places) -> None:
    whole = flow_dir(places.project / "work", "zz_dir").parent
    assert find("./work/zz_dir") == str(whole.resolve())
    assert find(f"{whole}:sub") == str(whole.resolve())
    archive = _tarred(whole, places.project)
    opened_ = Path(find(f"./{archive.name}"))
    assert (opened_ / "hmz.toml").read_text() == (whole / "hmz.toml").read_text()
    (places.project / "junk.tar.gz").write_text("not one")
    assert find("./junk.tar.gz") == ""


def test_at_is_a_flows_own_directory(places: Places) -> None:
    whole = flow_dir(places.mine, "zz_dir")
    assert at("@local/zz_dir") == str(whole.parent.resolve())
    assert at("zz_none") == ""


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("x", ""),
        ("x:sub", "sub"),
        ("@local/x:sub", "sub"),
        ("./a:b/c", ""),
        ("C:/x", ""),
    ],
)
def test_inside_is_the_name_after_the_colon(name: str, expected: str) -> None:
    assert inside(name) == expected


# -------------------------------------------------------------------------- offers


def test_offers_list_every_entry_point_by_its_name(places: Places) -> None:
    flow_dir(
        places.mine,
        "zz_multi",
        source("zz_b", "zz_a", doc="Does it."),
        keys=("zz_b", "zz_a"),
    )
    one = flow_file(places.mine, "zz_doc")
    (one.parent / "hmz.toml").write_text(
        manifest("zz_doc", module="zz_doc", description="The flow says.")
    )
    flow_file(places.mine, "zz_broken", "raise RuntimeError('no')\n")
    local = named(LOCAL)
    assert local is not None
    assert offers(local) == [
        Offer(LOCAL, "@local/zz_broken", ""),
        Offer(LOCAL, "@local/zz_doc", "The flow says."),
        Offer(LOCAL, "@local/zz_multi:zz_a", ""),
        Offer(LOCAL, "@local/zz_multi:zz_b", ""),
    ]


def test_found_lists_humanizes_own_first_and_yours_last(places: Places) -> None:
    flow_file(places.yours, "zz_yours")
    flow_file(places.mine, "zz_mine")
    assert [one.whose for one in found()] == [LOCAL, USER]
    flow_dir(kept(OFFICIAL), "zz_ours")
    listed = found()
    assert listed[0] == Offer(OFFICIAL, "zz_ours", "")
    assert listed[-2:] == [
        Offer(LOCAL, "@local/zz_mine", ""),
        Offer(USER, "@user/zz_yours", ""),
    ]


# ---------------------------------------------------------------------- resolving


def test_resolved_loads_the_flow_a_name_comes_to(places: Places) -> None:
    flow_dir(
        places.mine, "zz_r", source("zz_r", "zz_s", doc="Said."), keys=("zz_r", "zz_s")
    )
    flow = resolved("@local/zz_r:zz_s")
    assert (flow.name, flow.description, flow.ref) == ("zz_s", "Said.", "zz_r:zz_s")
    with pytest.raises(FlowNotFound, match="2 entry points, zz_r, zz_s"):
        resolved("@local/zz_r")


def test_resolved_fetches_a_repository_ref_on_this_thread(
    places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hmz.runtime.flowing import loading

    checkout = places.project / "checkout"
    flow_dir(checkout, "zz_far")

    def pinned(url: str, rev: str | None, *, theirs: bool) -> Path:
        del url, rev
        assert not theirs, "the user named it"
        return checkout

    monkeypatch.setattr(loading, "pinned", pinned)
    assert resolved("git+file:///srv/r#zz_far").name == "zz_far"


def test_resolved_says_why_a_name_is_not_there(places: Places) -> None:
    with pytest.raises(
        FlowNotFound, match="the official flowverse has not been fetched yet"
    ):
        resolved("zz_none")

    official = named(OFFICIAL)
    assert official is not None
    (official.at / ".git").mkdir(parents=True)
    verse(official.at)
    with pytest.raises(FlowNotFound) as no_reason:
        resolved("zz_none")
    assert str(no_reason.value).count(":") == 1
    flow_dir(official.at / "flows" / "deep", "zz_listed")
    with pytest.raises(FlowNotFound, match="not installed -- install it from /flow"):
        resolved("zz_listed")
    flow_file(places.mine, "zz_listed")
    with pytest.raises(FlowNotFound) as both:
        resolved("zz_listed")
    message = str(both.value)
    assert message.index("install it from /flow") < message.index("@local/zz_listed")
    flow_file(places.mine, "zz_old")
    with pytest.raises(FlowNotFound, match="is called @local/zz_old now"):
        resolved("local/zz_old")
    flow_dir(places.project, "zz_here")
    with pytest.raises(FlowNotFound, match=r"a path starts with \./"):
        resolved("zz_here")


def test_resolved_passes_on_a_module_missing_the_flow_named(places: Places) -> None:
    flow_file(places.mine, "zz_mod")
    with pytest.raises(FlowNotFound, match="no entry point 'zz_none'; it has zz_mod"):
        resolved("@local/zz_mod:zz_none")


def test_resolved_refuses_what_is_no_ref(places: Places) -> None:
    del places
    with pytest.raises(FlowRefError):
        resolved(":x")


def test_about_says_what_a_flow_says_about_itself(places: Places) -> None:
    flow_dir(places.mine, "zz_doc", source("zz_doc"))
    (places.mine / "zz_doc" / "hmz.toml").write_text(
        manifest("zz_doc", description="From the manifest.")
    )
    flow_dir(
        places.mine,
        "zz_own",
        source("zz_own", "zz_in", doc="From the flow."),
        keys=("zz_own", "zz_in"),
    )
    (places.mine / "zz_said").mkdir()
    (places.mine / "zz_said" / "__init__.py").write_text(source("zz_said", doc="No."))
    (places.mine / "zz_said" / "hmz.toml").write_text(
        manifest("zz_said") + 'description = "From the entry."\n'
    )
    flow_file(places.mine, "zz_bad", "raise RuntimeError('no')\n")
    assert about("@local/zz_doc") == "From the manifest."
    assert about("@local/zz_own:zz_own") == "From the flow."
    assert about("@local/zz_own:zz_in") == "From the flow."
    assert about("@local/zz_said") == "From the entry."
    assert about("@local/zz_bad") == ""
    assert about("zz_none") == ""


def test_shown_takes_the_entry_points_name_over_the_flows(places: Places) -> None:
    (places.mine / "zz_s").mkdir(parents=True)
    (places.mine / "zz_s" / "__init__.py").write_text(source("zz_s", doc="Flow."))
    (places.mine / "zz_s" / "hmz.toml").write_text(
        manifest("zz_s") + 'name = "Shown"\n'
    )
    assert shown(resolved("@local/zz_s")) == ("Shown", "Flow.")


# ---------------------------------------------------------------------------- fork


def _never_earlier(at: Path) -> bool:
    """Whether a workspace's `.hmz` is an earlier release's home: here, never."""
    del at
    return False


@pytest.fixture
def not_earlier(monkeypatch: pytest.MonkeyPatch) -> None:
    """No workspace here is an earlier release's home, which `migration` would say."""
    monkeypatch.setattr(_hmz_migration, "earlier_workspace", _never_earlier)


@pytest.mark.usefixtures("not_earlier")
def test_fork_copies_a_flow_into_this_project(places: Places) -> None:
    theirs = flow_dir(places.yours / "deep", "zz_f")
    (theirs.parent / "zz_helper.py").write_text("x = 1\n")
    (theirs.parent / RECORD).write_text("{}")
    copied, name = fork("@user/zz_f")
    assert name == "@local/zz_f"
    assert Path(copied) == Path(".hmz/flows/zz_f")
    assert (Path(copied) / ENTRY).read_text() == theirs.read_text()
    assert (Path(copied) / "hmz.toml").is_file()
    assert (Path(copied) / "zz_helper.py").is_file()
    assert not (Path(copied) / RECORD).exists()
    assert [one.name for one in places.mine.iterdir()] == ["zz_f"]
    assert find("@local/zz_f") == str(Path(copied).resolve())
    assert find("zz_f") == str(theirs.parent.resolve())


@pytest.mark.usefixtures("not_earlier")
def test_fork_names_the_copy_by_the_flows_id(places: Places, tmp_path: Path) -> None:
    flow_file(places.yours / "elsewhere", "zz_one")
    (places.yours / "elsewhere" / "zz_one").rename(places.yours / "renamed")
    copied, _ = fork("@user/zz_one", tmp_path / "into")
    assert Path(copied) == tmp_path / "into" / "zz_one"
    assert (Path(copied) / "zz_one.py").is_file()


@pytest.mark.usefixtures("not_earlier")
@pytest.mark.parametrize(
    ("make", "says"),
    [
        (False, "no flow called zz_g to copy"),
        (True, "already a flow of your own"),
    ],
)
def test_fork_refuses(places: Places, *, make: bool, says: str) -> None:
    if make:
        flow_dir(places.yours, "zz_g")
        flow_file(places.mine, "zz_g")
    with pytest.raises(ValueError, match=says):
        fork("@user/zz_g" if make else "zz_g")
