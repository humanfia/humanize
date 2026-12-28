"""`hmz.coganchor.providers.lent`: accounts an owner lends, in place of the store's."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import providers
from hmz.coganchor._internal.model.accounts import Provider
from hmz.coganchor.providers import lent

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture(autouse=True)
def lending() -> Iterator[None]:
    lent.lends(on=True)
    yield
    lent.lends(on=False)


def _account(name: str, **env: str) -> Provider:
    return Provider(cli="claude", name=name, way="env", env=env, args=(), made="")


def test_a_lent_account_is_found_by_every_name_of_its_cli(tmp_path: Path) -> None:
    lent.lend(_account("work", KEY="v"), tmp_path / "kept")
    found = providers.find("claude-code", "work")
    assert found is not None
    assert found.env == {"KEY": "v"}
    assert providers.at(found) == tmp_path / "kept"
    assert providers.find("codex", "work") is None


def test_an_account_nobody_lent_is_none_whatever_the_store_holds() -> None:
    lent.lends(on=False)
    providers.add("claude", "mine", way="env", env={"KEY": "v"})
    assert providers.find("claude", "mine") is not None
    lent.lends(on=True)
    assert providers.find("claude", "mine") is None


def test_lending_ends_with_everything_lent() -> None:
    lent.lend(_account("work"), None)
    lent.lends(on=False)
    lent.lend(_account("work"), None)
    assert not lent.lent()
    assert lent.account("claude", "work") is None
    lent.lends(on=True)
    assert lent.account("claude", "work") is None
