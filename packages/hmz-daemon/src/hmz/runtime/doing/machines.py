"""Canonical alias module for :mod:`hmz.runtime.doing.runtimes` (`Machines`)."""

from __future__ import annotations

from .runtimes import (
    CHECKING,
    DESCRIBING,
    Checked,
    Described,
    Discovered,
    Runtimes,
    checked,
)

Machines = Runtimes

__all__ = [
    "CHECKING",
    "DESCRIBING",
    "Checked",
    "Described",
    "Discovered",
    "Machines",
    "Runtimes",
    "checked",
]
