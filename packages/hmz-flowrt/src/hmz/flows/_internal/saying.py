"""The values of `hmz.flows` as the contract writes them, and back."""

from __future__ import annotations

import datetime
import math
from typing import TYPE_CHECKING, Any

from hmz.flows.agents import Budget, Graceful, Permission, Rule, Usage

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "budget_of",
    "budget_said",
    "number_said",
    "permission_of",
    "permission_said",
    "usage_of",
]


def number_said(value: float) -> float | str:
    """A number, or the name of one JSON has no way to write.

    Raises:
      TypeError: It is none.
      ValueError: It is a text that says none.
      OverflowError: No float holds it.
    """
    if type(value) is not int:
        value = float(value)
    if math.isfinite(value):
        return value
    if math.isnan(value):
        return "NaN"
    return "Infinity" if value > 0 else "-Infinity"


def budget_said(budget: Budget) -> dict[str, Any]:
    """A budget, a limit it does not set left out."""
    said: dict[str, Any] = {}
    if budget.duration is not None:
        said["duration"] = budget.duration.total_seconds()
    if budget.cost is not None:
        said["cost"] = number_said(budget.cost)
    if budget.output_tokens is not None:
        said["output_tokens"] = budget.output_tokens
    graces = budget.graces
    said["graceful"] = {
        "duration": graces.duration,
        "cost": graces.cost,
        "output_tokens": graces.output_tokens,
    }
    return said


def budget_of(said: Mapping[str, Any]) -> Budget:
    """What is left of a budget, which may be nothing of a limit, or no limit at all."""
    duration, cost = said.get("duration"), said.get("cost")
    graces = said.get("graceful", {})
    each = tuple(
        bool(graces.get(one, True)) for one in ("duration", "cost", "output_tokens")
    )
    return Budget.model_construct(
        duration=None if duration is None else datetime.timedelta(seconds=duration),
        cost=None if cost is None else float(cost),
        output_tokens=said.get("output_tokens"),
        graceful=each[0]
        if len(set(each)) == 1
        else Graceful(duration=each[0], cost=each[1], output_tokens=each[2]),
    )


def usage_of(said: Mapping[str, Any]) -> Usage:
    """What was spent."""
    return Usage.model_construct(
        duration=datetime.timedelta(seconds=said["duration"]),
        cost=float(said["cost"]),
        output_tokens=said["output_tokens"],
        cost_complete=said["cost_complete"],
        cost_accounted=said["cost_accounted"],
        api_equivalent=float(said["api_equivalent"]),
    )


def permission_said(permission: Permission) -> dict[str, Any]:
    """A permission, its rules in the order they are said."""
    return {
        "preset": permission.preset,
        "network": permission.network,
        "granular": [
            {"path": one.path, "access": str(one.access)} for one in permission.granular
        ],
    }


def permission_of(said: Mapping[str, Any]) -> Permission:
    """A permission as it was granted."""
    return Permission(
        said["preset"],
        said["network"],
        tuple(Rule(one["path"], one["access"]) for one in said["granular"]),
    )
