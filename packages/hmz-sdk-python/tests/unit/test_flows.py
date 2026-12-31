"""`hmz.sdk.Flows` and `Flowverses`: the flows and flowverses, asked of a daemon faked here."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast

import pytest

from hmz.sdk import client as client_module
from hmz.sdk._internal.model import Refused
from hmz.sdk._internal.model.verses import tilded
from hmz.sdk.families.flows import Flows as FlowsFamily
from hmz.sdk.families.flowverses import Flowverses as FlowversesFamily
from hmz.sdk.flows import Entry, Flows, Flowverses, Installed, Listed, Version

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sdk.client import Client

#: One installed flow, as `flowverses.list` lists it.
REVIEW: dict[str, Any] = {
    "flow": "@team/review",
    "verse": "team",
    "id": "review",
    "version": "v1.0.0",
    "commit": "a" * 40,
    "url": "git+https://example.com/flows#review",
    "path": "review",
    "skills": {"https://example.com/skills": ["plot"]},
}

#: Every flowverse, as `flowverses.list` answers it: `official` and one added.
KEPT: dict[str, Any] = {
    "verses": [
        {
            "name": "official",
            "url": "https://github.com/humanfia/flowverse",
            "fetched": True,
            "fixed": True,
            "edited": False,
            "installed": 0,
            "error": "",
            "source": "git",
            "origin": "builtin",
        },
        {
            "name": "team",
            "url": "https://example.com/team.git",
            "fetched": True,
            "fixed": False,
            "edited": True,
            "installed": 1,
            "error": "",
            "source": "git",
            "origin": "workspace",
        },
    ],
    "installed": [REVIEW],
    "updates": [{"flow": "@team/review", "from": "v1.0.0", "to": "v1.1.0"}],
    "skipped": [{"at": "/w/.hmz/flows/deep/team", "why": "taken"}],
}


def _version(version: str, **more: Any) -> dict[str, Any]:
    return {
        "version": version,
        "semver": version.startswith("v"),
        "prerelease": "-" in version,
        "ref": version,
        "commit": "b" * 40,
        **more,
    }


class _Daemon:
    """A daemon's answers, by method: a value, or what makes one of the call's params."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = 0

    def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        self.calls.append((method, params))
        said: Any = self.answers[method]
        if isinstance(said, list):
            said = cast("list[Any]", said).pop(0)
        return said(params) if callable(said) else said

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.closed += 1

    @property
    def flows(self) -> FlowsFamily:
        return FlowsFamily(cast("Client", self))

    @property
    def flowverses(self) -> FlowversesFamily:
        return FlowversesFamily(cast("Client", self))


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Any]], _Daemon]:
    def made(answers: dict[str, Any]) -> _Daemon:
        one = _Daemon(answers)

        def local(_: type[Client], **__: object) -> _Daemon:
            return one

        monkeypatch.setattr(client_module.Client, "local", classmethod(local))
        return one

    return made


def _listed(**more: Any) -> dict[str, Any]:
    return {
        "flows": [
            {"whose": "official", "name": "goal", "about": "The task as a goal."},
            {"whose": "local", "name": "@local/mine", "about": ""},
        ],
        "flow": "goal",
        "running": [],
        **more,
    }


