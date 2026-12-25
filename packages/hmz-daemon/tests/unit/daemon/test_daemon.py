"""`hmz.daemon`: the runtime handed through, and a link over runs held in this process."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

import hmz.daemon._internal.reach.link as _hmz_reach_link
import hmz.runtime
from hmz import daemon
from hmz.daemon import linked

if TYPE_CHECKING:
    from collections.abc import Callable


def test_all_names_what_the_package_offers() -> None:
    assert set(daemon.__all__) == {"Hmz", "Host", "linked"}


@pytest.mark.parametrize("name", ["Hmz", "Host"])
def test_the_runtime_is_handed_through_as_itself(name: str) -> None:
    assert getattr(daemon, name) is getattr(hmz.runtime, name)


def test_a_name_nobody_has_is_an_attribute_error() -> None:
    with pytest.raises(AttributeError, match="no attribute 'Nothing'"):
        _ = daemon.Nothing


class _Link:
    """`hmz.daemon._internal.reach.link.Link` stood in for: the two halves it is made of, kept."""

    def __init__(
        self,
        asks: Callable[[dict[str, Any], float | None], dict[str, Any]],
        leaves: Callable[[], None],
    ) -> None:
        self.asks = asks
        self.leaves = leaves
        self.client = ""

    def told(self, message: dict[str, Any]) -> None:
        del message


def test_linked_attaches_to_runs_held_in_this_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_hmz_reach_link, "Link", _Link)
    host = mock.Mock()
    host.attach.return_value = "c7"
    host.asked.return_value = {"ok": True, "flows": []}

    link = linked(host, "me", "cli", replay=False)

    assert isinstance(link, _Link)
    assert link.client == "c7"
    host.attach.assert_called_once_with("me", "cli", link.told, replay=False)
    assert link.asks({"do": "status"}, 1.0) == {"ok": True, "flows": []}
    host.asked.assert_called_once_with("c7", {"do": "status"})
    link.leaves()
    host.detach.assert_called_once_with("c7")
