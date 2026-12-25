"""What every layer of Humanize says to every other, and nothing that does any of it.

The refusals a run is turned away with, the flags and durations a person writes, are read by
the command line, the terminal interface, the SDK and the daemon alike, and made by the runtime.
Written here, at the bottom, a client names them without reaching up into the runtime that
raises them: each is a type or a pure function, holding no state and touching no file.
"""

from __future__ import annotations

import datetime
import functools
import math
import re
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    import pydantic

__all__ = [
    "BUDGET",
    "KEY",
    "AgentSpecError",
    "BudgetSpecError",
    "EnvSpecError",
    "ParamSpecError",
    "Refused",
    "SpecError",
    "as_refused",
    "flag_items",
    "is_refused",
    "parse_duration",
    "role_items",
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


def is_refused(error: BaseException) -> bool:
    """Whether `error` is a `Refused` (daemon-internal or standalone SDK `hmz.sdk.Refused`)."""
    if isinstance(error, Refused):
        return True
    for cls in type(error).__mro__:
        try:
            name = cls.__name__
            module = cls.__module__
        except Exception:  # noqa: BLE001, S112 -- hostile exception metaclasses must never crash classification
            continue
        if name == "Refused" and module.startswith("hmz."):
            return True
    return False


def as_refused(error: BaseException) -> Refused | None:
    """Returns `error` as a daemon `Refused`, or `None` if it is not a refusal."""
    if isinstance(error, Refused):
        return error
    if not is_refused(error):
        return None
    code = getattr(error, "code", 0)
    raw_data: Any = getattr(error, "data", None)
    data: dict[str, Any] | None = (
        dict(cast("dict[str, Any]", raw_data)) if isinstance(raw_data, dict) else None
    )
    converted = Refused(
        str(error),
        code=code if isinstance(code, int) else 0,
        data=data,
    )
    converted.__cause__ = error.__cause__
    return converted


class SpecError(ValueError):
    """A flag's value that cannot be read. The message says which flag and what is wrong."""


class AgentSpecError(SpecError):
    """An `-a` that is not `<role>=<harness>[@<provider>]/<model>[:<effort>]`."""


class EnvSpecError(SpecError):
    """An `-e` that is not `<role>=<driver>[@<provider>][/<workdir>]`."""


class ParamSpecError(SpecError):
    """A `-p` that is not `<key>=<value>`."""


class BudgetSpecError(ParamSpecError):
    """A `-p budget.<limit>=` that is not a budget."""


#: The param a run's budget is given under, a limit apiece as `budget.<limit>`: the run's,
#: and so never a flow's.
BUDGET = "budget"

#: What a key is: a param's, or one limit of the budget, or whether one limit is graceful.
_WORD = rf"(?:{BUDGET}\.(?:graceful\.)?)?[A-Za-z_][\w-]*"

#: Where one item of a flag ends and the next begins: a comma followed by a key and `=`,
#: with any spaces between them, which are the separator's rather than the next item's. A
#: comma inside `[...]` is never one: cursor-agent's models carry their own `key=value`
#: lists there, as `gemini-4-carbon[context=1m,reasoning_effort=high]`.
_ITEMS = re.compile(rf",(?![^\[\]]*\])\s*(?={_WORD}=)")

#: What a key is, which is what `_ITEMS` splits before.
KEY = re.compile(_WORD)


def flag_items(
    values: Sequence[str], flag: str, refused: type[SpecError]
) -> Iterator[str]:
    """Every item of every occurrence of one flag, in the order they were written.

    Each of `-a`, `-e` and `-p` takes any number of occurrences, and each occurrence a
    comma-separated list. A comma separates two items only where what follows it -- spaces
    aside -- is a key and `=`, so a value may hold commas of its own -- `tags=a,b,c` is one
    param -- and may not hold `,<key>=`.

    Args:
      values: What each occurrence of the flag was given.
      flag: The flag, as a refusal names it.
      refused: What an empty item is refused as.

    Raises:
      SpecError: `refused`, for an empty item.
    """
    for value in values:
        for item in _ITEMS.split(value):
            if not item.strip():
                raise refused(f"{flag} {value!r}: an item is empty")
            yield item


def role_items(
    values: Sequence[str],
    flag: str,
    refused: type[SpecError],
    *,
    allow_duplicates: bool = False,
) -> list[tuple[str, str]]:
    """Every item of every occurrence of a flag that gives roles, with its role.

    `-a` and `-e` each give a role what it runs or where it works, as
    `<role>=<what it is given>`: the role is what comes before the first `=`, spaces aside,
    where no `[` comes before that `=` -- one after a `[` is what is given's own, as
    cursor-agent's `g[context=1m]` -- and is given once across every occurrence of the flag
    unless `allow_duplicates` is true.
    Only that much is read here, which needs nothing of the machine; what each role is given,
    and an item that gives no role, are its reader's to read.

    Args:
      values: What each occurrence of the flag was given.
      flag: The flag, as a refusal names it.
      refused: What an empty item, or a role given twice, is refused as.
      allow_duplicates: Whether the same role may appear more than once.

    Returns:
      Each item's role, "" for one that gives none, and the item, in the order they were
      written.

    Raises:
      SpecError: `refused`, for an empty item and for a role given twice when
        `allow_duplicates` is false.
    """
    read: list[tuple[str, str]] = []
    roles: set[str] = set()
    for item in flag_items(values, flag, refused):
        written, given, _ = item.partition("=")
        role = written.strip() if given and "[" not in written else ""
        if not allow_duplicates and role in roles:
            raise refused(f"{flag}: the role {role!r} is given twice")
        if role:
            roles.add(role)
        read.append((role, item))
    return read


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
