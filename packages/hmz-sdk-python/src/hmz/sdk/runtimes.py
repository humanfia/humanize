"""Backward-compatible `Runtimes` alias delegating to `Machines` (`machines.*`)."""

from __future__ import annotations

from .machines import Checked, Machines

__all__ = ["Checked", "Runtimes"]


class Runtimes(Machines):
    """Backward-compatible alias for :class:`hmz.sdk.machines.Machines`."""
