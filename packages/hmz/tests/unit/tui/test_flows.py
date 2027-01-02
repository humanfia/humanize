"""`hmz.tui.flows`: the pages of `/flow`, a flow reference, and what is said of one."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from hmz.tui.flows import refs
from hmz.tui.flows.menu import CATALOGUE, PICKED, ROLES, Lists, machine_of
from hmz.tui.flows.shelf import Listed, Shelf, Skipped
from hmz.tui.flows.wording import entries_of, passed_over
from hmz.tui.model.flows import Declaration
from hmz.tui.pick import flowsetup
from hmz.tui.pick.calls import LOCAL_DAEMON

if TYPE_CHECKING:
    from collections.abc import Mapping

GOAL = "github.com/humanfia/basic-flows/goal@v1.0.0"


def test_the_pages_are_named_as_on_the_screen() -> None:
    assert (CATALOGUE, PICKED, ROLES) == ("catalogue", "picked", "roles")


class _Rereads:
    def reread(self) -> None:
        """Drops what was read, as a sheet of flows does."""


def test_a_sheet_that_rereads_is_one_that_lists_flows() -> None:
    assert isinstance(_Rereads(), Lists)
    assert not isinstance(object(), Lists)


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


def test_the_catalogue_is_listed_as_the_daemon_answers_and_nothing_is_loaded() -> None:
    shelf = _Asked(
        {
            "catalog.list": {
                "catalog": "github.com/humanfia/flowverse",
                "flows": [
                    {
                        "id": "github.com/humanfia/basic-flows/goal",
                        "description": "Works to a goal.",
                        "versions": ["v1.1.0", "v1.0.0"],
                    }
                ],
                "skipped": [{"at": "flows/odd", "why": "no id"}],
            }
        }
    )

    assert shelf.catalogue() == [
        Listed(
            "github.com/humanfia/basic-flows/goal",
            "Works to a goal.",
            ("v1.1.0", "v1.0.0"),
        )
    ]
    assert shelf.skipped() == [Skipped("flows/odd", "no id")]
    # Asked once, and nothing but the catalogue.
    assert shelf.asked == [("catalog.list", {}, False)]


def test_a_daemon_not_answered_lists_nothing_and_says_why() -> None:
    shelf = _Asked({"catalog.list": OSError("no daemon")})

    assert shelf.catalogue() == []
    assert shelf.failed == "no daemon"


def test_setting_up_is_a_write_about_the_workspace() -> None:
    shelf = _Asked({"flows.setup": {}})

    shelf.setup("./flows/goal", {"agents": {}})

    assert shelf.asked == [
        (
            "flows.setup",
            {"agents": {}, "flow": "./flows/goal", "workspace": "/w"},
            True,
        )
    ]


def test_what_was_skipped_is_said_a_line_each_with_where_and_why() -> None:
    (said,) = passed_over([Skipped("flows/odd", "no id")])

    assert "Skipped flows/odd: no id" in said


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (".", "path"),
        ("..", "path"),
        ("./flows/goal", "path"),
        ("../goal:other", "path"),
        ("/srv/flows/goal", "path"),
        ("~/flows/goal", "path"),
        ("github.com/humanfia/basic-flows", "id"),
        (GOAL, "id"),
        ("git.test/team/flows//asks:main", "id"),
        ("localhost:8080/team/flows", "id"),
        ("goal", None),
        ("ralph_loop", None),
        ("team/goal", None),
        ("@official/goal", None),
        (":main", None),
        (".hidden/goal", None),
        ("git+https://git.test/team/flows", None),
    ],
)
def test_a_flow_is_named_by_a_path_or_an_id_and_by_nothing_else(
    text: str, kind: str | None
) -> None:
    """A `$` line names a flow by a path or an id."""
    assert refs.kind(text) == kind
    assert (text in refs.Named(tuple)) is (kind is not None)


def test_the_catalogue_a_dollar_offers_is_read_only_as_it_is_walked() -> None:
    read: list[str] = []

    def listed() -> tuple[str, ...]:
        read.append("read")
        return (GOAL,)

    named = refs.Named(listed)

    assert "./goal" in named
    assert read == []
    assert list(named) == [GOAL]
    assert read == ["read"]


def test_beside_the_key_that_loads_an_id_is_its_place_the_machine_and_what_runs() -> (
    None
):
    """Host, repository, directory, version, the machine, and who runs it."""
    said = refs.runs_there(GOAL, machine_of(LOCAL_DAEMON))

    assert "github.com" in said
    assert "repository humanfia/basic-flows" in said
    assert "directory goal" in said
    assert "version v1.0.0" in said
    assert "this machine" in said
    assert "as you, outside the sandbox" in said


def test_beside_the_key_that_loads_a_path_is_the_path_and_the_daemon_it_runs_on() -> (
    None
):
    """For a path, the path, and the machine by the daemon's name."""
    said = refs.runs_there("./flows/goal:other", machine_of("gpu-box"))

    assert "the path ./flows/goal" in said
    assert "gpu-box" in said
    assert "outside the sandbox" in said


