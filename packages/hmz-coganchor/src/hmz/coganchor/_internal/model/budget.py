"""What a run, a flow call or one turn may spend, what it has spent, and what stops it.

A budget is set three ways -- by a flow on itself or a turn, by whoever calls a flow, and by
`-p budget.<limit>=` on a command line or the sheet the terminal interface draws -- and is read
by the runtime that holds a run to it. Written here, at the bottom, so that a frontend reading a
budget off a line, or catching the one a run ran out of, names neither the flow API nor the
runtime. The flow API hands a flow these same classes under its own names.
"""

from __future__ import annotations

import datetime
import decimal
import enum
import math
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, cast

import pydantic

from hmz.coganchor._internal.model import (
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


class Graceful(pydantic.BaseModel):
    """Which of a budget's limits let the turn under way when it is reached finish.

    Each limit is graceful on its own: a limit that is graceful lets the turn under way finish
    when it is reached, and one that is not cuts the turn off at once, whatever the others do.

    Attributes:
      duration: Whether reaching the duration lets the turn finish.
      cost: Whether reaching the cost lets the turn finish.
      output_tokens: Whether reaching the output tokens lets the turn finish.
    """

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    duration: bool = True
    cost: bool = True
    output_tokens: bool = True


class Budget(pydantic.BaseModel):
    """How much a run, a flow call or one turn may spend before it is stopped.

    At least one limit is set. A flow's effective budget is the tighter of its own and what
    remains of its caller's: `duration` is a deadline shared by everything under it, while
    cost and tokens spent anywhere under a flow count against every flow above it.

    `Budget(cost=math.inf)` is what "unlimited" is written as, and survives `model_dump_json`
    and `model_validate_json`, infinity being written as the string `"Infinity"`.

    Attributes:
      duration: How long it may take, counted from when it started.
      cost: How much it may spend, in USD.
      output_tokens: How many tokens its agents may write.
      graceful: Whether the turn under way when a limit is reached is let finish before the
        flow is stopped, or is interrupted at once: one flag for every limit, or a
        :class:`Graceful` with one apiece -- which, its three flags agreeing, is read as the
        one flag they agree on.

    Raises:
      pydantic.ValidationError: If no limit is set, or one is negative.
    """

    model_config = pydantic.ConfigDict(
        frozen=True, extra="forbid", ser_json_inf_nan="strings"
    )

    duration: datetime.timedelta | None = pydantic.Field(
        default=None, ge=datetime.timedelta(0)
    )
    cost: float | None = pydantic.Field(default=None, ge=0)
    output_tokens: int | None = pydantic.Field(default=None, ge=0)
    graceful: bool | Graceful = True

    @pydantic.field_validator("graceful")
    @classmethod
    def _agreeing(
        cls,
        graceful: bool | Graceful,  # noqa: FBT001 -- the field, as pydantic hands it on
    ) -> bool | Graceful:
        if not isinstance(graceful, Graceful):
            return graceful
        flags = {graceful.duration, graceful.cost, graceful.output_tokens}
        return flags.pop() if len(flags) == 1 else graceful

    @pydantic.model_validator(mode="after")
    def _limits_something(self) -> Self:
        if self.duration is None and self.cost is None and self.output_tokens is None:
            raise ValueError(
                "a budget sets at least one of duration, cost, output_tokens"
            )
        return self

    @property
    def graces(self) -> Graceful:
        """`graceful` with one flag apiece for each limit, whichever way it was given."""
        graceful = self.graceful
        if isinstance(graceful, Graceful):
            return graceful
        return _GRACEFUL if graceful else _HARD


#: What `Budget.graces` is for a budget whose one flag says it for every limit.
_GRACEFUL = Graceful()
_HARD = Graceful(duration=False, cost=False, output_tokens=False)


class Counting(enum.IntEnum):
    """How well what was spent is known: each figure is as good as the worst of what made it.

    Ordered, worst first, so that what several spends come to is the least of them, and a
    figure only ever degrades.

    Attributes:
      UNKNOWN: Not known: some of it could not be priced, or was not reported at the model
        that served it, or may be spent where nothing counts it.
      ACCOUNTED: Counted from a backend's own per-response records under controls Humanize
        verified, each response priced at the model its record names; what the records cannot
        see is a stated residual, never a bound.
      EXACT: Every token reported at the model that served it, at a price the run's list
        gives it.
    """

    UNKNOWN = 0
    ACCOUNTED = 1
    EXACT = 2


class Billing(enum.Enum):
    """How what an attempt spends is paid for, which says what its figure in dollars is.

    Attributes:
      METERED: Per use, at the backend's rates: the figure is a list-price estimate of what is
        billed.
      SUBSCRIBED: Under a subscription sign-in whose plan includes its use -- a ChatGPT plan,
        or a claude.ai plan that includes Claude Code's use -- that Humanize verified: the
        figure is API-equivalent, the same use priced at list rates, a convention for budgeting
        rather than what the subscription charges.
    """

    METERED = enum.auto()
    SUBSCRIBED = enum.auto()


class Strictness(enum.Enum):
    """How a machine holds a finite cost limit: its `strict_cost_caps` setting, as read.

    Attributes:
      OFF: A cost limit that cannot hold what is spent against it is said once, and the run
        goes on.
      EXACT: Such a limit refuses the run, and holds only what is known exactly
        (:attr:`Counting.EXACT`).
      ACCOUNTED: The same, and it also holds what is accounted (:attr:`Counting.ACCOUNTED`).
    """

    OFF = "off"
    EXACT = "exact"
    ACCOUNTED = "accounted"

    def holds(self, counting: Counting) -> bool:
        """Whether a strict cost limit can hold spending known this well; anything, when off."""
        if self is Strictness.EXACT:
            return counting is Counting.EXACT
        if self is Strictness.ACCOUNTED:
            return counting >= Counting.ACCOUNTED
        return True


class Usage(pydantic.BaseModel):
    """What has been spent so far.

    Attributes:
      duration: How long the agents spent taking turns.
      cost: What the turns cost, in USD: all of it where `cost_complete` says so, and
        otherwise only what could be counted of it.
      output_tokens: How many tokens the agents wrote.
      cost_complete: Whether `cost` is all the turns cost. False where some of what they
        spent could not be priced -- a model the price list has no price for, or none
        named, a kind of token the list gives that model no price of its own for, tokens
        whose long-context tier the CLI leaves unknown, tokens served at a service tier
        Humanize has no price for at that model, a web search -- was spent by a CLI that
        does not report every token at the model that served it, was spent in a turn its
        CLI cannot say exactly what it spent of (a try left before its CLI said all it
        spent, among others), or was spent in a turn given up on while its CLI could still
        be spending; and false from then on, for everything it counts: what a run spent is
        not known once any of it is not, and is never $0.
      cost_accounted: Whether `cost` is all the turns cost where what is accounted counts as
        well as what is exact (:class:`Counting`): true wherever `cost_complete` is, and also
        where some of it was counted from a backend's own per-response records under
        controls Humanize verified. False, and false from then on, as `cost_complete` is,
        for spending neither exact nor accounted. Not given, it is as `cost_complete` says:
        nothing is taken for accounted that did not say it was.
      api_equivalent: What of `cost` was spent under a subscription sign-in Humanize verified
        (:attr:`Billing.SUBSCRIBED`), priced at list rates as though it were billed: a
        convention for budgeting, not what the subscription charges -- which can bill use past
        its allowance, or nothing more. Never below 0 nor above `cost`; the rest of `cost` is a
        list-price estimate of billed spend: one given outside that is held to it
        (:func:`api_part`).
    """

    model_config = pydantic.ConfigDict(
        frozen=True, extra="forbid", ser_json_inf_nan="strings"
    )

    duration: datetime.timedelta = datetime.timedelta(0)
    cost: float = 0.0
    output_tokens: int = 0
    cost_complete: bool = True
    cost_accounted: bool = True
    api_equivalent: float = 0.0

    @pydantic.model_validator(mode="before")
    @classmethod
    def _as_said(cls, data: object) -> object:
        """Either flag not given, as the other one says, where only one of them is.

        A `cost_accounted` not given is as `cost_complete` says, and a `cost_complete` not
        given beside a `cost_accounted` that is false is false: neither ever claims more than
        what was said.
        """
        if not isinstance(data, Mapping):
            return data
        given = dict(cast("Mapping[str, Any]", data))
        if "cost_accounted" not in given and "cost_complete" in given:
            given["cost_accounted"] = given["cost_complete"]
        if "cost_complete" not in given and given.get("cost_accounted") is False:
            given["cost_complete"] = False
        return given

    @pydantic.field_validator("api_equivalent")
    @classmethod
    def _within_cost(
        cls, api_equivalent: float, info: pydantic.ValidationInfo
    ) -> float:
        """Held between 0 and `cost`, read as numbers both (:func:`api_part`)."""
        cost = info.data.get("cost")
        return api_part(api_equivalent, cost if isinstance(cost, float) else math.inf)

    @pydantic.model_validator(mode="after")
    def _complete_is_accounted(self) -> Self:
        if self.cost_complete and not self.cost_accounted:
            msg = "a cost that is complete is accounted too: cost_complete implies it"
            raise ValueError(msg)
        return self


def api_part(api_equivalent: float, cost: float) -> float:
    """What of `cost` a sum of API-equivalent dollars comes to, as `Usage.api_equivalent` holds it.

    A sum kept beside the sum of `cost` -- each charge adding to both, each correction taking
    from both -- can stray past either end by what floating point rounds off: it is held
    between 0 and `cost` (0 where rounding left `cost` itself below it).
    """
    return min(max(api_equivalent, 0.0), max(cost, 0.0))


class FlowException(Exception):  # noqa: N818 -- the root the flow API's spec names
    """The root of every exception the flow API raises.

    Catching it catches everything a flow, its agents or its environments can fail with,
    and nothing else: a bug in the flow's own code is still the `KeyError` it was.
    """


class FlowRuntimeError(FlowException):
    """Humanize refused something, or something it holds a run to ran out."""


class BudgetExceeded(FlowRuntimeError):  # noqa: N818 -- named for what happened
    """A flow's budget, or the budget of a flow above it, is spent.

    Sticky: once a flow's budget is spent, every later turn of that flow and its children
    raises again rather than spending more.

    Attributes:
      own: Whether `run` raised it for the turn's own `budget` while every budget above the
        turn still has some left -- a turn cut short that the flow may go on from -- rather
        than for a budget of the flow or one above it, which every later turn would hit too.
    """

    own: bool = False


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
