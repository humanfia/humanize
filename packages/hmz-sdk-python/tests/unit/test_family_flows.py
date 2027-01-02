"""`client.flows`, `catalog`, `workspaces` and `paths`: typed calls through a mocked client."""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

from hmz.sdk.families.catalog import Catalog, Listed, Passed
from hmz.sdk.families.flows import (
    Account,
    AgentRole,
    EnvRole,
    Flows,
    Model,
)
from hmz.sdk.families.flows import (
    Entry as FlowEntry,
)
from hmz.sdk.families.hosts import Hosts
from hmz.sdk.families.paths import Entry, Paths
from hmz.sdk.families.workspaces import Workspace, Workspaces

DECLARED: dict[str, Any] = {
    "name": "tells",
    "ref": "/w/tells:main",
    "description": "Tells a story.",
    "entries": [{"key": "main", "name": "", "description": "Tells a story."}],
    "resumable": True,
    "resumes": False,
    "agents": [
        {
            "name": "teller",
            "required": True,
            "auto": False,
            "harness": "",
            "permission": {"preset": "read-only", "network": False, "granular": []},
            "skills": ["plot"],
            "clis": ["claude"],
        }
    ],
    "envs": [
        {
            "name": "workspace",
            "required": True,
            "auto": True,
            "cpu": None,
            "memory": None,
            "gpu": None,
            "image": None,
        }
    ],
    "params": {"properties": {"rounds": {"type": "integer", "default": 3}}},
    "remembered": {"agents": {"teller": "claude/opus"}, "budget": {"cost": 5}},
}

KNOWN: dict[str, Any] = {
    "here": "/here",
    "workspaces": [
        {
            "path": "/here",
            "name": "here",
            "epics": 2,
            "chats": 1,
            "last": "2026-01-01T00:00:00Z",
            "running": True,
            "here": True,
            "there": True,
        }
    ],
}


@pytest.fixture
def client() -> mock.Mock:
    return mock.Mock(spec=["call", "heard"])


def test_each_family_names_the_methods_it_calls() -> None:
    assert Flows.METHODS == (
        "flows.get",
        "flows.backends",
        "flows.setup",
        "flows.check",
        "flows.parse",
        "flows.params",
    )
    assert Catalog.METHODS == ("catalog.list",)
    assert Workspaces.METHODS == (
        "workspaces.list",
        "workspaces.add",
        "workspaces.forget",
    )
    assert Paths.METHODS == ("paths.list", "paths.complete")


def test_the_calls_of_an_epic_are_read_with_its_host(client: mock.Mock) -> None:
    call = {
        "ref": "/w/tells:main",
        "name": "tells",
        "depth": 1,
        "since": 2.5,
        "task": "t",
        "id": 1,
        "parent": None,
        "resumable": True,
    }
    host = {
        "workspace": "/w",
        "slot": "",
        "state": "running",
        "run": 1,
        "kind": "flow",
        "flow": "./tells",
        "epic": "",
        "chat": "",
        "task": "t",
        "asking": [],
        "calls": [call],
    }
    client.call.return_value = {
        "running": [host, {**host, "kind": "chat", "calls": []}]
    }

    epic, chat = Hosts(client).running()

    assert [(one.ref, one.depth, one.since, one.id) for one in epic.calls] == [
        ("/w/tells:main", 1, 2.5, 1)
    ]
    assert chat.calls == ()


def test_a_catalogue_is_listed_by_id(client: mock.Mock) -> None:
    said = {
        "catalog": "github.com/humanfia/flowverse",
        "flows": [
            {
                "id": "github.com/humanfia/basic-flows/goal",
                "description": "A goal.",
                "versions": ["v1.0.0"],
            }
        ],
        "skipped": [{"at": "verse/x", "why": "no id"}],
    }
    client.call.return_value = said

    listed = Catalog(client).list()

    assert listed.catalog == "github.com/humanfia/flowverse"
    assert listed.flows == (
        Listed("github.com/humanfia/basic-flows/goal", "A goal.", ("v1.0.0",)),
    )
    assert listed.skipped == (Passed("verse/x", "no id"),)
    client.call.assert_called_once_with("catalog.list", {}, idem=None, seconds=None)


