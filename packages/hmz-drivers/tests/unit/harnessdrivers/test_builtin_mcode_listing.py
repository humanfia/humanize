"""MiniMax Code's models: what `mcode provider list` says was added, then MiniMax's own."""

from __future__ import annotations

import json
from typing import Any

from hmz.harnessdrivers.builtin.mcode.mcode_driver.mcode_listing import MODELS, read
from hmz.harnessdrivers.builtin.mcode.mcode_driver.mcode_profile import PROFILE

#: What `mcode provider list --json` prints: one model chosen, a provider switched off, and a
#: model with no id.
LISTED = {
    "providers": [
        {
            "providerId": "gw",
            "models": [
                {"modelId": "a"},
                {"modelId": "b", "selected": True},
            ],
        },
        {
            "providerId": "off",
            "enabled": False,
            "models": [{"modelId": "c"}],
        },
        {"providerId": "x", "models": [{"modelId": ""}]},
    ]
}


def _answering(said: dict[str, Any], asked: list[tuple[Any, ...]]) -> Any:
    def run(*argv: Any, **_: Any) -> str:
        asked.append(argv)
        return json.dumps(said)

    return run


def test_ask_mcode_puts_the_selected_model_first() -> None:
    asked: list[tuple[Any, ...]] = []
    found = read(PROFILE, _answering(LISTED, asked))
    assert asked == [(["provider", "list", "--json"],)]
    assert [one.name for one in found[:2]] == ["gw/b", "gw/a"]
    assert all(one.efforts == () for one in found[:2])
    assert "off/c" not in [one.name for one in found]
    assert len(found) > 2  # MiniMax's own after what was added


def test_minimax_own_models_take_the_rungs_their_table_says() -> None:
    found = read(PROFILE, _answering({"providers": []}, []))
    assert [(one.name, one.efforts) for one in found] == list(MODELS)
