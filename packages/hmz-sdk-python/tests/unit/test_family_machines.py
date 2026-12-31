"""`client.machines` and `Client.named`: typed calls through a mocked client."""

from __future__ import annotations

import errno
from typing import Any
from unittest import mock

import pytest

import hmz.sdk._internal.reach.daemons as _hmz_reach_daemons
from hmz.sdk.client import Client
from hmz.sdk.families.machines import (
    Checked,
    Discovered,
    Driver,
    Listed,
    MachineRecord,
    Machines,
)

ONE: dict[str, Any] = {
    "driver": "ssh",
    "name": "box",
    "config": {"host": "h", "port": 22, "made": "typed"},
    "workdir": "/srv",
    "fallback": ["docker:lab"],
}

SAID: dict[str, Any] = {"local": {"host": "here", "cpus": 8}, "machines": [ONE]}

LISTED = Listed(
    {"host": "here", "cpus": 8},
    (
        MachineRecord(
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
    assert Machines.METHODS == (
        "machines.list",
        "machines.drivers",
        "machines.set",
        "machines.remove",
        "machines.check",
        "machines.discover",
    )


def test_machines_are_listed_as_generic_records(client: mock.Mock) -> None:
    client.call.return_value = SAID

    listed = Machines(client).list()

    assert listed == LISTED
    assert listed.machines[0].made == "typed"
    client.call.assert_called_once_with("machines.list", {}, idem=None, seconds=None)


def test_a_machine_of_a_config_that_keeps_no_made_was_made_no_way() -> None:
    assert MachineRecord("toy", "t", {"key": "v"}).made == ""
    assert MachineRecord("toy", "t", {"made": 3}).made == ""


def test_the_drivers_are_described_with_their_schema(client: mock.Mock) -> None:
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
    client.call.return_value = {"env_drivers": [one, broken]}

    assert Machines(client).drivers() == (
        Driver(
            "docker",
            "Docker",
            "A container per environment.",
            "builtin",
            {"properties": {"image": {"type": "string"}}},
            False,
            one,
        ),
        Driver(
            "toy",
            "Docker",
            "A container per environment.",
            "builtin",
            None,
            False,
            broken,
        ),
    )
    client.call.assert_called_once_with("machines.drivers", {}, idem=None, seconds=None)


def test_a_machine_is_written_and_replaced(client: mock.Mock) -> None:
    client.call.return_value = SAID

    assert Machines(client).set("ssh", "box", {"host": "h"}) == LISTED
    client.call.assert_called_once_with(
        "machines.set",
        {"driver": "ssh", "name": "box", "config": {"host": "h"}},
        idem=None,
        seconds=None,
    )

    client.call.reset_mock()
    Machines(client).set(
        "ssh",
        "box",
        workdir="/srv",
        fallback=("docker:lab",),
        replace=True,
        idem="k",
    )
    client.call.assert_called_once_with(
        "machines.set",
        {
            "driver": "ssh",
            "name": "box",
            "config": {},
            "workdir": "/srv",
            "fallback": ["docker:lab"],
            "replace": True,
        },
        idem="k",
        seconds=None,
    )


def test_a_machine_is_removed(client: mock.Mock) -> None:
    client.call.return_value = SAID

    assert Machines(client).remove("ssh", "box", idem="k") == LISTED
    client.call.assert_called_once_with(
        "machines.remove", {"driver": "ssh", "name": "box"}, idem="k", seconds=None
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


def test_a_check_says_what_the_machine_has(client: mock.Mock) -> None:
    client.call.return_value = CHECK

    assert Machines(client).check("ssh", "box", wait=5) == Checked(
        False, "no route to host", 0.0, 0, ("0",), ("gpus",), CHECK
    )
    client.call.assert_called_once_with(
        "machines.check", {"driver": "ssh", "name": "box"}, idem=None, seconds=5
    )


def test_a_machine_described_is_checked_with_what_is_beside_its_config(
    client: mock.Mock,
) -> None:
    client.call.return_value = CHECK

    Machines(client).check(
        "docker", "probe", {"image": "x"}, workdir="/w", fallback=["ssh:box"]
    )
    client.call.assert_called_once_with(
        "machines.check",
        {
            "driver": "docker",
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

    Machines(client).check("ssh", "box", workdir="/w", fallback=["docker:x"])
    client.call.assert_called_once_with(
        "machines.check", {"driver": "ssh", "name": "box"}, idem=None, seconds=None
    )


def test_what_a_driver_finds_is_discovered(client: mock.Mock) -> None:
    client.call.return_value = {
        "found": [{"name": "box", "config": {"alias": "box"}, "saved": True}]
    }

    assert Machines(client).discover("ssh") == (
        Discovered("box", {"alias": "box"}, True),
    )
    client.call.assert_called_once_with(
        "machines.discover", {"driver": "ssh"}, idem=None, seconds=None
    )

    client.call.reset_mock()
    Machines(client).discover("ssh", "/etc/ssh_config")
    client.call.assert_called_once_with(
        "machines.discover",
        {"driver": "ssh", "source": "/etc/ssh_config"},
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
    held.state.return_value = {"state": "up", "detail": "", "version": "1.2.3"}
    monkeypatch.setattr(_hmz_reach_daemons, "Daemons", registry)
    return held


def test_a_daemon_of_the_registry_is_reached_by_name_and_let_go_of_whole(
    remotes: mock.Mock,
) -> None:
    session = mock.Mock()
    session.said = {"version": "1.2.3"}
    session.peer.closed = False
    session.peer.call.return_value = []
    remotes.client.return_value = Client(session)

    remotes.state.return_value["detail"] = "hmz 1.2.3 is there"
    client = Client.named("gpu", kind="cli")

    # Reached as what it is, and handed out as the SDK's own client: nothing of the
    # runtime's is reached into.
    remotes.asked_of.assert_called_once_with(install=False, update=True, kind="cli")
    remotes.client.assert_called_once_with("gpu")
    assert client is remotes.client.return_value
    assert client.version == "1.2.3"
    assert client.standing == "hmz 1.2.3 is there"
    assert client.secrets.list() == []
    remotes.close.assert_not_called()
    client.close()
    client.close()
    remotes.close.assert_called_once_with()


def test_a_daemon_on_its_way_up_is_waited_for(
    remotes: mock.Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    unreached = _hmz_reach_daemons.Unreached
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
    remotes.client.side_effect = _hmz_reach_daemons.Unreached(
        "gpu is down.", {"state": "failed"}
    )
    with pytest.raises(OSError, match=r"gpu is down\."):
        Client.named("gpu")
    remotes.close.assert_called_once_with()

    remotes.client.side_effect = LookupError("There is no daemon by that name.")
    with pytest.raises(LookupError):
        Client.named("far")
    assert remotes.close.call_count == 2


def test_a_daemon_that_speaks_another_protocol_is_told_from_one_not_reached(
    remotes: mock.Mock,
) -> None:
    unreached = _hmz_reach_daemons.Unreached
    told = "The daemon speaks protocol 9."
    for status, number in ((426, errno.EADDRINUSE), (503, None)):
        remotes.client.side_effect = unreached(told, {"state": "failed"}, status)
        with pytest.raises(OSError, match=told) as raised:
            Client.named("gpu")
        assert (str(raised.value), raised.value.errno) == (told, number)
