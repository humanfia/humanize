"""`hmz.coganchor.agents.clis`: the command lines shelved for an agent, answered by name."""

from __future__ import annotations

import json

import pytest

from hmz.coganchor._internal.model.reflective import ReflectiveCommand, ReflectiveTool
from hmz.coganchor.agents.clis import Shelf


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


def test_a_shelf_answers_a_run_of_what_it_holds() -> None:
    shelf = Shelf()
    shelf.shelves(1, [_tix()])
    assert shelf.names() == ("tix",)
    said = json.loads(shelf.answer('{"name": "tix", "argv": ["--help"]}'))
    assert said["code"] == 0
    assert "usage: tix" in said["out"]
    gone = json.loads(shelf.answer('{"name": "nope", "argv": []}'))
    assert gone == {"code": 127, "out": "", "err": "nope: command not found\n"}
    with pytest.raises(ValueError, match="not a run"):
        shelf.answer('{"argv": []}')
