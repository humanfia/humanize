"""`hmz.harnessdrivers._engine.clis`: the command lines shelved for an agent, answered by name."""

from __future__ import annotations

from hmz.drivers._internal.model.reflective import ReflectiveCommand, ReflectiveTool
from hmz.harnessdrivers._engine.clis import Shelf


def _tix() -> ReflectiveTool:
    return ReflectiveTool(
        "tix",
        "Track tickets.",
        mode="cli",
        commands=(ReflectiveCommand("list", "List them.", lambda: None),),
    )


def test_a_shelf_nothing_was_shelved_on_names_nothing() -> None:
    shelf = Shelf()
    shelf.shelves(1, ())
    assert shelf.empty()
    assert shelf.shelved() == ()
    assert shelf.names() == ()
    shelf.close()
    shelf.close()


def test_a_shelf_names_what_any_conversation_holds_of_it_once() -> None:
    shelf = Shelf()
    shelf.shelves(1, [_tix()])
    shelf.shelves(2, [_tix()])
    assert shelf.names() == ("tix",)
    shelf.shelves(1, ())
    assert [one.name for one in shelf.shelved()] == ["tix"]
    shelf.shelves(2, ())
    assert shelf.empty()
