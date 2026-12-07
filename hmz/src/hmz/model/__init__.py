"""What every layer of Humanize says to every other, and nothing that does any of it.

The refusals a run is turned away with and the durations a person writes are read by the
command line, the terminal interface, the SDK and the daemon alike, and made by the runtime.
Written here, at the bottom, a client names them without reaching up into the runtime that
raises them: each is a type or a pure function, holding no state and touching no file.
"""

from __future__ import annotations

import datetime
import functools
import math
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pydantic

__all__ = [
    "AgentSpecError",
    "BudgetSpecError",
    "EnvSpecError",
    "ParamSpecError",
    "Refused",
    "SpecError",
    "parse_duration",
]


class Refused(ValueError):  # noqa: N818 -- named for what happened, as the flow API names its own
    """A run refused before anything of it ran: a line, or a setup, to correct.

    The message says what, in words; the exception it was refused for is its cause.

    Attributes:
      code: The error code a daemon refused it with, 409 for a host's refusal, and 0 for one
        made in this process.
      data: The error's further fields, or nothing.
    """

    def __init__(
        self, message: str, *, code: int = 0, data: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data: dict[str, Any] = dict(data or {})


class SpecError(ValueError):
    """A flag's value that cannot be read. The message says which flag and what is wrong."""


class AgentSpecError(SpecError):
    """An `-a` that is not `<role>=<harness>[@<provider>]/<model>[:<effort>]`."""


class EnvSpecError(SpecError):
    """An `-e` that is not `<role>=<backend>[@<provider>][/<workdir>]`."""


class ParamSpecError(SpecError):
    """A `-p` that is not `<key>=<value>`."""


class BudgetSpecError(ParamSpecError):
    """A `-p budget.<limit>=` that is not a budget."""


#: What each unit of a written duration is, in seconds.
_UNITS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}

#: A duration written in units, as `1h30m` or `2d` or `1.5h`.
_UNITED = re.compile(r"(?:\d+(?:\.\d+)?[wdhms])+")
_UNIT = re.compile(r"(\d+(?:\.\d+)?)([wdhms])")


@functools.cache
def _iso() -> pydantic.TypeAdapter[datetime.timedelta]:
    """What reads the ISO 8601 and `HH:MM:SS` forms of a duration.

    Imported when a duration is first written that way, so that naming a refusal here costs
    no validation library.
    """
    import pydantic

    return pydantic.TypeAdapter(datetime.timedelta)


def parse_duration(text: str) -> datetime.timedelta:
    """Reads a duration as a person writes one.

    Args:
      text: Seconds (`90`, `1.5`); units of weeks, days, hours, minutes and seconds, each at
        most once (`1h30m`, `2d`, `90s`); ISO 8601 (`PT1H30M`); or `HH:MM:SS`.

    Returns:
      The duration.

    Raises:
      ValueError: If it is none of those, or is negative or not finite.
    """
    said = text.strip()
    try:
        seconds = float(said)
    except ValueError:
        pass
    else:
        return _seconds(seconds, text)
    if _UNITED.fullmatch(said.lower()):
        parts = _UNIT.findall(said.lower())
        units = [unit for _, unit in parts]
        if len(set(units)) != len(units):
            raise ValueError(f"{text!r} names a unit twice")
        return _seconds(sum(float(n) * _UNITS[unit] for n, unit in parts), text)
    import pydantic

    try:
        read = _iso().validate_python(said)
    except pydantic.ValidationError:
        raise ValueError(
            f"{text!r} is not a duration: use seconds, 1h30m, or ISO 8601 like PT1H30M"
        ) from None
    if read < datetime.timedelta(0):
        raise ValueError(f"{text!r} is negative")
    return read


def _seconds(seconds: float, text: str) -> datetime.timedelta:
    """A number of seconds as a duration, refusing what no duration is."""
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(
            f"{text!r} is not a valid duration: must be finite and not negative"
        )
    try:
        return datetime.timedelta(seconds=seconds)
    except OverflowError:
        raise ValueError(f"duration {text!r} is too long") from None
