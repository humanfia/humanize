"""The kinds of token each of Humanize's own drivers reads out of its CLI's reports.

Kept here rather than asked of the class driving the CLI, whose import `driver.info` would
otherwise wait for. A test holds each to what that class says.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor.harnessed import HarnessDriver

__all__ = ["reported"]

#: Where Humanize's own drivers are.
_OWN = "hmz.harnessdrivers.builtin."

_MOST = ("cache_read", "cache_write", "input", "output")

#: By the package of the driver.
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
    module = type(driver).__module__
    if not module.startswith(_OWN):
        return []
    return sorted(_REPORTED.get(module.removeprefix(_OWN).partition(".")[0], ()))
