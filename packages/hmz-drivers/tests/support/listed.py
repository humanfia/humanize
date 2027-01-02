"""The skills of a harness, as its driver lists them."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from hmz.harnessdrivers._engine import harnessed

if TYPE_CHECKING:
    from hmz.harnessdrivers._engine.skills import Skill


def skills(harness: str, workspace: Path | None = None) -> list[Skill]:
    """What the driver of a harness says its CLI would load for work in a directory."""
    driver = harnessed.capable(harness, harnessed.CanListSkills)
    assert driver is not None, f"{harness} lists no skills"
    return driver.skills((workspace or Path.cwd()).absolute())