def test_what_a_flow_declares_is_read_role_by_role(client: mock.Mock) -> None:
    client.call.return_value = DECLARED

    flow = Flows(client).get("./tells", "/w", flow_env="local", load=True)

    assert (flow.name, flow.ref, flow.resumable, flow.resumes) == (
        "tells",
        "/w/tells:main",
        True,
        False,
    )
    assert flow.entries == (FlowEntry("main", "", "Tells a story."),)
    assert (flow.fetched, flow.unknown) == ((), False)
    assert flow.agents == (
        AgentRole(
            "teller",
            required=True,
            auto=False,
            harness="",
            permission={"preset": "read-only", "network": False, "granular": []},
            skills=("plot",),
            clis=("claude",),
        ),
    )
    assert flow.envs == (
        EnvRole(
            "workspace",
            required=True,
            auto=True,
            cpu=None,
            memory=None,
            gpu=None,
            image=None,
        ),
    )
    assert flow.params == DECLARED["params"]
    assert flow.remembered == DECLARED["remembered"]
    assert flow.answer == DECLARED
    client.call.assert_called_once_with(
        "flows.get",
        {"workspace": "/w", "flow": "./tells", "flow_env": "local", "load": True},
        idem=None,
        seconds=None,
    )


def test_without_load_a_flow_says_what_its_hmz_toml_says_alone(
    client: mock.Mock,
) -> None:
    said = {
        **DECLARED,
        "resumable": None,
        "resumes": None,
        "agents": None,
        "envs": None,
        "params": None,
    }
    client.call.return_value = said

    flow = Flows(client).get("./tells", "/w")

    assert flow.resumable is None
    assert (flow.agents, flow.envs, flow.params) == ((), (), {})
    assert flow.entries == (FlowEntry("main", "", "Tells a story."),)
    client.call.assert_called_once_with(
        "flows.get", {"workspace": "/w", "flow": "./tells"}, idem=None, seconds=None
    )


def test_the_backends_are_each_harness_with_its_accounts_and_models(
    client: mock.Mock,
) -> None:
    client.call.return_value = {
        "clis": {
            "claude": {
                "accounts": [
                    {
                        "name": "",
                        "models": [{"name": "opus", "efforts": ["low", "high"]}],
                        "asked": "2026-01-01",
                    },
                    {"name": "work", "models": [], "asked": ""},
                ]
            }
        },
        "installable": {"codex": [{"name": "gpt", "efforts": []}]},
        "envs": ["local", "ssh"],
        "swarms": ["codex"],
    }

    backends = Flows(client).backends()

    assert backends.clis == {
        "claude": (
            Account("", (Model("opus", ("low", "high")),), "2026-01-01"),
            Account("work", (), ""),
        )
    }
    assert backends.installable == {"codex": (Model("gpt", ()),)}
    assert backends.envs == ("local", "ssh")
    assert backends.swarms == ("codex",)
    client.call.assert_called_once_with("flows.backends", {}, idem=None, seconds=None)


def test_a_set_up_is_written_with_only_what_was_said(client: mock.Mock) -> None:
    client.call.return_value = DECLARED

    flow = Flows(client).setup(
        "/w",
        "tells",
        agents={"teller": "claude/opus"},
        budget={"cost": 5},
        profile_flow=True,
        backup=[],
        idem="k",
    )

    assert flow.name == "tells"
    client.call.assert_called_once_with(
        "flows.setup",
        {
            "workspace": "/w",
            "flow": "tells",
            "agents": {"teller": "claude/opus"},
            "budget": {"cost": 5},
            "profile_flow": True,
            "backup": [],
        },
        idem="k",
        seconds=None,
    )


def test_an_epic_is_checked_and_what_was_found_is_typed(client: mock.Mock) -> None:
    said = {
        "flow": "tells",
        "ref": "tells:tells",
        "declared": DECLARED,
        "names": {"teller": "claude-opus"},
        "budget": {"cost": 5.0},
        "backup": ["origin"],
        "unreadable": "",
    }
    client.call.return_value = said

    checked = Flows(client).check(
        "/w", "tells", params={"rounds": "4"}, budget={"cost": 5}, resume=True
    )

    assert (checked.flow, checked.ref) == ("tells", "tells:tells")
    assert checked.declared.agents[0].name == "teller"
    assert checked.names == {"teller": "claude-opus"}
    assert checked.budget == {"cost": 5.0}
    assert checked.backup == ("origin",)
    assert checked.unreadable == ""
    assert checked.answer == said
    client.call.assert_called_once_with(
        "flows.check",
        {
            "workspace": "/w",
            "flow": "tells",
            "params": {"rounds": "4"},
            "budget": {"cost": 5},
            "resume": True,
        },
        idem=None,
        seconds=None,
    )


def test_the_workspaces_are_listed_from_where_the_call_is_made(
    client: mock.Mock,
) -> None:
    client.call.return_value = KNOWN

    known = Workspaces(client).list("/here")

    assert known.here == "/here"
    assert known.workspaces == (
        Workspace(
            "/here",
            "here",
            2,
            1,
            "2026-01-01T00:00:00Z",
            running=True,
            here=True,
            there=True,
        ),
    )
    assert known.kept == ""
    assert known.answer == KNOWN
    client.call.assert_called_once_with(
        "workspaces.list", {"here": "/here"}, idem=None, seconds=None
    )


