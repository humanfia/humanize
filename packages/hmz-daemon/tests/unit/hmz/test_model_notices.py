"""`hmz.model.notices`: which notices there are, and which of them a person wants told."""

from __future__ import annotations

from hmz.daemon._internal.model.notices import KINDS, preferences


def test_the_kinds_are_every_notice_a_daemon_tells() -> None:
    assert KINDS == ("done", "failed", "stopped", "asked", "listening")


def test_what_is_wanted_is_every_kind_and_the_system_where_nothing_says_otherwise() -> (
    None
):
    said = {"notifications": {"kinds": {"failed": False}, "system": "no"}}

    assert preferences({}) == {"kinds": dict.fromkeys(KINDS, True), "system": True}
    assert preferences(said)["kinds"] == dict.fromkeys(KINDS, True) | {"failed": False}
    assert preferences(said)["system"] is True


def test_what_is_not_a_table_is_read_as_nothing_said() -> None:
    for said in ({"notifications": "off"}, {"notifications": {"kinds": ["done"]}}):
        assert preferences(said) == preferences({})
