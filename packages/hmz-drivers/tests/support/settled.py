"""The settings file of a test, written as whoever sits at the machine would have it."""

from __future__ import annotations

from typing import Any

import tomlkit

from hmz.drivers._internal import settings


def writes(**held: Any) -> None:
    """Has the test's settings file hold these, and keep what it held beside them."""
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(tomlkit.dumps(settings.read() | held), encoding="utf-8")
