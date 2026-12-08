"""`client.runtimes` and `Client.named`: typed calls through a mocked client."""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

import hmz.reach.daemons
from hmz.sdk.client import Client
from hmz.sdk.families.runtimes import (
    Backend,
    Checked,
    Discovered,
    Listed,
    Runtime,
    Runtimes,
)

ONE: dict[str, Any] = {
    "backend": "ssh",
    "name": "box",
    "config": {"host": "h", "port": 22, "made": "typed"},
    "workdir": "/srv",
    "fallback": ["docker:lab"],
}

SAID: dict[str, Any] = {"local": {"host": "here", "cpus": 8}, "runtimes": [ONE]}

LISTED = Listed(
    {"host": "here", "cpus": 8},
    (
        Runtime(
            "ssh",
            "box",
            {"host": "h", "port": 22, "made": "typed"},
            "/srv",
            ("docker:lab",),
        ),
    ),
)


@pytest.fixture
def client() -> mock.Mock:
    return mock.Mock(spec=["call", "heard"])


def test_the_family_covers_its_methods() -> None:
    assert Runtimes.METHODS == (
        "runtimes.list",
        "runtimes.backends",
        "runtimes.set",
        "runtimes.remove",
        "runtimes.check",
        "runtimes.discover",
        "runtimes.hosts",
        "runtimes.import",
    )


def test_the_hosts_of_the_ssh_config_are_still_asked_and_imported(
    client: mock.Mock,
) -> None:
    host = {"alias": "a", "host": "h", "user": "me", "port": 22, "saved": False}
    client.call.return_value = {"hosts": [host]}

    (one,) = Runtimes(client).hosts()

    assert (one.alias, one.host, one.user, one.port, one.saved) == (
        "a",
        "h",
        "me",
        22,
        False,
    )
    client.call.return_value = SAID
    Runtimes(client).import_(["a"], update=True)
    client.call.assert_called_with(
        "runtimes.import", {"names": ["a"], "update": True}, idem=None, seconds=None
    )


def test_runtimes_are_listed_as_generic_records(client: mock.Mock) -> None:
    client.call.return_value = SAID

    listed = Runtimes(client).list()

    assert listed == LISTED
    assert listed.runtimes[0].made == "typed"
    client.call.assert_called_once_with("runtimes.list", {}, idem=None, seconds=None)


def test_a_runtime_of_a_config_that_keeps_no_made_was_made_no_way() -> None:
    assert Runtime("toy", "t", {"key": "v"}).made == ""
    assert Runtime("toy", "t", {"made": 3}).made == ""


def test_the_backends_are_described_with_their_schema(client: mock.Mock) -> None:
    one: dict[str, Any] = {
        "id": "docker",
        "name": "Docker",
        "description": "A container per environment.",
        "source": "builtin",
        "env_mixins": ["cpu"],
        "pool": "accelerated",
        "here_default": True,
        "schema": {"properties": {"image": {"type": "string"}}},
        "discovers": False,
        "addresses": False,
        "error": "",
    }
    broken = one | {"id": "toy", "schema": None, "error": "gone"}
    client.call.return_value = {"backends": [one, broken]}

    assert Runtimes(client).backends() == (
        Backend(
            "docker",
            "Docker",
            "A container per environment.",
            "builtin",
            {"properties": {"image": {"type": "string"}}},
            False,
            one,
        ),
        Backend(
            "toy",
            "Docker",
            "A container per environment.",
            "builtin",
            None,
            False,
            broken,
        ),
    )
    client.call.assert_called_once_with(
        "runtimes.backends", {}, idem=None, seconds=None
    )


def test_a_runtime_is_written_and_replaced(client: mock.Mock) -> None:
    client.call.return_value = SAID

    assert Runtimes(client).set("ssh", "box", {"host": "h"}) == LISTED
    client.call.assert_called_once_with(
        "runtimes.set",
        {"backend": "ssh", "name": "box", "config": {"host": "h"}},
        idem=None,
        seconds=None,
    )

    client.call.reset_mock()
    Runtimes(client).set(
        "ssh",
        "box",
        workdir="/srv",
        fallback=("docker:lab",),
        replace=True,
        idem="k",
    )
    client.call.assert_called_once_with(
        "runtimes.set",
        {
            "backend": "ssh",
            "name": "box",
            "config": {},
            "workdir": "/srv",
            "fallback": ["docker:lab"],
            "replace": True,
        },
        idem="k",
        seconds=None,
    )


def test_a_runtime_is_removed(client: mock.Mock) -> None:
    client.call.return_value = SAID

    assert Runtimes(client).remove("ssh", "box", idem="k") == LISTED
    client.call.assert_called_once_with(
        "runtimes.remove", {"backend": "ssh", "name": "box"}, idem="k", seconds=None
    )


