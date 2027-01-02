"""The kinds of token each of Humanize's own drivers reads out of its CLI's reports.

Kept here rather than asked of the class driving the CLI, whose import `driver.info` would
otherwise wait for. A test holds each to what that class says.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .finding import builtin

if TYPE_CHECKING:
    from hmz.harnessdrivers._engine.harnessed import HarnessDriver

__all__ = ["reported"]

_MOST = ("cache_read", "cache_write", "input", "output")

#: By the directory of the driver, which its package is named after.
_REPORTED: dict[str, tuple[str, ...]] = {
    "agy": ("cache_read", "input", "output", "reasoning"),
    "claude": _MOST,
    "codex": _MOST,
    "cursor_agent": _MOST,
    "devin": _MOST,
    "dsh": _MOST,
    "grok": _MOST,
    "kimi": _MOST,
    "litellm": _MOST,
    "mcode": _MOST,
    "mimo": (*_MOST, "reasoning"),
    "omp": _MOST,
    "opencode": (*_MOST, "reasoning"),
    "pi": _MOST,
    "qwen": _MOST,
}


def reported(driver: HarnessDriver) -> list[str]:
    """The kinds of token `driver` reports, sorted; none where that is not known."""
    package = type(driver).__module__.partition(".")[0]
    name = package.removesuffix("_driver")
    at = getattr(sys.modules.get(package), "__file__", None)
    # One of the user's may be called as one of these is.
    if at is None or not Path(at).is_relative_to(builtin() / name / package):
        return []
    return sorted(_REPORTED.get(name, ()))
