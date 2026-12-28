"""What a row of MiniMax Code's log says was spent."""

from __future__ import annotations

from hmz.harnessdrivers.builtin.mcode.mcode_driver import McodeDriver


def test_an_answer_is_what_its_request_spent_and_a_prompt_is_nothing() -> None:
    tallying = McodeDriver().tallying()
    # Its cached read is said under both names there are for it, and is one read.
    usage = {"input": 2, "output": 3, "cacheRead": 4, "cache_read": 4, "cacheWrite": 0}
    answer = {
        "message": {
            "role": "assistant",
            "provider": "minimax",
            "model": "m2",
            "usage": usage,
            "timestamp": 1_767_225_600_000,
        }
    }

    assert tallying.spent(answer) == (
        "minimax/m2",
        9,
        {"input": 2.0, "output": 3.0, "cache_read": 4.0},
        None,
    )
    assert tallying.spent({"message": {"role": "user", "usage": usage}}) == (
        None,
        0,
        {},
        None,
    )
    assert tallying.written(answer) == 1_767_225_600.0
    assert not tallying.everywhere