def test_an_id_with_no_version_or_directory_says_its_root_and_default_branch() -> None:
    at = refs.place("git.test/team/flows")

    assert at == refs.Place(host="git.test", repository="team/flows")
    said = refs.runs_there("git.test/team/flows", "this machine")
    assert "its root" in said
    assert "its default branch" in said


def test_what_was_fetched_is_said_a_line_a_repository() -> None:
    """What an answer says was fetched is shown."""
    lines = refs.fetched(
        {
            "fetched": [
                {
                    "machine": "this machine",
                    "repository": "github.com/humanfia/basic-flows",
                    "version": "v1.0.0",
                    "commit": "a" * 40,
                    "before": "b" * 40,
                    "first": True,
                }
            ]
        }
    )

    (line,) = lines
    assert "github.com/humanfia/basic-flows at v1.0.0 is commit " + "a" * 40 in line
    assert "b" * 40 in line
    assert "outside the sandbox" in line
    assert refs.fetched({}) == []


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """This machine's daemon as `flows.get` asks it, keeping what it was asked."""
    asked: list[tuple[str, dict[str, Any]]] = []

    def rpc(_daemon: str, method: str, params: Any = None, **_: Any) -> Any:
        asked.append((method, dict(params or {})))
        loaded = bool((params or {}).get("load"))
        return {
            "name": "goal",
            "ref": f"{GOAL}:main",
            "description": "Works to a goal.",
            "entries": [
                {"key": "main", "name": "goal", "description": "Works to a goal."},
                {"key": "other", "name": "other", "description": ""},
            ],
            "resumable": True if loaded else None,
            "resumes": False if loaded else None,
            "resumed": "",
            "agents": [] if loaded else None,
            "envs": [] if loaded else None,
            "params": {} if loaded else None,
            "remembered": {"agents": {"worker": "claude/opus"}},
        }

    flowsetup.forget_declared()
    monkeypatch.setattr(flowsetup, "_rpc", rpc)
    monkeypatch.setattr(flowsetup, "_machine_wide", lambda _daemon: {"workspace": "/w"})
    return asked


def test_a_flow_picked_is_told_of_without_its_code_read(
    daemon: list[tuple[str, dict[str, Any]]],
) -> None:
    """No `flows.get` with `load` for a flow picked."""
    said = flowsetup.told(GOAL)

    assert isinstance(said, Declaration)
    assert not said.loaded
    assert said.remembered == {"agents": {"worker": "claude/opus"}}
    assert [key for key, _, _ in said.entries] == ["main", "other"]
    assert daemon == [("flows.get", {"workspace": "/w", "flow": GOAL})]
    lines = entries_of(said)
    assert lines[0] == "goal"
    assert any("other" in one for one in lines)


def test_a_flow_is_loaded_only_where_it_is_asked_to_load(
    daemon: list[tuple[str, dict[str, Any]]],
) -> None:
    """Loading is `flows.get` with `load`, asked apart from a flow told of."""
    flowsetup.told(GOAL)
    loaded = flowsetup.declaration(GOAL)

    assert isinstance(loaded, Declaration)
    assert loaded.loaded
    assert loaded.resumable
    assert daemon == [
        ("flows.get", {"workspace": "/w", "flow": GOAL}),
        ("flows.get", {"workspace": "/w", "flow": GOAL, "load": True}),
    ]
