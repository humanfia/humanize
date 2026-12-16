"""`hmz.tui.pick.backups.Backing`: one backup target's form, and what answering it holds."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from textual.app import App
from textual.widgets import Label

from hmz.tui.pick import backups

if TYPE_CHECKING:
    from collections.abc import Callable


class _Host(App[None]):
    """Puts the form up and keeps what it was answered with."""

    def __init__(self, form: backups.Backing) -> None:
        super().__init__()
        self.form = form
        self.answers: list[backups.Repo | str | None] = []

    def on_mount(self) -> None:
        self.push_screen(self.form, self.answers.append)


async def _answered(
    repo: backups.Repo,
    then: Callable[[backups.Backing], None] = lambda _: None,
    taken: frozenset[str] = frozenset(),
) -> tuple[list[backups.Repo | str | None], str]:
    host = _Host(backups.Backing(repo, taken=taken))
    async with host.run_test() as pilot:
        await pilot.pause()
        then(host.form)
        host.form.action_done()
        await pilot.pause()
        said = (
            "" if host.answers else str(host.form.query_one("#tuning", Label).content)
        )
    return host.answers, said


async def test_a_target_is_held_with_what_its_rows_say() -> None:
    def sets(form: backups.Backing) -> None:
        form.dropped("session", "on")
        form.dropped("interval", "15 minutes")
        form.dropped("default", "on")

    answers, _ = await _answered(backups.Repo("lab", "git@example:you/epics.git"), sets)

    assert answers == [
        backups.Repo(
            "lab",
            "git@example:you/epics.git",
            "main",
            ("session", "interval"),
            15,
            default=True,
        )
    ]


async def test_minutes_not_offered_are_kept_while_off() -> None:
    repo = backups.Repo("lab", "u", policies=("interval",), every=45)
    assert "45 minutes" in backups.Backing(repo, taken=frozenset()).choices("interval")

    answers, _ = await _answered(repo, lambda form: form.dropped("interval", "off"))

    assert answers == [backups.Repo("lab", "u", every=45)]


@pytest.mark.parametrize(
    ("name", "url", "wrong"),
    [
        ("two words", "u", "name is one short word"),
        ("home", "u", "home is there already."),
        ("lab", "", "URL still has to be filled in."),
    ],
)
async def test_a_target_that_is_not_one_is_refused(
    name: str, url: str, wrong: str
) -> None:
    answers, said = await _answered(backups.Repo(name, url), taken=frozenset({"home"}))

    assert answers == []
    assert wrong in said
