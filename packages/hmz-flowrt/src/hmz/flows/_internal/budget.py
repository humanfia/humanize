"""Budget, usage, and base flow exceptions owned by `hmz-flowrt`."""

from __future__ import annotations

import datetime
import math
from collections.abc import Mapping
from typing import Any, Self, cast

import pydantic

__all__ = [
    "Budget",
    "BudgetExceeded",
    "FlowException",
    "FlowRuntimeError",
    "Graceful",
    "Usage",
    "api_part",
]


class Graceful(pydantic.BaseModel):
    """Which of a budget's limits let the turn under way when it is reached finish."""

    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    duration: bool = True
    cost: bool = True
    output_tokens: bool = True


class Budget(pydantic.BaseModel):
    """How much a run, a flow call or one turn may spend before it is stopped."""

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
        graceful: bool | Graceful,  # noqa: FBT001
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


_GRACEFUL = Graceful()
_HARD = Graceful(duration=False, cost=False, output_tokens=False)


class Usage(pydantic.BaseModel):
    """What has been spent so far."""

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
        cost = info.data.get("cost")
        return api_part(api_equivalent, cost if isinstance(cost, float) else math.inf)

    @pydantic.model_validator(mode="after")
    def _complete_is_accounted(self) -> Self:
        if self.cost_complete and not self.cost_accounted:
            msg = "a cost that is complete is accounted too: cost_complete implies it"
            raise ValueError(msg)
        return self


def api_part(api_equivalent: float, cost: float) -> float:
    """Clamp API-equivalent dollars within `[0, max(cost, 0)]`."""
    return min(max(api_equivalent, 0.0), max(cost, 0.0))


class FlowException(Exception):  # noqa: N818 -- the root the flow API's spec names
    """The root of every exception the flow API raises."""


class FlowRuntimeError(FlowException):
    """Humanize refused something, or something it holds a run to ran out."""


class BudgetExceeded(FlowRuntimeError):  # noqa: N818 -- named for what happened
    """A flow's budget, or the budget of a flow above it, is spent."""

    own: bool = False
