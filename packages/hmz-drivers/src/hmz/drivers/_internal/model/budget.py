"""What a run, a flow call or one turn may spend, what it has spent, and what stops it.

A budget is set three ways -- by a flow on itself or a turn, by whoever calls a flow, and by
`-p budget.<limit>=` on a command line or the sheet the terminal interface draws -- and is read
by the runtime that holds a run to it. Written here, at the bottom, so that a frontend reading a
budget off a line, or catching the one a run ran out of, names neither the flow API nor the
runtime. The flow API hands a flow these same classes under its own names.
"""

from __future__ import annotations

import decimal
import math
import re
from typing import TYPE_CHECKING, Any

import pydantic

from hmz.drivers._internal.model import (
    BUDGET,
    KEY,
    BudgetSpecError,
    ParamSpecError,
    flag_items,
    parse_duration,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "Billing",
    "Budget",
    "BudgetExceeded",
    "Counting",
    "FlowException",
    "FlowRuntimeError",
    "Graceful",
    "Strictness",
    "Usage",
    "api_part",
    "parse_budget",
    "parse_params",
]


from hmz.coganchor.types import Billing, Counting, Strictness
from hmz.flows import (
    Budget,
    BudgetExceeded,
    FlowException,
    FlowRuntimeError,
    Graceful,
    Usage,
)


def api_part(api_equivalent: float, cost: float) -> float:
    """Clamp API-equivalent dollars within `[0, max(cost, 0)]`."""
    return min(max(api_equivalent, 0.0), max(cost, 0.0))


# ------------------------------------------------------------------------ the command line


def parse_params(values: Sequence[str]) -> dict[str, str]:
    """Reads every `-p` that is a param of the flow's.

    Args:
      values: What each `-p` was given.

    Returns:
      Each key and its value, exactly as written after the `=`. What the value means is the
      flow's params model's to say. A `budget.<limit>` is the run's rather than the flow's,
      and is left to :func:`parse_budget`.

    Raises:
      ParamSpecError: For an item that is not `<key>=<value>`, for `budget` with no limit,
        and for a key given twice.
    """
    return {
        key: value
        for key, value in _params(values).items()
        if not key.startswith(f"{BUDGET}.")
    }


def _params(values: Sequence[str]) -> dict[str, str]:
    """Every `-p`, the flow's params and the budget's limits alike, by key.

    Raises:
      ParamSpecError: For an item that is not `<key>=<value>`, for `budget` with no limit,
        and for a key given twice.
    """
    params: dict[str, str] = {}
    for item in flag_items(values, "-p", ParamSpecError):
        key, written, value = item.partition("=")
        key = key.strip()
        if not written or not KEY.fullmatch(key):
            raise ParamSpecError(f"-p {item!r}: expected <key>=<value>")
        if key == BUDGET:
            raise ParamSpecError(
                f"-p {item!r}: a budget is given a limit at a time, as budget.cost=5"
            )
        if key in params:
            raise ParamSpecError(f"-p: {key!r} is given twice")
        params[key] = value
    return params


#: The limits a budget sets.
_LIMITS = ("duration", "cost", "output_tokens")

#: What a budget takes, each as `-p budget.<name>=`, and nothing else: its limits, whether
#: every limit is graceful, and whether one limit is, which overrides that.
_BUDGET = (*_LIMITS, "graceful", *(f"graceful.{one}" for one in _LIMITS))

#: A count of tokens, as `200000`, `200_000`, `200k` or `1.5m`.
_TOKENS = re.compile(r"(\d+(?:\.\d+)?)([km]?)")

_YES = frozenset({"1", "true", "yes", "on"})
_NO = frozenset({"0", "false", "no", "off"})


def _cost(text: str) -> float:
    """A cost in USD, with or without a `$`, `inf` for no limit."""
    try:
        cost = float(text.strip().removeprefix("$"))
    except ValueError:
        raise ValueError(f"{text!r} is not a valid USD cost") from None
    if math.isnan(cost) or cost < 0:
        raise ValueError(f"{text!r} is not a valid USD cost")
    return cost


def _tokens(text: str) -> int:
    """A count of tokens: a whole number, or thousands and millions as `k` and `m`."""
    said = text.strip().lower().replace("_", "")
    read = _TOKENS.fullmatch(said)
    if read is None:
        raise ValueError(
            f"{text!r} is not a valid token count: expected a number like 200000 "
            "or 200k"
        )
    # Decimal rather than float, so that 1.001k is 1001 and a long count stays exact.
    count = decimal.Decimal(read[1]) * {"": 1, "k": 1_000, "m": 1_000_000}[read[2]]
    if count != count.to_integral_value():
        raise ValueError(f"{text!r} must be a whole number of tokens")
    return int(count)


def _flag(text: str) -> bool:
    """A yes or no."""
    said = text.strip().lower()
    if said in _YES:
        return True
    if said in _NO:
        return False
    raise ValueError(f"{text!r} must be true or false")


def parse_budget(values: Sequence[str]) -> Budget | None:
    """Reads every `-p budget.<limit>=` into one budget.

    Args:
      values: What each `-p` was given: of which `budget.duration=`, `budget.cost=`,
        `budget.output_tokens=`, `budget.graceful=` and `budget.graceful.<limit>=` are
        read, each at most once across all of them, and the flow's own params left alone.

    Returns:
      The budget, or None where no `-p` named a limit.

    Raises:
      ParamSpecError: For a `-p` that cannot be read at all.
      BudgetSpecError: For an unknown limit, a value that cannot be read, or a budget that
        limits nothing.
    """
    said = {
        key.removeprefix(f"{BUDGET}."): value
        for key, value in _params(values).items()
        if key.startswith(f"{BUDGET}.")
    }
    if not said:
        return None
    for key in said:
        if key not in _BUDGET:
            raise BudgetSpecError(
                f"-p {BUDGET}.{key}: not a limit; one of "
                f"{', '.join(f'{BUDGET}.{one}' for one in _BUDGET)}"
            )
    readers = {
        "duration": parse_duration,
        "cost": _cost,
        "output_tokens": _tokens,
        "graceful": _flag,
    }
    fields: dict[str, Any] = {}
    graces: dict[str, bool] = {}
    for key, value in said.items():
        _, graceful, limit = key.partition("graceful.")
        try:
            if graceful:
                graces[limit] = _flag(value)
            else:
                fields[key] = readers[key](value)
        except ValueError as error:
            raise BudgetSpecError(f"-p {BUDGET}.{key}: {error}") from error
    if graces:
        every = fields.get("graceful", True)
        fields["graceful"] = Graceful.model_validate(
            dict.fromkeys(_LIMITS, every) | graces
        )
    try:
        return Budget.model_validate(fields)
    except pydantic.ValidationError as error:
        raise BudgetSpecError(
            f"-p {BUDGET}.*: {'; '.join(one['msg'] for one in error.errors())}"
        ) from error
