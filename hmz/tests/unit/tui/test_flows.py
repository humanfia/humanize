"""`hmz.tui.flows`: the pages of `/flow`, and the questions it asks before it acts."""

from __future__ import annotations

from pathlib import PurePath
from typing import TYPE_CHECKING, Any

import pytest

from hmz.tui.flows.menu import HOME, INSTALLED, VERSE, VERSES, VERSIONS, Lists
from hmz.tui.flows.questions import Fetches, Removes
from hmz.tui.flows.shelf import (
    Flowverse,
    Installed,
    Listed,
    Offer,
    Shelf,
    Skipped,
    Version,
    newer,
    source_of,
)
from hmz.tui.flows.wording import (
    about_flow,
    offered,
    origin_said,
    passed_over,
    standing,
    version_marks,
    where_cut,
    where_from,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


def test_the_pages_are_named_as_on_the_screen() -> None:
    assert (HOME, INSTALLED, VERSES, VERSE, VERSIONS) == (
        "home",
        "installed",
        "verses",
        "verse",
        "versions",
    )


class _Rereads:
    def reread(self) -> None:
        """Drops what was read, as a sheet of flows does."""


def test_a_sheet_that_rereads_is_one_that_lists_flows() -> None:
    assert isinstance(_Rereads(), Lists)
    assert not isinstance(object(), Lists)


@pytest.mark.parametrize(
    ("flows", "about"),
    [
        (0, ""),
        (1, "1 installed flow goes with it."),
        (3, "3 installed flows go with it."),
    ],
)
def test_removing_a_flowverse_says_what_goes_with_it(flows: int, about: str) -> None:
    asked = Removes("@mine", flows)

    assert asked.asked == "Remove @mine and every flow installed out of it?"
    assert asked.about == about
    assert [key for key, _, _ in asked.rows()] == ["yes", "no"]


def test_adding_a_flowverse_asks_where_it_is_then_what_to_call_it() -> None:
    form = Fetches()

    repository, name = form.asked()

    assert (repository.held, repository.needed) == ("repository", True)
    assert (name.held, name.needed) == ("name", False)
    assert form.done_about() == (
        "fetches the flowverse; flows are installed from it next"
    )


class _Asked(Shelf):
    """A shelf whose daemon answers what the test says, keeping what it was asked."""

    def __init__(self, answers: dict[str, Any]) -> None:
        super().__init__(workspace="/w")
        self.answers = answers
        self.asked: list[tuple[str, dict[str, Any], bool]] = []

    def asks(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        *,
        writes: bool = False,
    ) -> dict[str, Any]:
        self.asked.append((method, dict(params or {}), writes))
        said = self.answers[method]
        if isinstance(said, Exception):
            raise said
        return said


_LISTED: dict[str, Any] = {
    "verses": [
        {"name": "official", "url": "https://x/fv", "fetched": True, "fixed": True},
        {"name": "theirs", "url": "", "fetched": False, "edited": True},
        {"name": "local", "url": "", "fetched": True, "fixed": True},
    ],
    "installed": [
        {
            "flow": "@theirs/solo",
            "verse": "theirs",
            "id": "solo",
            "version": "1.0.0",
        }
    ],
    "updates": [{"flow": "@theirs/solo", "from": "1.0.0", "to": "1.1.0"}],
}


def test_what_the_shelf_lists_is_what_the_daemon_answers() -> None:
    shelf = _Asked(
        {
            "flows.list": {
                "flows": [{"whose": "theirs", "name": "@theirs/solo", "about": "one"}],
                "flow": "",
            },
            "flowverses.list": _LISTED,
        }
    )

    (offer,) = shelf.all()
    held = shelf.held(offer)

    assert offer == Offer("@theirs/solo", "theirs", "one")
    assert held is not None
    assert (held.verse, held.id, held.version) == ("theirs", "solo", "1.0.0")
    assert shelf.newer(offer) == "1.1.0"
    assert [one.name for one in shelf.verses()] == ["official", "theirs"]
    assert shelf.verses()[1].edited
    assert shelf.asked[0] == ("flows.list", {"workspace": "/w"}, False)


def test_an_index_lists_versions_as_the_daemon_orders_them_and_its_default() -> None:
    shelf = _Asked(
        {
            "flowverses.get": {
                "name": "theirs",
                "error": "",
                "flows": [
                    {
                        "id": "solo",
                        "description": "old",
                        "default": "v1.1.0",
                        "versions": [
                            {
                                "version": "v2.0.0-rc.1",
                                "semver": True,
                                "prerelease": True,
                            },
                            {"version": "v1.1.0", "semver": True, "ref": "v1.1.0"},
                            {"version": "main", "semver": False},
                        ],
                    }
                ],
                "skipped": [{"at": "/i/flows/bad", "why": "no name"}],
            }
        }
    )

    index = shelf.index("theirs")

    assert index.flows() == ["solo"]
    assert [one.version for one in index.versions("solo")] == [
        "v2.0.0-rc.1",
        "v1.1.0",
        "main",
    ]
    default = index.default("solo")
    assert default is not None
    assert (default.version, default.ref, default.semver) == ("v1.1.0", "v1.1.0", True)
    assert index.version("solo", "main") == Version("solo", "main")
    found = index.find("solo")
    assert found is not None
    assert (found.name, found.description, found.kind) == ("solo", "old", "flow")
    (skipped,) = index.skipped
    assert (skipped.at.name, skipped.why) == ("bad", "no name")


def test_installing_a_version_is_said_as_an_update_only_in_order() -> None:
    held = Installed("@t/x", "t", "x", "v1.0.0")
    assert offered(Version("x", "v1.1.0", semver=True), held) == "Update to v1.1.0"
    assert offered(Version("x", "v0.9.0", semver=True), held) == "Switch to v0.9.0"
    assert offered(Version("x", "main"), held) == "Switch to main"
    assert offered(Version("x", "v1.0.0", semver=True), held) == "Installed"
    assert offered(Version("x", "current"), None) == "Install current"
    # A flow installed at another tag was asked for by name: nothing is an update of it.
    other = Installed("@t/x", "t", "x", "main")
    assert offered(Version("x", "x-v2.0.0", semver=True), other) == "Switch to x-v2.0.0"


def test_a_prerelease_is_an_update_only_of_a_prerelease() -> None:
    rc = Version("x", "v2.0.0-rc.1", semver=True, prerelease=True)

    assert not newer(rc, Installed("@t/x", "t", "x", "v1.0.0"))
    assert newer(rc, Installed("@t/x", "t", "x", "v1.0.0-rc.1"))
    assert not newer(rc, None)


def test_an_install_says_the_version_the_daemon_installed() -> None:
    solo = {
        "flow": "@theirs/solo",
        "verse": "theirs",
        "id": "solo",
        "version": "v1.1.0",
    }
    shelf = _Asked({"flowverses.install": {"said": "x", "installed": [solo]}})

    said, touched = shelf.install("theirs", "solo", "")

    assert said == "@theirs/solo v1.1.0 is installed."
    assert touched == {"@theirs/solo"}
    assert shelf.asked[-1] == (
        "flowverses.install",
        {"flow": "@theirs/solo", "version": "", "workspace": "/w"},
        True,
    )


@pytest.mark.parametrize(
    ("url", "kind", "said"),
    [
        ("git+https://h/r", "git", "git git+https://h/r"),
        ("https://h/v.tar.gz", "archive", "archive https://h/v.tar.gz"),
        ("/srv/verse", "local", "local /srv/verse"),
        ("", "", "no ref names it any more"),
    ],
)
def test_where_a_flowverse_is_is_said_by_the_kind_of_its_url(
    url: str, kind: str, said: str
) -> None:
    assert source_of(url) == kind
    assert where_from(url) == said
    # The daemon's word for where a flowverse comes from is said over what its URL looks like.
    assert where_from(url, "archive") == (f"archive {url}" if url else said)


@pytest.mark.parametrize(
    ("origin", "said"),
    [
        ("builtin", "Humanize’s own"),  # noqa: RUF001 -- the page's
        ("workspace", "named in this workspace"),
        ("user", "named in your flows"),
        ("", ""),
    ],
)
def test_who_named_a_flowverse_is_said_as_the_daemon_says_it(
    origin: str, said: str
) -> None:
    one = Flowverse("v", "/x", fetched=True, fixed=False, source="local", origin=origin)
    assert origin_said(one) == said


@pytest.mark.parametrize(
    ("one", "state"),
    [
        (Flowverse("v", "", fetched=False, fixed=False, error="gone"), "no origin"),
        (Flowverse("v", "/x", fetched=False, fixed=False, error="nothing"), "broken"),
        (Flowverse("v", "git+u", fetched=False, fixed=False), "not fetched"),
        (Flowverse("v", "git+u", fetched=True, fixed=False, edited=True), "edited"),
        (Flowverse("v", "git+u", fetched=True, fixed=False), "fetched"),
    ],
)
def test_how_a_flowverse_stands(one: Flowverse, state: str) -> None:
    assert standing(one) == state


def test_a_versions_marks_say_installed_update_default_and_kind() -> None:
    v1 = Version("x", "v1.0.0", semver=True, ref="v1.0.0", commit="abcdef0123456789")
    v2 = Version("x", "v1.1.0", semver=True)
    other = Version("x", "nightly")
    rc = Version("x", "v2.0.0-rc.1", semver=True, prerelease=True)
    ref = Listed("x", "@t/x", "ref", versions=(rc, v2, v1, other))
    held = Installed("@t/x", "t", "x", "v1.0.0")

    assert version_marks(v1, held, default=v2, listed=ref) == ["✔ Installed"]
    assert version_marks(v2, held, default=v2, listed=ref) == ["↑ update", "default"]
    assert version_marks(rc, held, default=v2, listed=ref) == ["prerelease"]
    assert version_marks(other, held, default=v2, listed=ref) == ["other tag"]
    pinned = Listed("x", "@t/x", "ref", url="git+https://h/r@nightly#x")
    assert version_marks(other, None, listed=pinned) == ["pinned"]
    unpinned = Listed("x", "@t/x", "ref", url="git+https://u@h/r", versions=(other,))
    assert version_marks(other, None, listed=unpinned) == ["other tag"]
    held_here = Listed("x", "@t/x", "flow", versions=(Version("x", "current"),))
    assert version_marks(held_here.versions[0], None, listed=held_here) == []
    assert where_cut(v1) == ["v1.0.0", "abcdef012345"]


def test_what_was_skipped_is_said_a_line_each_with_where_and_why() -> None:
    lines = passed_over(
        [
            Skipped(PurePath("/i/bad"), "no id"),
            Skipped(PurePath("/u/flows/odd"), "type unknown", "user"),
        ]
    )

    assert len(lines) == 2
    assert "Skipped /i/bad: no id" in lines[0]
    assert "Skipped user: /u/flows/odd: type unknown" in lines[1]


def test_a_flow_is_said_with_where_it_is_its_default_and_its_entry_points() -> None:
    shelf = _Asked(
        {
            "flows.list": {
                "flows": [
                    {"whose": "t", "name": "@t/pair:plan", "about": "Plans."},
                    {"whose": "t", "name": "@t/pair:build", "about": ""},
                    {"whose": "t", "name": "@t/pairs", "about": "Another."},
                ],
                "skipped": [{"whose": "t", "at": "/i/x", "why": "bad"}],
            }
        }
    )
    pair = Listed(
        "pair",
        "@t/pair",
        "flow",
        "Pair",
        "Two of them.",
        "/v",
        "/v/flows/pair",
        "current",
        (Version("pair", "current"),),
    )
    ref = Listed("r", "@t/r", "ref", "r", "", "git+https://h/r")

    said = about_flow(pair, shelf)
    assert said[0] == "[b]Pair[/]  Two of them."
    assert "Held in the flowverse at /v/flows/pair" in said
    assert "Default version: current" in said
    assert said[-3:] == [
        "Entry points:",
        "  plan  [$text-muted]Plans.[/]",
        "  build",
    ]
    assert about_flow(ref) == [
        "A ref to git git+https://h/r",
        "No default version; pick one to install.",
    ]
    # Not installed: the entry points its hmz.toml declares, as the flowverse lists them.
    declared = Listed(
        "d",
        "@t/d",
        "ref",
        url="git+https://h/d",
        entries=(("x", "Ex", "Does x."), ("y", "", "")),
    )
    assert about_flow(declared, shelf)[-3:] == [
        "Entry points:",
        "  x  [$text-muted]Ex · Does x.[/]",
        "  y",
    ]
    assert [one.why for one in shelf.skipped()] == ["bad"]


def test_a_flowverse_added_is_named_by_what_the_daemon_lists_new() -> None:
    mine = {"name": "mine", "url": "u", "fetched": True}
    shelf = _Asked(
        {
            "flowverses.list": _LISTED,
            "flowverses.add": {"verses": [*_LISTED["verses"], mine]},
        }
    )

    assert shelf.add("owner/mine") == ("Fetched mine.", "mine")
    assert shelf.asked[-1] == (
        "flowverses.add",
        {"url": "owner/mine", "name": "", "workspace": "/w"},
        True,
    )


def test_copying_and_setting_up_are_writes_about_the_workspace() -> None:
    shelf = _Asked(
        {
            "flows.fork": {
                "said": "s",
                "at": "/w/.hmz/flows/goal",
                "name": "@local/goal",
            },
            "flows.setup": {},
        }
    )

    assert shelf.fork("goal") == ("/w/.hmz/flows/goal", "@local/goal")
    shelf.setup("goal", {"agents": {"a": "claude/m:high"}, "budget": {"cost": 1}})

    assert shelf.asked == [
        ("flows.fork", {"flow": "goal", "workspace": "/w"}, True),
        (
            "flows.setup",
            {
                "agents": {"a": "claude/m:high"},
                "budget": {"cost": 1},
                "flow": "goal",
                "workspace": "/w",
            },
            True,
        ),
    ]


def test_a_daemon_not_answered_lists_nothing_and_says_why() -> None:
    gone = OSError("no daemon")
    shelf = _Asked({"flowverses.list": gone, "flowverses.uninstall": gone})

    assert shelf.verses() == []
    assert shelf.installs() == {}
    assert shelf.failed == "no daemon"
    with pytest.raises(OSError, match="no daemon"):
        shelf.uninstall("theirs", "solo")
