"""What a driver process is told first: who owns it, and which package it serves."""

from __future__ import annotations

from pathlib import Path  # noqa: TC003 -- read by pydantic
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

__all__ = ["Hello", "Owner", "Plugin"]


class _Said(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Owner(_Said):
    """The process that started this one. Its death makes what it left behind sweepable."""

    pid: Annotated[int, Field(ge=1, strict=True)]
    started: AwareDatetime
    #: The run it holds, where it holds one.
    run: str = ""


class Plugin(_Said):
    """The package served."""

    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$")]
    root: Path
    format: Literal["0", "1"]
    #: `<module>:<attr>`, as the manifest of a format 0 package says it.
    object: str | None = None

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if not self.root.is_absolute():
            raise ValueError("root is not absolute")
        if self.format == "0" and self.object is None:
            raise ValueError("a format 0 package has an object")
        return self


class Hello(_Said):
    """The parameters of `driver.hello`."""

    protocol: Literal["1"]
    owner: Owner
    plugin: Plugin
