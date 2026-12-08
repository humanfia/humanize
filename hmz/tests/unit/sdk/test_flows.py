"""`hmz.sdk.Flows` and `Flowverses`: the flows and flowverses, asked of a daemon faked here."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, cast

import pytest

from hmz.model import Refused
from hmz.sdk import client as client_module
from hmz.sdk.families.flows import Flows as FlowsFamily
from hmz.sdk.families.flowverses import Flowverses as FlowversesFamily
from hmz.sdk.flows import Flows, Flowverses, Installed, Release

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.sdk.client import Client

#: One installed flow, as `flowverses.list` lists it.
REVIEW: dict[str, Any] = {
    "flow": "@team/review",
    "verse": "team",
    "name": "review",
    "listed": "review",
    "owner": "",
    "version": "1.0.0",
    "commit": "a" * 40,
    "repo": "alex/review-flow",
    "ref": "v1.0.0",
    "subdir": "review",
    "dependencies": {"lint": ">=1.0.0,<2.0.0"},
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
        },
        {
            "name": "team",
            "url": "https://example.com/team.git",
            "fetched": True,
            "fixed": False,
            "edited": True,
            "installed": 1,
        },
    ],
    "installed": [REVIEW],
    "updates": [{"flow": "@team/review", "from": "1.0.0", "to": "1.1.0"}],
}


def _release(version: str, **more: Any) -> dict[str, Any]:
    return {
        "name": "review",
        "owner": "",
        "version": version,
        "description": "Reviews.",
        "prerelease": "-" in version,
        "license": "MIT",
        "repo": "alex/review-flow",
        "ref": f"v{version}",
        "commit": "b" * 40,
        "subdir": "review",
        "dependencies": {},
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


def test_what_a_flow_declares_is_the_daemons_answer(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    declared: dict[str, Any] = {
        "name": "goal",
        "ref": "goal:goal",
        "description": "The task as a goal.",
        "resumable": True,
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
    assert flows.resumes("goal") is True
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
    one = daemon({"flows.fork": {"said": f"copied @team/review to {at}", "at": at}})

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
        "local",
        "user",
        "official",
        "team",
    ]
    mine = verses.find("local")
    assert mine is not None
    assert (mine.url, mine.fetched, mine.fixed) == ("", True, True)
    assert verses.find("nobody") is None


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

    added = Flowverses().add("alex/flowverse")

    assert added.name == "team"
    assert one.calls[-1] == ("flowverses.add", {"url": "alex/flowverse"})


def test_an_added_flowverse_named_is_the_one_of_that_name(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    one = daemon({"flowverses.list": KEPT, "flowverses.add": {**KEPT, "said": "x"}})

    assert Flowverses().add("alex/flowverse", "team").name == "team"
    assert one.calls[-1] == (
        "flowverses.add",
        {"url": "alex/flowverse", "name": "team"},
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


def test_an_install_answers_every_flow_it_came_to_the_one_asked_for_last(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    lint = {**REVIEW, "flow": "@team/lint", "name": "lint", "listed": "lint"}
    one = daemon(
        {"flowverses.install": {**KEPT, "said": "x", "touched": [lint, REVIEW]}}
    )

    touched = Flowverses().install("@team/review")

    assert [each.called for each in touched] == ["@team/lint", "@team/review"]
    assert touched[-1] == Installed(
        verse="team",
        name="review",
        version="1.0.0",
        commit="a" * 40,
        repo="alex/review-flow",
        ref="v1.0.0",
        subdir="review",
        dependencies={"lint": ">=1.0.0,<2.0.0"},
        skills={"https://example.com/skills": ["plot"]},
        owner="",
        called="@team/review",
    )
    assert touched[-1].listed == "review"
    assert one.calls == [("flowverses.install", {"flow": "@team/review"})]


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
    assert (newer.installed, newer.version) == (held, "1.1.0")


def test_an_index_is_every_release_and_what_did_not_read(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    said = {
        "name": "team",
        "url": "https://example.com/team.git",
        "fetched": True,
        "fixed": False,
        "edited": False,
        "flows": [
            {
                "listed": "review",
                "flow": "@team/review",
                "installed": "",
                "releases": [
                    _release("0.3.0-rc.1"),
                    _release("0.2.0"),
                    _release("0.1.0"),
                ],
            },
            {
                "listed": "alice/lint",
                "flow": "@team/alice/lint",
                "installed": "",
                "releases": [
                    _release(
                        "1.0.0", name="lint", owner="alice", repo="https://x.org/l"
                    )
                ],
            },
        ],
        "skipped": [{"at": "/i/flows/review/0.4.0/flow.yaml", "why": "short commit"}],
    }
    daemon({"flowverses.get": said})

    index = Flowverses().index("team")

    assert index.verse == "team"
    assert index.flows() == ["alice/lint", "review"]
    assert [one.version for one in index.versions("review")] == [
        "0.3.0-rc.1",
        "0.2.0",
        "0.1.0",
    ]
    newest = index.newest("review")
    assert newest is not None
    assert newest.version == "0.2.0"
    ranged = index.newest("review", ">=0.1.0,<0.2.0")
    assert ranged is not None
    assert ranged.version == "0.1.0"
    assert index.newest("review", ">=1.0.0") is None
    assert index.release("review", "0.2.0") == Release(
        name="review",
        version="0.2.0",
        description="Reviews.",
        repo="alex/review-flow",
        ref="v0.2.0",
        commit="b" * 40,
        subdir="review",
        license="MIT",
        dependencies={},
        owner="",
    )
    (theirs,) = index.versions("alice/lint")
    assert (theirs.listed, theirs.owned, theirs.url) == (
        "alice/lint",
        "",
        "https://x.org/l",
    )
    assert (newest.owned, newest.url) == ("alex", "https://github.com/alex/review-flow")
    (bad,) = index.skipped
    assert (bad.at.parent.name, bad.why) == ("0.4.0", "short commit")
    with pytest.raises(ValueError, match="not a version range"):
        index.newest("review", "soon")


def test_an_unknown_flowverse_has_an_empty_index(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    def refuses(_: dict[str, Any]) -> Any:
        raise Refused("There is no flowverse nobody.", code=404)

    daemon({"flowverses.get": refuses})

    index = Flowverses().index("nobody")

    assert (index.verse, index.releases, index.skipped) == ("nobody", (), ())


def test_a_flowverse_holds_the_flows_offered_under_its_name(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    daemon({"flows.list": _listed(), "flowverses.list": KEPT})
    verses = Flowverses(tmp_path)
    held = {one.name: one for one in verses.all()}

    assert [one.name for one in verses.holds(held["local"])] == ["@local/mine"]
    assert verses.holds(held["team"]) == []
