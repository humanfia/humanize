"""What everything that is drawn for a flow is drawn with."""

from __future__ import annotations

import random


class Drawing:
    """The chance a flow is drawn by, and what has been drawn of it so far."""

    def __init__(self, seed: int, holds: bool) -> None:
        self.by = random.Random(seed)  # noqa: S311 -- the same again of the same seed
        self.holds = holds
        self.count = 0
        self.held = False
        self.children: list[str] = []
        self.made: list[str] = []
        self.tools = False
        self.pools = False

    def some(self, of: tuple[str, ...], most: int) -> list[str]:
        return self.by.sample(of, self.by.randint(0, most))

    def name(self, of: str) -> str:
        self.count += 1
        return f"{of}{self.count}"

    def agent(self) -> str:
        return self.by.choice(["worker", "worker", "worker", "other"])

    def statement(self, deep: int) -> list[str]:
        """The lines of one thing a flow does, `deep` inside others."""
        raise NotImplementedError
