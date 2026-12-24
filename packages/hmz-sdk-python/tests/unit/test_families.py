"""`hmz.sdk.families`: a daemon's methods as typed calls, through a client that is mocked."""

from __future__ import annotations

import threading
from typing import Any
from unittest import mock

import pytest

from hmz.sdk.client import Client
from hmz.sdk.families import Family, Subscription
from hmz.sdk.families.harnesses import Harness, Harnesses
from hmz.sdk.families.secrets import Secret, Secrets

FAMILIES = (
    "accounts", "aichan", "backups", "btw", "chats", "envdrivers", "envs", "epics", "files",
    "flows", "flowverses", "harnessdrivers", "harnesses", "hosts", "machines", "notices", "nous",
    "paths", "runs", "runtimes", "secrets", "settings", "workspaces",
)  # fmt: skip


@pytest.fixture
def client() -> mock.Mock:
    return mock.Mock(spec=["call", "heard"])


def test_a_client_has_every_family_each_made_once() -> None:
    made = Client(mock.Mock())

    for name in FAMILIES:
        family = getattr(made, name)
        assert isinstance(family, Family)
        assert getattr(made, name) is family
        assert all(isinstance(method, str) for method in family.METHODS)


def test_secrets_are_listed_without_their_values(client: mock.Mock) -> None:
    client.call.return_value = [
        {"name": "phone", "created": "2026-01-01T00:00:00Z", "used": None}
    ]

    assert Secrets(client).list() == [Secret("phone", "2026-01-01T00:00:00Z", None)]
    client.call.assert_called_once_with("secrets.list", {}, idem=None, seconds=None)


def test_a_secret_is_generated_rotated_and_revoked(client: mock.Mock) -> None:
    client.call.return_value = {"name": "phone", "secret": "abcd-efgh"}

    assert Secrets(client).generate("phone") == "abcd-efgh"
    client.call.assert_called_with(
        "secrets.generate", {"name": "phone"}, idem=None, seconds=None
    )
    assert Secrets(client).rotate("phone") == "abcd-efgh"
    client.call.assert_called_with(
        "secrets.rotate", {"name": "phone"}, idem=None, seconds=None
    )

    client.call.return_value = {}
    assert Secrets(client).revoke("phone") is None
    client.call.assert_called_with(
        "secrets.revoke", {"name": "phone"}, idem=None, seconds=None
    )


def test_the_harnesses_are_listed_with_where_each_finds_its_skills(
    client: mock.Mock,
) -> None:
    client.call.return_value = {
        "harnesses": [
            {
                "harness": "claude",
                "aliases": ["claude", "claude-code"],
                "installed": True,
                "folders": ["/h/.claude/skills"],
            }
        ]
    }

    assert Harnesses(client).skills() == [
        Harness("claude", ("claude", "claude-code"), True, ("/h/.claude/skills",))
    ]
    client.call.assert_called_once_with("harnesses.skills", {}, idem=None, seconds=None)
    assert Harnesses.METHODS == ("harnesses.skills",)


def test_the_secrets_family_names_the_methods_it_makes() -> None:
    assert Secrets.METHODS == (
        "secrets.list",
        "secrets.generate",
        "secrets.rotate",
        "secrets.revoke",
    )


def _hears(client: mock.Mock) -> Any:
    """What the client was given to tell notifications to."""
    (listener,), _ = client.heard.call_args
    return listener


def test_a_subscription_is_told_what_is_said_to_it_and_nothing_else(
    client: mock.Mock,
) -> None:
    with Subscription(client, "epic.event", "s1") as heard:
        hears = _hears(client)
        hears("epic.event", {"sub": "s2", "message": "theirs"})
        hears("notices.event", {"sub": "s1", "notice": "another method"})
        hears("epic.event", {"sub": "s1", "message": "ours"})

        assert heard.sub == "s1"
        assert heard.next(1) == {"sub": "s1", "message": "ours"}
        assert heard.next(0.01) is None


def test_what_was_said_before_a_subscription_was_taken_up_is_kept_for_it(
    client: mock.Mock,
) -> None:
    first = Subscription(client, "epic.event", "s1")
    _hears(client)("epic.event", {"sub": "s2", "message": "early"})

    second = Subscription(client, "epic.event", "s2")

    assert second.next(1) == {"sub": "s2", "message": "early"}
    client.heard.assert_called_once()
    first.close()
    second.close()


def test_what_is_said_to_a_subscription_after_it_was_closed_is_kept_for_nobody(
    client: mock.Mock,
) -> None:
    hub = Subscription(client, "epic.event", "s1")
    hears = _hears(client)
    hears("epic.event", {"sub": "s1", "message": "unread"})
    hub.close()
    # What a host says to a frontend it has let go, after the call that let it go.
    hears("epic.event", {"sub": "s1", "message": {"type": "gone"}})

    with Subscription(client, "epic.event", "s1") as again:
        assert again.next(0.01) is None
        # Taken up again, it is heard again.
        hears("epic.event", {"sub": "s1", "message": "new"})
        assert again.next(1) == {"sub": "s1", "message": "new"}


def test_a_family_listens_before_the_call_that_opens_a_subscription(
    client: mock.Mock,
) -> None:
    class Opening(Family):
        def opens(self) -> Subscription:
            self._listens()
            # The daemon speaks before the call that opened the subscription is answered.
            _hears(client)("epic.event", {"sub": "s7", "message": "at once"})
            return self._heard("epic.event", "s7")

    with Opening(client).opens() as heard:
        assert heard.next(1) == {"sub": "s7", "message": "at once"}
    client.heard.assert_called_once()


def test_iterating_ends_once_it_is_closed(client: mock.Mock) -> None:
    heard = Subscription(client, "notices.event", "s1")
    _hears(client)("notices.event", {"sub": "s1", "notice": {"id": 1}})
    threading.Timer(0.05, heard.close).start()

    assert list(heard) == [{"sub": "s1", "notice": {"id": 1}}]
