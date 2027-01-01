"""`hmz.harnessdrivers._engine.providers`: the accounts the owner of this process lends it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.drivers._internal.model.accounts import Provider
from hmz.harnessdrivers._engine import providers

if TYPE_CHECKING:
    from pathlib import Path


def _account(name: str, **env: str) -> Provider:
    return Provider(cli="claude", name=name, way="env", env=env, args=(), made="")


def test_a_lent_account_is_found_by_every_name_of_its_cli(tmp_path: Path) -> None:
    providers.lend(_account("work", KEY="v"), tmp_path / "kept")
    found = providers.find("claude-code", "work")
    assert found is not None
    assert found.env == {"KEY": "v"}
    assert providers.directory("claude", "work") == tmp_path / "kept"
    assert providers.find("codex", "work") is None


def test_an_account_nobody_lent_is_none() -> None:
    assert providers.find("claude", "mine") is None
    assert providers.find("claude", providers.LOCAL) is not None
    assert providers.find("nobody", providers.LOCAL) is None


def test_an_account_lent_again_is_the_one_lent_last() -> None:
    providers.lend(_account("work", KEY="old"), None)
    providers.lend(_account("work", KEY="new"), None)
    found = providers.find("claude", "work")
    assert found is not None
    assert found.env == {"KEY": "new"}


def test_beginning_ends_everything_lent() -> None:
    providers.lend(_account("work"), None)
    providers.begins()
    assert providers.find("claude", "work") is None
