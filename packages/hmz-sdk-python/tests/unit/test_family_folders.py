"""`client.folders`: trusting a folder's project settings, through a mocked client.

protocol/daemon/openrpc.json: `folders.trust`, `folders.distrust`; protocol/sdk: `Client.folders`.
"""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

from hmz.sdk import Refused
from hmz.sdk.client import Client
from hmz.sdk.families import Family
from hmz.sdk.families.folders import Distrusted, Folders, Trusted

DIGEST = "ab" * 32

SAID: dict[str, Any] = {
    "env": "",
    "root": "/w/project",
    "digest": DIGEST,
    "found": [".claude/settings.json: hooks.*.*.hooks.*"],
}


@pytest.fixture
def client() -> mock.Mock:
    return mock.Mock(spec=["call", "heard"])


def test_the_family_makes_both_of_its_methods() -> None:
    """openrpc.json: `folders.trust` and `folders.distrust`."""
    assert Folders.METHODS == ("folders.trust", "folders.distrust")


def test_a_client_has_the_family_made_once() -> None:
    """protocol/sdk: `Client.folders`."""
    made = Client(mock.Mock())

    assert isinstance(made.folders, Folders)
    assert isinstance(made.folders, Family)
    assert made.folders is made.folders


def test_a_folder_of_this_machine_is_trusted_by_its_path_alone(
    client: mock.Mock,
) -> None:
    """openrpc.json, `folders.trust`: env left out is this machine."""
    client.call.return_value = SAID

    trusted = Folders(client).trust("~/project")

    assert trusted == Trusted(
        "", "/w/project", DIGEST, (".claude/settings.json: hooks.*.*.hooks.*",), SAID
    )
    client.call.assert_called_once_with(
        "folders.trust", {"path": "~/project"}, idem=None, seconds=None
    )


def test_a_folder_of_another_machine_is_trusted_there_once(client: mock.Mock) -> None:
    """openrpc.json, `folders.trust`: env as `-e` writes it; a write carries its idem."""
    client.call.return_value = SAID | {"env": "ssh@box", "found": []}

    trusted = Folders(client).trust("/srv/app", "ssh@box", idem="k1")

    assert (trusted.env, trusted.root, trusted.found) == ("ssh@box", "/w/project", ())
    assert trusted.answer["digest"] == DIGEST
    client.call.assert_called_once_with(
        "folders.trust", {"path": "/srv/app", "env": "ssh@box"}, idem="k1", seconds=None
    )


def test_a_trust_is_forgotten(client: mock.Mock) -> None:
    """openrpc.json, `folders.distrust`: answers {env, root}."""
    client.call.return_value = {"env": "", "root": "/w/project"}

    assert Folders(client).distrust("/w/project/src") == Distrusted("", "/w/project")
    client.call.assert_called_once_with(
        "folders.distrust", {"path": "/w/project/src"}, idem=None, seconds=None
    )

    Folders(client).distrust("/srv/app", "ssh@box", idem="k2")
    client.call.assert_called_with(
        "folders.distrust",
        {"path": "/srv/app", "env": "ssh@box"},
        idem="k2",
        seconds=None,
    )


def test_a_folder_that_is_not_there_is_refused_as_the_daemon_refused_it(
    client: mock.Mock,
) -> None:
    """openrpc.json, `folders.trust`: a folder that is not there is 404."""
    client.call.side_effect = Refused("There is no folder /nowhere.", code=404)

    with pytest.raises(Refused) as refused:
        Folders(client).trust("/nowhere")

    assert refused.value.code == 404
