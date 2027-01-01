"""Where an environment's machine is, as `-e` names it after the role."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import PurePosixPath

__all__ = ["where"]


def where(driver: str, provider: str, workdir: str | PurePosixPath = "") -> str:
    """Where an environment is, as `-e` spells it after `<role>=`.

    Args:
      driver: Which kind of machine.
      provider: Which one: a saved runtime's name, an ssh host in brackets, or "" for this
        machine.
      workdir: The directory there -- absolute, or `~/...` --, or "" for none written.

    Returns:
      `<driver>[@<provider>][/<workdir>]`.
    """
    named = f"@{provider}" if provider else ""
    at = str(workdir).lstrip("/")
    return f"{driver}{named}/{at}" if workdir else f"{driver}{named}"
