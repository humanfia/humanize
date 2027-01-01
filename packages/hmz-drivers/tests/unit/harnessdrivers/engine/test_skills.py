"""`hmz.harnessdrivers._engine.skills`: how a skill is shown."""

from __future__ import annotations

from hmz.harnessdrivers._engine.skills import shortened


def test_a_description_is_cut_to_one_line_of_what_a_row_has_room_for() -> None:
    assert shortened("the second\n  one\n") == "the second one"
    assert shortened("x" * 90) == "x" * 90
    assert shortened("x" * 200) == "x" * 90 + "…"
