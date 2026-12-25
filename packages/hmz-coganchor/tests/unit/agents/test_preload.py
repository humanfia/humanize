"""`hmz.coganchor.agents.preload`: what a Node CLI's own runtime says it did."""

from __future__ import annotations

import gc
from typing import NoReturn

import pytest

from hmz.coganchor.agents.hooks import Hooks, Moment, Occasion, Verdict
from hmz.coganchor.agents.preload import Watch, reported


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('{"did": "spawn", "what": "ls -la"}', ("spawn", "ls -la")),
        ('{"did": "quiet"}', ("quiet", "")),
        ('{"did": "read", "what": 3}', ("read", "")),
        ('{"did": ""}', None),
        ('{"what": "x"}', None),
        ('["spawn"]', None),
        ("not json", None),
    ],
)
def test_reported(line: str, said: tuple[str, str] | None) -> None:
    assert reported(line) == said


def test_a_watch_tells_the_hooks_what_the_runtime_did() -> None:
    hooks = Hooks(frozenset(Moment), "agent-1")
    told: list[Occasion] = []
    hooks.on(Moment.PRE_TOOL_USE, told.append)

    def raises(_: Occasion) -> NoReturn:
        raise RuntimeError

    hooks.on(Moment.PRE_TOOL_USE, raises)
    hooks.on(Moment.PRE_TOOL_USE, lambda _: Verdict(refused=True))  # told, not asked
    watch = Watch(hooks)
    watch.tells('{"did": "spawn", "what": "git status"}')
    watch.tells("garbage")
    assert told == [
        Occasion(
            moment=Moment.PRE_TOOL_USE,
            agent="agent-1",
            tool="spawn",
            about="git status",
        )
    ]


def test_a_watch_whose_agent_has_gone_tells_nobody() -> None:
    told: list[Occasion] = []
    hooks = Hooks(frozenset(Moment), "gone")
    hooks.on(Moment.PRE_TOOL_USE, told.append)
    watch = Watch(hooks)
    del hooks
    gc.collect()
    watch.tells('{"did": "spawn"}')
    assert told == []
