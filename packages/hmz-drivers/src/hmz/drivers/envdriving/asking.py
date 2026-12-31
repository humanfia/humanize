"""The parameters of each method of an env driver, read as strictly as the contract states them."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from hmz.drivers._internal.wire import INVALID_PARAMS, Fault
from hmz.envdrivers import OpenRequest, Sandbox

__all__ = [
    "Addressing",
    "Closing",
    "Configured",
    "Discovering",
    "Nothing",
    "Opening",
    "Params",
    "read",
]


def _whole(value: object) -> object:
    """A number written with a point and nothing behind it, which JSON Schema calls an integer."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


type _Amount = Annotated[int, BeforeValidator(_whole), Field(ge=0)]


class Params(BaseModel):
    """What every method's parameters are: those its contract names, of the types it states."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Nothing(Params):
    """No parameters."""


class Configured(Params):
    """A machine's settings, which the driver's own `Config` reads."""

    config: dict[str, Any]

    @field_validator("config")
    @classmethod
    def _config(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value.get("name"), str):
            raise ValueError("a config has a name, which is a string")  # noqa: TRY004
        return value


class _Given(Params):
    cpu_count: _Amount = 0
    memory: _Amount = 0
    gpu_count: _Amount = 0
    gpu_memory: _Amount = 0


class _Request(_Given):
    name: Annotated[str, Field(min_length=1)]
    machine: str = ""
    runtime: str = ""
    role: str
    workdir: str
    image: str = ""
    needs: list[Literal["ptrace"]] = Field(default_factory=list[Literal["ptrace"]])
    labels: dict[str, str] = Field(default_factory=dict[str, str])

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if not self.model_fields_set & {"machine", "runtime"}:
            raise ValueError("a request has a machine")
        if len(set(self.needs)) != len(self.needs):
            raise ValueError("each of needs is said once")
        return self


class Opening(Configured):
    """What `env.open` takes."""

    request: _Request

    def asks(self) -> OpenRequest:
        """The request, as a driver is handed it."""
        said = self.request.model_dump()
        legacy = said.pop("runtime")
        if "machine" not in self.request.model_fields_set:
            said["machine"] = legacy
        return OpenRequest.model_validate(said)


class _Box(Params):
    handle: str
    target: str
    workdir: str
    resources: _Given = _Given()
    managed: bool = True
    mirrored: bool = False
    path: list[Annotated[str, Field(pattern='^(~|(/|~/)[^:\\n\\r\\x00"]*)$')]] = Field(
        default_factory=list[str]
    )


class Closing(Params):
    """What `env.close` takes."""

    sandbox: _Box

    def box(self) -> Sandbox:
        """The sandbox, as `env.open` answered it."""
        return Sandbox.model_validate(self.sandbox.model_dump(exclude_unset=True))


class Discovering(Params):
    """What `env.discover` takes."""

    source: str = ""


class Addressing(Params):
    """What `env.address` takes."""

    address: Annotated[str, Field(min_length=1)]


def read[P: Params](as_: type[P], params: dict[str, Any]) -> P:
    """Parameters, as the method takes them.

    Raises:
      Fault: They are not what it takes. What was sent is not repeated: it may be a secret.
    """
    try:
        return as_.model_validate(params)
    except ValidationError as why:
        wrong = "; ".join(
            f"{'.'.join(str(at) for at in one['loc']) or 'params'}: {one['msg']}"
            for one in why.errors(include_url=False, include_input=False)
        )
        raise Fault(INVALID_PARAMS, "InvalidParams", wrong) from None
