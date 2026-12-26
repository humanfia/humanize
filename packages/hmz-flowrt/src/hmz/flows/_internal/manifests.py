"""The `hmz.toml` of a flow, as far as importing its entry points needs it."""

from __future__ import annotations

import keyword
import re
import tomllib
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationError,
    field_validator,
    model_validator,
)

from hmz.flows.errors import FlowDefinitionError

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["FILE", "NAME", "OWN", "Entry", "Manifest", "loads", "read"]

#: The file whose being there makes a directory a flow.
FILE = "hmz.toml"
#: What a flow or an entry may be called: nothing a ref spells anything else with.
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")
#: The module of an entry that is the flow's own `__init__.py`.
OWN = "__init__"

_ID = re.compile("[a-z][a-z0-9_-]*")


def _identifier(said: str) -> bool:
    return said.isidentifier() and not keyword.iskeyword(said)


class Entry(BaseModel):
    """One entry point of a flow, as `[entries.<key>]` declares it.

    Attributes:
      function: `<module>:<attr>`: the module a dotted path from the flow's root, `__init__`
        for its own `__init__.py`, and the attribute a function decorated with `@flow`. None
        for an entry only the flow's own command knows how to run.
      name: What it is shown as, over the name `@flow` gives it; "" for that one.
      description: One line about it, over the one `@flow` gives it; "" for that one.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    function: str | None = None
    name: str = ""
    description: str = ""

    @field_validator("function")
    @classmethod
    def _function(cls, value: str | None) -> str | None:
        if value is None:
            return None
        module, colon, attr = value.strip().partition(":")
        if not colon or not all(_identifier(one) for one in [*module.split("."), attr]):
            raise ValueError(f"{value!r} is not <module>:<function>, as loop:ralph is")
        return f"{module}:{attr}"

    @property
    def module(self) -> str:
        """The module its function is in."""
        return (self.function or OWN).partition(":")[0]

    @property
    def attr(self) -> str:
        """What its function is called there, or "" for an entry without one."""
        return (self.function or "").partition(":")[2]


class Manifest(BaseModel):
    """A flow, as its `hmz.toml` declares it.

    Attributes:
      format: The format it is written in.
      id: What the flow is called by.
      name: What it is shown as; "" where one of format 1 does not say.
      description: One line about it.
      entries: Its entry points by key, the `<key>` of `<id>:<key>`: at least one, save in
        format 1.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    format: Literal["0", "1"]
    id: str
    name: str = ""
    description: str = ""
    entries: dict[str, Entry] = {}

    @model_validator(mode="before")
    @classmethod
    def _format(cls, value: Any) -> Any:
        held = cast("dict[str, object]", value).get("format")
        if held is not None and not isinstance(held, str):
            raise ValueError(
                f'format is the string "1" -- format = "1" -- not {held!r}'
            )
        return value

    @field_validator("id")
    @classmethod
    def _named(cls, value: str) -> str:
        if not _ID.fullmatch(value):
            raise ValueError(f"{value!r} is not a flow id: {_ID.pattern}")
        return value

    @field_validator("entries")
    @classmethod
    def _entries(cls, value: dict[str, Entry]) -> dict[str, Entry]:
        for key in value:
            if not NAME.match(key):
                raise ValueError(
                    f"{key!r} is not an entry key: [A-Za-z0-9_][A-Za-z0-9_.-]*"
                )
        return value

    @model_validator(mode="after")
    def _functions(self) -> Manifest:
        if self.format == "0":
            if "name" not in self.model_fields_set:
                raise ValueError("name: Field required")
            if not self.entries:
                raise ValueError(
                    "entries: a flow declares at least one entry point, as [entries.main]"
                )
            for key, entry in self.entries.items():
                if entry.function is None:
                    raise ValueError(f"entries.{key}.function: Field required")
        return self


def read(root: Path) -> Manifest:
    """The manifest of a flow's directory.

    Raises:
      FlowDefinitionError: It has none, or one that describes no flow.
    """
    held = root / FILE
    try:
        text = held.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FlowDefinitionError(f"{root} has no {FILE}") from None
    except UnicodeDecodeError:
        raise FlowDefinitionError(f"{held} is not UTF-8") from None
    except OSError as why:
        raise FlowDefinitionError(
            f"{held} could not be read: {why.strerror or why}"
        ) from None
    return loads(text, root)


def loads(text: str, root: Path) -> Manifest:
    """The manifest a text is, of the flow at `root`.

    Raises:
      FlowDefinitionError: It describes no flow.
    """
    held = root / FILE
    try:
        said = tomllib.loads(text)
    except tomllib.TOMLDecodeError as why:
        raise FlowDefinitionError(f"{held} is not TOML: {why}") from None
    kind = said.get("type")
    if kind != "flow":
        raise FlowDefinitionError(f"{root}: its {FILE} is a {kind}, not a flow")
    try:
        return Manifest.model_validate(said)
    except ValidationError as why:
        raise FlowDefinitionError(f"{held} (flow): {_errors(why)}") from None


def _errors(why: ValidationError) -> str:
    """Pydantic's errors, each where it is and what is wrong, in one line."""
    said: list[str] = []
    for one in why.errors(include_url=False):
        where = ".".join(str(part) for part in one["loc"])
        message = one["msg"].removeprefix("Value error, ")
        said.append(f"{where}: {message}" if where else message)
    return "; ".join(said)
