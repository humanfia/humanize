"""`hmz.tui.flows`: the pages of `/flow`, and the questions it asks before it acts."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.tui.flows import (
    HOME,
    INSTALLED,
    VERSES,
    Fetches,
    Installed,
    Lists,
    Offer,
    Release,
    Removes,
    Shelf,
    offered,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


def test_the_pages_are_named_as_on_the_screen() -> None:
    assert (HOME, INSTALLED, VERSES) == ("home", "installed", "verses")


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
    assert (held.verse, held.listed, held.version) == ("theirs", "solo", "1.0.0")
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
    newest = index.newest("solo")
    assert newest is not None
    assert (newest.version, newest.ref, newest.ordered) == ("v1.1.0", "v1.1.0", True)
    assert index.release("solo", "main") == Release("solo", "main", "old")
    (skipped,) = index.skipped
    assert (skipped.at.name, skipped.why) == ("bad", "no name")


def test_installing_a_version_is_said_as_an_update_only_in_order() -> None:
    held = Installed("@t/x", "t", "x", "v1.0.0")
    assert offered(Release("x", "v1.1.0", ordered=True), held) == "Update to v1.1.0"
    assert offered(Release("x", "v0.9.0", ordered=True), held) == "Switch to v0.9.0"
    assert offered(Release("x", "main"), held) == "Switch to main"
    assert offered(Release("x", "v1.0.0", ordered=True), held) == "Installed"
    assert offered(Release("x", "current"), None) == "Install current"
    other = Installed("@t/x", "t", "x", "main")
    assert (
        offered(Release("x", "x-v2.0.0", ordered=True), other) == "Update to x-v2.0.0"
    )


def test_an_install_says_the_flows_it_came_to_beside_the_one_asked_for() -> None:
    needed = {"flow": "@theirs/x", "verse": "theirs", "id": "x", "version": "2.0.0"}
    solo = {
        "flow": "@theirs/solo",
        "verse": "theirs",
        "id": "solo",
        "version": "1.1.0",
    }
    shelf = _Asked(
        {
            "flowverses.list": _LISTED,
            "flowverses.install": {"said": "x", "installed": [needed, solo]},
        }
    )

    said, touched = shelf.install("theirs", "solo", "1.1.0")

    assert said == "@theirs/solo 1.1.0 is installed, with @theirs/x 2.0.0."
    assert touched == {"@theirs/solo", "@theirs/x"}
    assert shelf.asked[-1] == (
        "flowverses.install",
        {"flow": "@theirs/solo", "version": "1.1.0", "workspace": "/w"},
        True,
    )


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
        {"flows.fork": {"said": "s", "at": "/w/.hmz/flows/goal"}, "flows.setup": {}}
    )

    assert shelf.fork("goal") == "/w/.hmz/flows/goal"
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