def test_a_workspace_is_added_and_forgotten(client: mock.Mock) -> None:
    client.call.return_value = {"kept": "/there"} | KNOWN

    assert Workspaces(client).add("~/there", idem="k").kept == "/there"
    client.call.assert_called_once_with(
        "workspaces.add", {"workspace": "~/there"}, idem="k", seconds=None
    )

    client.call.reset_mock()
    client.call.return_value = KNOWN

    assert Workspaces(client).forget("/there", "/here").workspaces[0].path == "/here"
    client.call.assert_called_once_with(
        "workspaces.forget",
        {"workspace": "/there", "here": "/here"},
        idem=None,
        seconds=None,
    )


def test_a_directory_is_listed_and_a_path_completed(client: mock.Mock) -> None:
    said = {
        "at": "~/code",
        "whole": "/home/me/code",
        "up": "~",
        "entries": [{"name": "app", "dir": True}, {"name": "notes", "dir": False}],
        "more": 3,
    }
    client.call.return_value = said

    found = Paths(client).list("~/code", files=True, env="ssh@box")

    assert (found.at, found.whole, found.up, found.more) == (
        "~/code",
        "/home/me/code",
        "~",
        3,
    )
    assert found.entries == (Entry("app", dir=True), Entry("notes", dir=False))
    assert found.answer == said
    client.call.assert_called_once_with(
        "paths.list",
        {"at": "~/code", "files": True, "env": "ssh@box"},
        idem=None,
        seconds=None,
    )

    client.call.reset_mock()
    client.call.return_value = {"paths": ["~/code/", "~/cold/"]}

    assert Paths(client).complete("~/co") == ["~/code/", "~/cold/"]
    client.call.assert_called_once_with(
        "paths.complete", {"typed": "~/co"}, idem=None, seconds=None
    )


def test_params_are_read_through_the_flows_own_class(client: mock.Mock) -> None:
    client.call.return_value = {"params": {"commit": True, "message": "Add it"}}

    taken = Flows(client).params("polish", {"commit": "on", "message": "Add it"})

    assert taken == {"commit": True, "message": "Add it"}
    client.call.assert_called_once_with(
        "flows.params",
        {"flow": "polish", "params": {"commit": "on", "message": "Add it"}},
        idem=None,
        seconds=None,
    )


def test_flows_parses_multiple_flag_and_accepts_sequence_agents(
    client: mock.Mock,
) -> None:
    declared: dict[str, Any] = {
        **DECLARED,
        "agents": [
            *DECLARED["agents"],
            {
                "name": "chasers",
                "required": True,
                "auto": False,
                "harness": "",
                "permission": {
                    "preset": "workspace-write",
                    "network": True,
                    "granular": [],
                },
                "skills": [],
                "clis": ["claude", "codex"],
                "multiple": True,
            },
        ],
    }
    client.call.return_value = declared

    got = Flows(client).get("tells", "/w")
    assert got.agents[0].multiple is False
    assert got.agents[1].multiple is True
    assert got.agents[1] == AgentRole(
        "chasers",
        True,
        False,
        "",
        {"preset": "workspace-write", "network": True, "granular": []},
        (),
        ("claude", "codex"),
        multiple=True,
    )

    client.call.reset_mock()
    client.call.return_value = declared
    Flows(client).setup(
        "/w",
        "tells",
        agents={"teller": "claude/opus", "chasers": ("claude/sonnet", "codex/gpt-5")},
        budget={"cost": 5},
    )
    client.call.assert_called_once_with(
        "flows.setup",
        {
            "workspace": "/w",
            "flow": "tells",
            "agents": {
                "teller": "claude/opus",
                "chasers": ["claude/sonnet", "codex/gpt-5"],
            },
            "budget": {"cost": 5},
        },
        idem=None,
        seconds=None,
    )

    client.call.reset_mock()
    client.call.return_value = {
        "flow": "tells",
        "ref": "tells:tells",
        "declared": declared,
        "names": {"teller": "a", "chasers[0]": "b", "chasers[1]": "c"},
        "budget": {"cost": 5},
        "backup": [],
        "unreadable": "",
    }
    checked = Flows(client).check(
        "/w",
        "tells",
        agents={"teller": "claude/opus", "chasers": ["claude/sonnet", "codex/gpt-5"]},
        budget={"cost": 5},
    )
    assert checked.names == {"teller": "a", "chasers[0]": "b", "chasers[1]": "c"}
    client.call.assert_called_once_with(
        "flows.check",
        {
            "workspace": "/w",
            "flow": "tells",
            "agents": {
                "teller": "claude/opus",
                "chasers": ["claude/sonnet", "codex/gpt-5"],
            },
            "budget": {"cost": 5},
        },
        idem=None,
        seconds=None,
    )
