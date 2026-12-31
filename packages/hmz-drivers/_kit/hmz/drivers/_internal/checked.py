"""What a table holds that somebody else wrote, each member checked and all that is wrong said.

For what every driver process reads before it is asked anything: its hello, and an `hmz.toml`. The
parameters of the calls after those are pydantic's to check, which is a third of what a process
costs that is only asked what its driver is. What is refused is said in pydantic's words, as the
daemon says it of the same file.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

__all__ = ["Checked"]

_REQUIRED = "Field required"
_TEXT = "Input should be a valid string"
_FLAG = "Input should be a valid boolean"
_WHOLE = "Input should be a valid integer"
_LEAST = "Input should be greater than or equal to"


def _as_is[T](said: T) -> T:
    return said


class Checked:
    """A table as it is read. What is wrong is kept rather than raised, and something returned.

    A check a member is passed through raises a :class:`ValueError` saying what is wrong with it,
    or returns what it is read as.

    Attributes:
      wrong: Everything wrong that was found, in it and the tables in it, each after where it is.
    """

    def __init__(
        self,
        said: Mapping[str, Any],
        at: tuple[str, ...] = (),
        wrong: list[str] | None = None,
    ) -> None:
        self._said = said
        self._at = at
        self.wrong: list[str] = [] if wrong is None else wrong

    def refuses(self, why: object, *at: object) -> None:
        """Keeps what is wrong with a member, or with the whole of it where `at` names none."""
        where = ".".join(map(str, (*self._at, *at)))
        self.wrong.append(f"{where}: {why}" if where else str(why))

    def passes[T](self, key: str, said: T, check: Callable[[T], T]) -> T:
        """A member read already, through a check of its own."""
        try:
            return check(said)
        except ValueError as why:
            self.refuses(why, key)
            return said

    def needs(self, key: str) -> bool:
        """Whether a member that has to be there is."""
        if key not in self._said:
            self.refuses(_REQUIRED, key)
        return key in self._said

    def maybe(self, key: str, check: Callable[[str], str] = _as_is) -> str | None:
        """A text, or None where there is none."""
        if key not in self._said:
            return None
        if not isinstance(said := self._said[key], str):
            self.refuses(_TEXT, key)
            return None
        return self.passes(key, said, check)

    def text(self, key: str, default: str = "") -> str:
        """A text that may be left out."""
        return default if (said := self.maybe(key)) is None else said

    def required(self, key: str, check: Callable[[str], str] = _as_is) -> str:
        """A text that has to be there."""
        return (self.maybe(key, check) or "") if self.needs(key) else ""

    def one_of[T: str](self, key: str, words: Sequence[T], default: T) -> T:
        """One word of those there are."""
        if key not in self._said:
            return default
        said = self._said[key]
        if (found := next((one for one in words if one == said), None)) is None:
            self.refuses(_choice(words), key)
            return default
        return found

    def flag(self, key: str, *, default: bool) -> bool:
        said = self._said.get(key, default)
        if isinstance(said, bool):
            return said
        read = isinstance(said, int | float | str)
        self.refuses(f"{_FLAG}, unable to interpret input" if read else _FLAG, key)
        return default

    def count(self, key: str, default: int, *, least: int = 0) -> int:
        """A whole number no less than another."""
        match self._said.get(key, default):
            case bool():
                self.refuses(_WHOLE, key)
            case int() as said:
                if said >= least:
                    return said
                self.refuses(f"{_LEAST} {least}", key)
            case float() as said if said.is_integer():
                if said >= least:
                    return int(said)
                self.refuses(f"{_LEAST} {least}", key)
            case float():
                self.refuses(f"{_WHOLE}, got a number with a fractional part", key)
            case str():
                self.refuses(f"{_WHOLE}, unable to parse string as an integer", key)
            case _:
                self.refuses(_WHOLE, key)
        return default

    def words(
        self,
        key: str,
        default: tuple[str, ...] = (),
        check: Callable[[tuple[str, ...]], tuple[str, ...]] = _as_is,
        *,
        among: Sequence[str] | None = None,
    ) -> tuple[str, ...]:
        """A list of texts, each `among` those there are where that is said."""
        if key not in self._said:
            return default
        if not isinstance(said := self._said[key], list):
            self.refuses("Input should be a valid tuple", key)
            return default
        words: list[str] = []
        for at, one in enumerate(cast("list[object]", said)):
            if among is not None and one not in among:
                self.refuses(_choice(among), key, at)
            elif not isinstance(one, str):
                self.refuses(_TEXT, key, at)
            else:
                words.append(one)
        if len(words) != len(cast("list[object]", said)):
            return default
        return self.passes(key, tuple(words), check)

    def table[T](self, key: str, reads: Callable[[Checked], T], of: str) -> T:
        """A table that has to be there, read by what reads one: `of` is what that makes."""
        if self.needs(key):
            if isinstance(said := self._said[key], dict):
                inner = cast("dict[str, Any]", said)
                return reads(Checked(inner, (*self._at, key), self.wrong))
            self.refuses(f"Input should be a valid dictionary or instance of {of}", key)
        return reads(Checked({}))

    def tables[T](
        self, key: str, reads: Callable[[Checked], T], of: str
    ) -> dict[str, T]:
        """A table of tables that has to be there."""
        if not self.needs(key):
            return {}
        if not isinstance(said := self._said[key], dict):
            self.refuses("Input should be a valid dictionary", key)
            return {}
        held = cast("dict[str, Any]", said)
        inner = Checked(held, (*self._at, key), self.wrong)
        return {one: inner.table(one, reads, of) for one in held}

    def no_other(self, *known: str) -> None:
        """Refuses every member but those there are."""
        for key in self._said:
            if key not in known:
                self.refuses("Extra inputs are not permitted", key)


def _choice(words: Sequence[str]) -> str:
    *most, last = (repr(one) for one in words)
    return f"Input should be {f'{", ".join(most)} or ' if most else ''}{last}"
