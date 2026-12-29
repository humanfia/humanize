"""What a driver process is told first: who owns it, and which package it serves."""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from .checked import Checked

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["Hello", "Owner", "Plugin"]

_ID = re.compile("[a-z][a-z0-9-]*")

#: A time with an offset, as RFC 3339 writes one.
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", re.ASCII)


@dataclass(frozen=True, slots=True)
class Owner:
    """The process that started this one. Its death makes what it left behind sweepable."""

    pid: int
    #: When it did so itself, as its host record says it.
    started: str
    #: The run it holds, where it holds one.
    run: str = ""


@dataclass(frozen=True, slots=True)
class Plugin:
    """The package served."""

    id: str
    root: Path
    format: Literal["0", "1"]
    #: `<module>:<attr>`, as the manifest of a format 0 package says it.
    object: str | None = None


@dataclass(frozen=True, slots=True)
class Hello:
    """The parameters of `driver.hello`."""

    protocol: Literal["1"]
    owner: Owner
    plugin: Plugin

    @classmethod
    def read(cls, params: Mapping[str, Any]) -> Self:
        """What the parameters of the call say.

        Raises:
          ValueError: That they are not as the document states, and all that is wrong.
        """
        said = Checked(params)
        said.needs("protocol")
        hello = cls(
            said.one_of("protocol", ("1",), "1"),
            said.table("owner", _owner, "Owner"),
            said.table("plugin", _plugin, "Plugin"),
        )
        said.no_other("protocol", "owner", "plugin")
        if said.wrong:
            raise ValueError("; ".join(said.wrong))
        return hello


def _owner(said: Checked) -> Owner:
    owner = Owner(
        said.count("pid", 1, least=1) if said.needs("pid") else 1,
        said.required("started", _time),
        said.text("run"),
    )
    said.no_other("pid", "started", "run")
    return owner


def _time(value: str) -> str:
    if not _TIME.fullmatch(value):
        raise ValueError(f"{value!r} is not a time with an offset, of RFC 3339")
    datetime.datetime.fromisoformat(value)
    return value


def _plugin(said: Checked) -> Plugin:
    before = len(said.wrong)
    said.needs("format")
    plugin = Plugin(
        said.required("id", _id),
        Path(said.required("root", _absolute)),
        said.one_of("format", ("0", "1"), "0"),
        said.maybe("object"),
    )
    said.no_other("id", "root", "format", "object")
    if len(said.wrong) == before and plugin.format == "0" and plugin.object is None:
        said.refuses("a format 0 package has an object")
    return plugin


def _id(value: str) -> str:
    if not _ID.fullmatch(value):
        raise ValueError(f"{value!r} is not a driver id: {_ID.pattern}")
    return value


def _absolute(value: str) -> str:
    if not Path(value).is_absolute():
        raise ValueError("root is not absolute")
    return value
