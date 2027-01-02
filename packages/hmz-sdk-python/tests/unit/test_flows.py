"""`hmz.sdk.Flows` and `Catalog`: the flows a program names, asked of a daemon faked here."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self, cast

import pytest

from hmz.sdk import Catalog, Flows, Hmz
from hmz.sdk import client as client_module
from hmz.sdk._internal.model import Refused
from hmz.sdk.families.catalog import Catalog as CatalogFamily
from hmz.sdk.families.flows import Flows as FlowsFamily
from hmz.sdk.families.hosts import Hosts as HostsFamily
from hmz.sdk.flows import CatalogFlow

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from hmz.sdk.client import Client

#: The id of a flow of the public catalogue.
GOAL = "github.com/humanfia/basic-flows/goal@v1.0.0"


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
    def catalog(self) -> CatalogFamily:
        return CatalogFamily(cast("Client", self))

    @property
    def hosts(self) -> HostsFamily:
        return HostsFamily(cast("Client", self))


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Any]], _Daemon]:
    def made(answers: dict[str, Any]) -> _Daemon:
        one = _Daemon(answers)

        def local(_: type[Client], **__: object) -> _Daemon:
            return one

        monkeypatch.setattr(client_module.Client, "local", classmethod(local))
        return one

    return made


def _declared(**more: Any) -> dict[str, Any]:
    return {
        "name": "goal",
        "ref": "github.com/humanfia/basic-flows/goal:main",
        "description": "The task as a goal.",
        "entries": [
            {"key": "main", "name": "Goal", "description": "The task as a goal."}
        ],
        "resumable": True,
        "resumes": False,
        "resumed": "",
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
        **more,
    }


@pytest.mark.parametrize("resumable", [True, False])
def test_what_a_flow_declares_is_asked_with_its_code_read(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path, resumable: bool
) -> None:
    one = daemon({"flows.get": _declared(resumable=resumable)})

    flows = Flows(tmp_path)
    declared = flows.declared(GOAL)

    assert [role.name for role in declared.agents] == ["worker"]
    assert [(one.key, one.name) for one in declared.entries] == [("main", "Goal")]
    assert flows.resumes(GOAL) is resumable
    assert one.calls[0] == (
        "flows.get",
        {"workspace": str(tmp_path), "flow": GOAL, "load": True},
    )


def test_a_flow_env_is_where_a_flow_is_read(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    one = daemon({"flows.get": _declared()})

    Flows(tmp_path).declared("./goal", "ssh@box/work")

    assert one.calls == [
        (
            "flows.get",
            {
                "workspace": str(tmp_path),
                "flow": "./goal",
                "flow_env": "ssh@box/work",
                "load": True,
            },
        )
    ]


def test_a_flow_env_made_as_it_opens_tells_nothing_before_a_start(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    unknown = _declared(
        unknown=True, resumable=None, agents=None, envs=None, params=None
    )
    daemon({"flows.get": unknown})

    with pytest.raises(Refused) as raised:
        Flows(tmp_path).declared(GOAL, "docker/work")
    assert raised.value.code == 409


def test_a_flow_the_daemon_refuses_is_refused_as_it_refused_it(
    daemon: Callable[[dict[str, Any]], _Daemon], tmp_path: Path
) -> None:
    def refuses(_: dict[str, Any]) -> Any:
        raise Refused("'goal' is no flow reference: write a path", code=400)

    daemon({"flows.get": refuses})

    with pytest.raises(Refused, match="no flow reference") as raised:
        Flows(tmp_path).declared("goal")
    assert raised.value.code == 400


def _going(
    name: str, depth: int, since: float, ident: int, parent: int | None
) -> dict[str, Any]:
    return {
        "ref": f"/w/{name}:main",
        "name": name,
        "depth": depth,
        "since": since,
        "id": ident,
        "parent": parent,
        "task": name,
        "resumable": depth == 1,
    }


def _host(calls: list[dict[str, Any]], kind: str = "flow") -> dict[str, Any]:
    return {
        "workspace": "/w",
        "slot": "",
        "state": "running",
        "run": 1,
        "kind": kind,
        "flow": "./a",
        "epic": "",
        "chat": "",
        "task": "t",
        "asking": [],
        "calls": calls,
    }


def test_the_running_calls_are_a_tree_each_made_by_its_own_epics_call(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    # Two epics, each numbering its calls from 1 and each parent an index into its own calls,
    # one keeping no journal at all; and a chat, which has none.
    first = [_going("a", 1, 1.0, 1, None), _going("a_inner", 2, 4.0, 2, 0)]
    second = [_going("c", 1, 3.0, 0, None), _going("c_inner", 2, 5.0, 0, 0)]
    daemon(
        {"hosts.running": {"running": [_host(first), _host([], "chat"), _host(second)]}}
    )

    a, c, a_inner, c_inner = Flows().running()

    assert [one.name for one in (a, c, a_inner, c_inner)] == [
        "a",
        "c",
        "a_inner",
        "c_inner",
    ]
    assert (a.parent, c.parent) == (None, None)
    assert a_inner.parent is a
    assert c_inner.parent is c
    assert (a_inner.depth, a_inner.since, a_inner.id) == (2, 4.0, 2)
    assert (a.resumable, a_inner.resumable) == (True, False)
    assert a.ref == "/w/a:main"


def test_a_catalogue_lists_its_flows_by_id_and_fetches_none(
    daemon: Callable[[dict[str, Any]], _Daemon],
) -> None:
    listed = {
        "catalog": "github.com/humanfia/flowverse",
        "flows": [
            {
                "id": "github.com/humanfia/basic-flows/goal",
                "description": "The task as a goal.",
                "versions": ["v1.1.0", "v1.0.0"],
            }
        ],
        "skipped": [{"at": "verse/broken", "why": "no id"}],
    }
    one = daemon({"catalog.list": [listed, listed]})

    assert Catalog().flows() == [
        CatalogFlow(
            "github.com/humanfia/basic-flows/goal",
            "The task as a goal.",
            ("v1.1.0", "v1.0.0"),
        )
    ]
    Catalog().flows("git.test/team/catalogue")
    assert one.calls == [
        ("catalog.list", {}),
        ("catalog.list", {"catalog": "git.test/team/catalogue"}),
    ]


def test_hmz_has_one_catalog_and_no_flowverses() -> None:
    hmz = Hmz()

    assert hmz.catalog is hmz.catalog
    assert isinstance(hmz.catalog, Catalog)
    assert not hasattr(hmz, "verses")
    assert not hasattr(hmz.flows, "verses")
    for gone in ("all", "about", "fork"):
        assert not hasattr(hmz.flows, gone), gone