def test_the_flows_on_offer_are_the_daemons_for_the_workspace_as_a_whole_path(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    one = daemon({"flows.list": _listed()})

    flows = Flows(tmp_path)

    assert [(each.whose, each.name) for each in flows.all()] == [
        ("official", "goal"),
        ("local", "@local/mine"),
    ]
    assert flows.about("goal") == "The task as a goal."
    assert flows.about("nothing") == ""
    assert one.calls[0] == ("flows.list", {"workspace": str(tmp_path)})
    assert one.closed == 3


def test_no_workspace_is_the_current_directory(
    daemon: Callable[[dict[str, Any]], _Daemon],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = daemon({"flows.list": _listed()})
    monkeypatch.chdir(tmp_path)

    Flows().all()

    assert one.calls == [("flows.list", {"workspace": str(Path.cwd())})]


@pytest.mark.parametrize("resumable", [True, False])
def test_what_a_flow_declares_is_the_daemons_answer(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path, resumable: bool
) -> None:
    declared: dict[str, Any] = {
        "name": "goal",
        "ref": "goal:goal",
        "description": "The task as a goal.",
        "resumable": resumable,
        "resumes": False,
        "agents": [
            {
                "name": "worker",
                "required": True,
                "auto": False,
                "harness": "",
                "permission": {},
                "skills": [],
                "clis": ["claude"],
            }
        ],
        "envs": [],
        "params": {"properties": {}},
        "remembered": {},
    }
    one = daemon({"flows.get": declared})

    flows = Flows(tmp_path)

    assert [role.name for role in flows.declared("goal").agents] == ["worker"]
    assert flows.resumes("goal") is resumable
    assert one.calls[0] == ("flows.get", {"name": "goal", "workspace": str(tmp_path)})


def test_a_flow_not_on_offer_is_refused_as_the_daemon_refused_it(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    def refuses(_: dict[str, Any]) -> Any:
        raise Refused("nothing is not a flow on offer here.", code=404)

    daemon({"flows.get": refuses})

    with pytest.raises(Refused, match="not a flow on offer") as raised:
        Flows(tmp_path).declared("nothing")
    assert raised.value.code == 404


def test_a_fork_answers_where_the_copy_is(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    at = str(tmp_path / ".hmz" / "flows" / "review")
    one = daemon(
        {
            "flows.fork": {
                "said": f"copied @team/review to {at}",
                "at": at,
                "name": "@local/review",
            }
        }
    )

    assert Flows(tmp_path).fork("@team/review") == at
    assert one.calls == [
        ("flows.fork", {"workspace": str(tmp_path), "flow": "@team/review"})
    ]


def _going(
    name: str, depth: int, since: float, ident: int, parent: int | None
) -> dict[str, Any]:
    return {
        "ref": f"{name}:{name}",
        "name": name,
        "depth": depth,
        "since": since,
        "id": ident,
        "parent": parent,
        "task": name,
        "resumable": depth == 1,
    }


def test_the_running_calls_are_a_tree_each_made_by_its_own_epics_call(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    # Two epics, each numbering its calls from 1, and one keeping no journal at all.
    going = [
        _going("a", 1, 1.0, 1, None),
        _going("b", 1, 2.0, 1, None),
        _going("c", 1, 3.0, 0, None),
        _going("b_inner", 2, 4.0, 2, 1),
        _going("c_inner", 2, 5.0, 0, 2),
    ]
    daemon({"flows.list": _listed(running=going)})

    a, b, c, b_inner, c_inner = Flows(tmp_path).running()

    assert [one.name for one in (a, b, c, b_inner, c_inner)] == [
        "a",
        "b",
        "c",
        "b_inner",
        "c_inner",
    ]
    assert (a.parent, b.parent, c.parent) == (None, None, None)
    assert b_inner.parent is b
    assert c_inner.parent is c
    assert (b_inner.depth, b_inner.since, b_inner.id) == (2, 4.0, 2)
    assert (b.resumable, b_inner.resumable) == (True, False)


def test_every_flowverse_ends_with_the_two_of_your_own(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    daemon({"flowverses.list": KEPT})
    verses = Flowverses()

    assert [one.name for one in verses.all()] == ["official", "team", "local", "user"]
    assert [one.name for one in verses.nearest()] == [
        "user",
        "official",
        "team",
    ]
    mine = verses.find("local")
    assert mine is not None
    assert (mine.url, mine.fetched, mine.fixed) == ("", True, True)
    assert verses.find("nobody") is None
    team = verses.find("team")
    assert team is not None
    assert (team.source, team.origin) == ("git", "workspace")
    assert [(str(one.at), one.why) for one in verses.skipped()] == [
        ("/w/.hmz/flows/deep/team", "taken")
    ]


def test_a_clone_is_edited_as_the_daemon_says_and_yours_never(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    daemon({"flowverses.list": KEPT})
    verses = Flowverses()
    held = {one.name: one for one in verses.all()}

    assert verses.edited(held["team"]) is True
    assert verses.edited(held["official"]) is False
    assert verses.edited(held["user"]) is False


def test_where_a_flowverse_came_from_is_said_with_nothing_signed_in(
    daemon: Callable[[dict[str, Any]], _Daemon],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    daemon({"flowverses.list": KEPT})
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    verses = Flowverses()
    held = {one.name: one for one in verses.all()}

    assert verses.plain("https://x:secret@example.com/a") == "https://***@example.com/a"
    assert verses.whence(held["team"]) == "https://example.com/team.git"
    assert verses.whence(held["local"]) == "your own flows in .hmz/flows"
    assert verses.whence(held["user"]) == "your own flows in ~/data/hmz/flows"
    nowhere = held["team"].__class__("lost", "", True, False, False, 0)
    assert verses.whence(nowhere) == "-"
    assert verses.whence(nowhere, "") == ""


def test_an_added_flowverse_is_the_one_the_list_did_not_hold(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    before = {**KEPT, "verses": KEPT["verses"][:1]}
    one = daemon({"flowverses.list": before, "flowverses.add": {**KEPT, "said": "x"}})

    added = Flowverses().add("/srv/flowverse")

    assert added.name == "team"
    assert one.calls[-1] == (
        "flowverses.add",
        {"url": "/srv/flowverse", "workspace": str(Path.cwd())},
    )


def test_an_added_flowverse_named_is_the_one_of_that_name(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    one = daemon({"flowverses.list": KEPT, "flowverses.add": {**KEPT, "said": "x"}})

    assert Flowverses().add("git+https://x/flowverse", "team").name == "team"
    assert one.calls[-1] == (
        "flowverses.add",
        {
            "url": "git+https://x/flowverse",
            "name": "team",
            "workspace": str(Path.cwd()),
        },
    )


def test_a_fetch_answers_the_flowverse_fetched(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    daemon({"flowverses.fetch": {**KEPT, "said": "fetched team"}})

    assert Flowverses().fetch("team").url == "https://example.com/team.git"


def test_a_removal_says_whether_there_was_one(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    gone = {**KEPT, "verses": KEPT["verses"][:1], "said": "removed team"}
    daemon({"flowverses.list": [KEPT, KEPT], "flowverses.remove": [gone, KEPT]})
    verses = Flowverses()

    assert verses.remove("team") is True
    assert verses.remove("nobody") is False


def test_an_install_answers_the_flow_installed(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    one = daemon({"flowverses.install": {**KEPT, "said": "x", "touched": [REVIEW]}})

    touched = Flowverses().install("@team/review")

    assert touched == [
        Installed(
            verse="team",
            id="review",
            version="v1.0.0",
            commit="a" * 40,
            url="git+https://example.com/flows#review",
            path="review",
            skills={"https://example.com/skills": ["plot"]},
            called="@team/review",
        )
    ]
    assert one.calls == [
        ("flowverses.install", {"flow": "@team/review", "workspace": str(Path.cwd())})
    ]


def test_an_uninstall_says_whether_it_was_installed(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    gone: dict[str, Any] = {
        **KEPT,
        "installed": [],
        "updates": [],
        "said": "uninstalled",
    }
    daemon({"flowverses.list": [KEPT, KEPT], "flowverses.uninstall": [gone, KEPT]})
    verses = Flowverses()

    assert verses.uninstall("@team/review") is True
    assert verses.uninstall("@team/review") is False


def test_what_is_installed_and_what_is_newer(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    daemon({"flowverses.list": KEPT})
    verses = Flowverses()

    (held,) = verses.installed()
    (newer,) = verses.updates()

    assert held.called == "@team/review"
    assert (newer.installed, newer.version) == (held, "v1.1.0")


def test_an_index_is_every_version_and_what_did_not_read(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    said = {
        "name": "team",
        "url": "https://example.com/team.git",
        "fetched": True,
        "fixed": False,
        "edited": False,
        "error": "",
        "flows": [
            {
                "id": "review",
                "flow": "@team/review",
                "kind": "ref",
                "name": "Review",
                "description": "Reviews.",
                "url": "git+https://example.com/flows#review",
                "path": "",
                "installed": "",
                "default": "v0.2.0",
                "versions": [
                    _version("v0.3.0-rc.1"),
                    _version("v0.2.0"),
                    _version("main"),
                ],
            },
            {
                "id": "held",
                "flow": "@team/held",
                "kind": "flow",
                "name": "held",
                "description": "",
                "url": "https://example.com/team.git",
                "path": "flows/held",
                "installed": "current",
                "default": "current",
                "versions": [_version("current", ref="", commit="")],
                "entries": [
                    {"key": "x", "name": "Ex", "description": "Does x."},
                    {"key": "y", "name": "", "description": ""},
                ],
            },
        ],
        "skipped": [{"at": "/i/flows/broken", "why": "not TOML"}],
    }
    daemon({"flowverses.get": said})

    index = Flowverses().index("team")

    assert index.verse == "team"
    assert index.error == ""
    assert [one.id for one in index.flows] == ["review", "held"]
    review = index.find("review")
    assert review is not None
    assert [one.version for one in review.versions] == ["v0.3.0-rc.1", "v0.2.0", "main"]
    assert review.default() == Version(
        "v0.2.0", semver=True, prerelease=False, ref="v0.2.0", commit="b" * 40
    )
    assert review.version("main") == Version(
        "main", semver=False, prerelease=False, ref="main", commit="b" * 40
    )
    assert index.find("held") == Listed(
        id="held",
        kind="flow",
        name="held",
        description="",
        url="https://example.com/team.git",
        path="flows/held",
        versions=(Version("current", semver=False, prerelease=False),),
        chosen="current",
        entries=(Entry("x", "Ex", "Does x."), Entry("y")),
    )
    assert review.entries == ()
    assert index.find("nothing") is None
    (bad,) = index.skipped
    assert (bad.at.name, bad.why) == ("broken", "not TOML")


def test_an_unknown_flowverse_has_an_empty_index(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    def refuses(_: dict[str, Any]) -> Any:
        raise Refused("There is no flowverse nobody.", code=404)

    daemon({"flowverses.get": refuses})

    index = Flowverses().index("nobody")

    assert (index.verse, index.flows, index.skipped, index.error) == (
        "nobody",
        (),
        (),
        "",
    )


def test_a_flowverse_holds_the_flows_offered_under_its_name(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    daemon({"flows.list": _listed(), "flowverses.list": KEPT})
    verses = Flowverses(tmp_path)
    held = {one.name: one for one in verses.all()}

    assert [one.name for one in verses.holds(held["local"])] == ["@local/mine"]
    assert verses.holds(held["team"]) == []


@pytest.mark.parametrize(
    ("at", "home", "expected"),
    [
        ("/home/me/kept/flows", "/home/me", "~/kept/flows"),
        ("/home/me", "/home/me", "/home/me"),
        ("/srv/flows", "/home/me", "/srv/flows"),
        ("/home/me/flows", "~", "/home/me/flows"),
    ],
)
def test_a_path_under_the_home_directory_is_written_from_a_tilde(
    at: str, home: str, expected: str
) -> None:
    assert tilded(Path(at), Path(home)) == expected
