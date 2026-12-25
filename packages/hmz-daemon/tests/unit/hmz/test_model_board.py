"""`hmz.model.board`: whose a line of a board is."""

from __future__ import annotations

from hmz.daemon._internal.model.board import ANYONE, FLOW, USER, WHOSE


def test_whose_names_every_side_in_the_order_a_menu_offers_them() -> None:
    assert WHOSE == (ANYONE, USER, FLOW) == ("both", "user", "flow")