CHECK: dict[str, Any] = {
    "reached": False,
    "said": "no route to host",
    "home": "",
    "cpus": 0.0,
    "memory": 0,
    "gpus": ["0"],
    "usable": None,
    "gpu_memory": 0,
    "runtimes": [],
    "version": "",
    "short": ["gpus"],
    "nodes": [],
}


def test_a_check_says_what_the_runtime_has(client: mock.Mock) -> None:
    client.call.return_value = CHECK

    assert Runtimes(client).check("ssh", "box", wait=5) == Checked(
        False, "no route to host", 0.0, 0, ("0",), ("gpus",), CHECK
    )
    client.call.assert_called_once_with(
        "runtimes.check", {"backend": "ssh", "name": "box"}, idem=None, seconds=5
    )


def test_a_runtime_described_is_checked_with_what_is_beside_its_config(
    client: mock.Mock,
) -> None:
    client.call.return_value = CHECK

    Runtimes(client).check(
        "docker", "probe", {"image": "x"}, workdir="/w", fallback=["ssh:box"]
    )
    client.call.assert_called_once_with(
        "runtimes.check",
        {
            "backend": "docker",
            "name": "probe",
            "config": {"image": "x"},
            "workdir": "/w",
            "fallback": ["ssh:box"],
        },
        idem=None,
        seconds=None,
    )


def test_a_workdir_without_a_config_is_not_sent(client: mock.Mock) -> None:
    client.call.return_value = CHECK

    Runtimes(client).check("ssh", "box", workdir="/w", fallback=["docker:x"])
    client.call.assert_called_once_with(
        "runtimes.check", {"backend": "ssh", "name": "box"}, idem=None, seconds=None
    )


def test_what_a_backend_finds_is_discovered(client: mock.Mock) -> None:
    client.call.return_value = {
        "found": [{"name": "box", "config": {"alias": "box"}, "saved": True}]
    }

    assert Runtimes(client).discover("ssh") == (
        Discovered("box", {"alias": "box"}, True),
    )
    client.call.assert_called_once_with(
        "runtimes.discover", {"backend": "ssh"}, idem=None, seconds=None
    )

    client.call.reset_mock()
    Runtimes(client).discover("ssh", "/etc/ssh_config")
    client.call.assert_called_once_with(
        "runtimes.discover",
        {"backend": "ssh", "source": "/etc/ssh_config"},
        idem=None,
        seconds=None,
    )


@pytest.fixture
def remotes(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """What reaches the daemons of the registry, stood in."""
    held = mock.Mock()
    registry = mock.Mock()
    registry.return_value.remotes.return_value = held
    held.asked_of = registry.return_value.remotes
    monkeypatch.setattr(hmz.reach.daemons, "Daemons", registry)
    return held


def test_a_daemon_of_the_registry_is_reached_by_name_and_let_go_of_whole(
    remotes: mock.Mock,
) -> None:
    session = mock.Mock()
    session.said = {"version": "1.2.3"}
    session.peer.closed = False
    session.peer.call.return_value = []
    remotes.client.return_value = Client(session)

    client = Client.named("gpu", kind="cli")

    # Reached as what it is, and handed out as the SDK's own client: nothing of the
    # runtime's is reached into.
    remotes.asked_of.assert_called_once_with(kind="cli")
    remotes.client.assert_called_once_with("gpu", Client)
    assert client is remotes.client.return_value
    assert client.version == "1.2.3"
    assert client.secrets.list() == []
    remotes.close.assert_not_called()
    client.close()
    client.close()
    remotes.close.assert_called_once_with()


def test_a_daemon_on_its_way_up_is_waited_for(
    remotes: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreached = hmz.reach.daemons.Unreached
    session = mock.Mock()
    session.peer.closed = False
    remotes.client.side_effect = [
        unreached("Installing hmz.", {"state": "installing"}),
        unreached("gpu is not reached yet.", {"state": "connecting"}),
        Client(session),
    ]
    monkeypatch.setattr("time.sleep", mock.Mock())

    client = Client.named("gpu")

    assert remotes.client.call_count == 3
    remotes.close.assert_not_called()
    client.close()
    remotes.close.assert_called_once_with()


def test_a_daemon_that_is_not_reached_or_not_kept_lets_go_of_what_reached_for_it(
    remotes: mock.Mock,
) -> None:
    remotes.client.side_effect = hmz.reach.daemons.Unreached(
        "gpu is down.", {"state": "failed"}
    )
    with pytest.raises(OSError, match=r"gpu is down\."):
        Client.named("gpu")
    remotes.close.assert_called_once_with()

    remotes.client.side_effect = LookupError("There is no daemon by that name.")
    with pytest.raises(LookupError):
        Client.named("far")
    assert remotes.close.call_count == 2
