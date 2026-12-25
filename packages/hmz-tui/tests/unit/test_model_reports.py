"""`hmz.model.reports` and `hmz.model.look`: the promise a report keeps, and the sides drawn."""

from __future__ import annotations

from hmz.tui._internal.model.look import APPEARANCES
from hmz.tui._internal.model.reports import KEPT, SENT


def test_what_is_sent_and_what_is_kept_are_said_apart() -> None:
    assert len(SENT) > 0
    assert len(KEPT) > 0
    assert not set(SENT) & set(KEPT)
    assert all(isinstance(one, str) and one for one in (*SENT, *KEPT))


def test_the_sides_are_the_terminals_two_and_its_own_colours() -> None:
    assert APPEARANCES == ("auto", "light", "dark", "terminal")
