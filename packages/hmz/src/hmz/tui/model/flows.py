"""What a flow declares, as a client reads it off the daemon's answer to `flows.get`.

A client never loads a flow: the daemon does, and answers what it declares -- its agent and
environment roles, its params as a JSON schema, whether an epic of it can be picked up, and
what the workspace last ran it with. Read back here into records a client holds, and its
params schema back into a model a form can be filled in and checked against, so that what a
sheet takes is what the flow's own model would.
"""

from __future__ import annotations

import contextlib
import datetime
import functools
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast, get_args, get_origin

import pydantic

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = ["AgentRole", "Declaration", "EnvRole", "params_model"]


@dataclass(frozen=True)
class AgentRole:
    """One agent a flow asks for, as the daemon says it.

    Attributes:
      name: The role.
      required: Whether it must be filled.
      auto: Whether it fills itself -- whoever is at the prompt, an `Outworlder` -- and so is
        given no agent.
      harness: The only harness that may fill it, "" for any.
      clis: The CLIs installed on the daemon's machine that could fill it, in the order
        offered.
      multiple: Whether the role accepts a sequence of agents (`list[Agent]`,
        `tuple[Agent, ...]`, `Sequence[Agent]`).
    """

    name: str
    required: bool = True
    auto: bool = False
    harness: str = ""
    clis: tuple[str, ...] = ()
    multiple: bool = False


@dataclass(frozen=True)
class EnvRole:
    """One environment a flow asks for, as the daemon says it.

    Attributes:
      name: The role.
      required: Whether it must be filled.
      auto: Whether it fills itself: the workspace the epic runs in, a `LocalEnv`.
      cpu: The fewest CPUs its machine may have; 0 for no requirement.
      memory: The least memory, in bytes; 0 for none.
      gpu: The fewest GPUs; 0 for none.
      gpu_memory: The least memory of each GPU, in bytes; 0 for none.
      capabilities: The environment mixins it asks for, by class name, sorted.
      image: What a container for it is started from; "" for the provider's.
      driver: The only driver that may fill it, "" for any.
      pool: Whether it is a pool, whose environments the flow acquires as it goes.
    """

    name: str
    required: bool = True
    auto: bool = False
    cpu: int = 0
    memory: int = 0
    gpu: int = 0
    image: str = ""
    driver: str = ""
    pool: bool = False
    gpu_memory: int = 0
    capabilities: tuple[str, ...] = ()


@dataclass(frozen=True)
class Declaration:
    """What a flow declares, and what a workspace last ran it with: `flows.get`'s answer.

    Attributes:
      name: The flow, as it is offered.
      ref: Its canonical ref.
      description: What it says of itself, "" for nothing.
      resumable: Whether an epic of it can be picked up where it left off.
      resumes: Whether an epic of it in the workspace is there to be picked up now.
      agents: Every agent role, in the order the flow declares them, those that fill
        themselves among them.
      envs: Every environment role and then every pool, likewise.
      params: Its params, as a JSON schema.
      remembered: What the workspace last set it up with: `agents`, `envs`, `params`,
        `budget`, `profile_flow`, `profile_environment` and `backup`.
      entries: Every entry of its package's hmz.toml: key, name and description.
      fetched: What it was fetched as, one record a repository, as `Fetched` of the daemon's
        protocol has it; none for a flow named by a path, or read without `load`.
      unknown: Whether what it declares is told only once an epic of it has started.
      loaded: Whether its code was read: whether agents, envs and params were answered.
    """

    name: str
    ref: str = ""
    description: str = ""
    resumable: bool = False
    resumes: bool = False
    agents: tuple[AgentRole, ...] = ()
    envs: tuple[EnvRole, ...] = ()
    params: Mapping[str, Any] | None = None
    remembered: Mapping[str, Any] | None = None
    entries: tuple[tuple[str, str, str], ...] = ()
    fetched: tuple[Mapping[str, Any], ...] = ()
    unknown: bool = False
    loaded: bool = True

    @classmethod
    def read(cls, said: Mapping[str, Any]) -> Declaration:
        """A declaration, out of the daemon's answer.

        Args:
          said: What `flows.get` answered.

        Returns:
          It, a field the answer left out at its default.
        """
        agents = cast("list[dict[str, Any]]", said.get("agents") or [])
        envs = cast("list[dict[str, Any]]", said.get("envs") or [])
        return cls(
            name=str(said.get("name") or ""),
            ref=str(said.get("ref") or ""),
            description=str(said.get("description") or ""),
            resumable=bool(said.get("resumable")),
            resumes=bool(said.get("resumes")),
            agents=tuple(
                AgentRole(
                    str(one.get("name") or ""),
                    bool(one.get("required", True)),
                    bool(one.get("auto")),
                    str(one.get("harness") or ""),
                    tuple(str(cli) for cli in one.get("clis") or ()),
                    bool(one.get("multiple", False)),
                )
                for one in agents
            ),
            envs=tuple(
                EnvRole(
                    str(one.get("name") or ""),
                    bool(one.get("required", True)),
                    bool(one.get("auto")),
                    int(one.get("cpu") or 0),
                    int(one.get("memory") or 0),
                    int(one.get("gpu") or 0),
                    str(one.get("image") or ""),
                    str(one.get("driver") or ""),
                    bool(one.get("pool")),
                    int(one.get("gpu_memory") or 0),
                    tuple(str(each) for each in one.get("capabilities") or ()),
                )
                for one in envs
            ),
            params=dict(cast("dict[str, Any]", said.get("params") or {})),
            remembered=dict(cast("dict[str, Any]", said.get("remembered") or {})),
            entries=tuple(
                (
                    str(one.get("key") or ""),
                    str(one.get("name") or ""),
                    str(one.get("description") or ""),
                )
                for one in cast("list[dict[str, Any]]", said.get("entries") or [])
            ),
            fetched=tuple(
                dict(one)
                for one in cast("list[dict[str, Any]]", said.get("fetched") or [])
            ),
            unknown=said.get("unknown") is True,
            loaded=said.get("agents") is not None,
        )


#: What a field's schema says of the field itself rather than of its values: kept where the
#: model would have kept it, and never mistaken for a word the flow added.
_SAID = frozenset({"title", "description", "default", "examples", "deprecated"})

#: The words of JSON Schema a model is read from; anything else beside them is something the
#: flow wrote of its own (`json_schema_extra`), such as the section a setting is under.
_SCHEMA = frozenset(
    {
        "$ref",
        "$defs",
        "type",
        "enum",
        "const",
        "anyOf",
        "oneOf",
        "allOf",
        "items",
        "prefixItems",
        "properties",
        "required",
        "additionalProperties",
        "format",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "pattern",
        "minItems",
        "maxItems",
        "uniqueItems",
        "readOnly",
        "writeOnly",
        "discriminator",
    }
)

#: Each JSON Schema bound on a value, and the `Field` argument it is.
_BOUNDS = {
    "minimum": "ge",
    "maximum": "le",
    "exclusiveMinimum": "gt",
    "exclusiveMaximum": "lt",
    "multipleOf": "multiple_of",
    "minLength": "min_length",
    "maxLength": "max_length",
    "minItems": "min_length",
    "maxItems": "max_length",
    "pattern": "pattern",
}

#: What a string of each format is read as, as pydantic writes each.
_FORMATS: dict[str, Any] = {
    "duration": datetime.timedelta,
    "date-time": datetime.datetime,
    "date": datetime.date,
    "time": datetime.time,
    "path": Path,
}

#: What each JSON type is read as.
_TYPES: dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "null": type(None),
}


def params_model(schema: Mapping[str, Any]) -> type[pydantic.BaseModel]:
    """The model a flow's params schema describes, for a form to be filled in and checked.

    Every field as the flow declared it: its type, read back from the schema as the annotation
    pydantic wrote it from -- a choice of a few as a `Literal`, a switch as a `bool`, a number
    or a word with its bounds, a list, a mapping, a model inside the model -- its default, its
    title only where the flow gave one, its description, and whatever the flow wrote beside it
    (`section`), in the order the flow declares them. What the schema cannot say -- a check
    the flow's model makes of several fields at once -- the daemon says when it is run.

    Args:
      schema: The schema, as `flows.get` answers `params`.

    Returns:
      The model: one with no fields for a flow that takes none. The same model for the same
      schema however often it is asked, so that what was set up through it is still one of
      it once the flow is asked about again.
    """
    # Not sorted: the order of the fields is the order the flow declares them in.
    return _modelled(json.dumps(schema))


@functools.lru_cache(maxsize=64)
def _modelled(written: str) -> type[pydantic.BaseModel]:
    """The model one schema describes, the schema as JSON text so that it can be kept."""
    schema = cast("dict[str, Any]", json.loads(written))
    defs = cast("dict[str, Any]", schema.get("$defs") or {})
    return _model(schema, defs, {})


def _model(
    schema: Mapping[str, Any], defs: Mapping[str, Any], made: dict[str, Any]
) -> type[pydantic.BaseModel]:
    """The model one object schema describes, its fields in the order written."""
    required = set(cast("list[str]", schema.get("required") or []))
    fields: dict[str, Any] = {}
    for name, field in cast("dict[str, Any]", schema.get("properties") or {}).items():
        kind = _kind(field, defs, made)
        fields[name] = (
            kind,
            _field(kind, cast("dict[str, Any]", field), required=name in required),
        )
    extra = schema.get("additionalProperties")
    config = pydantic.ConfigDict(
        extra="forbid" if extra is False else "ignore",
        title=schema.get("title"),
    )
    return pydantic.create_model(
        str(schema.get("title") or "Params"),
        __config__=config,
        __doc__=schema.get("description"),
        **fields,
    )


def _field(kind: Any, schema: Mapping[str, Any], *, required: bool) -> Any:
    """What a field is besides its type: its default, title, description and the flow's own.

    The default is read back through the field's type, as the flow's model holds it rather
    than as JSON writes it -- a duration, not `PT1H` -- and kept as written where it does not
    read, which is a default the flow's own model never checked either.
    """
    own = {
        key: value
        for key, value in schema.items()
        if key not in _SCHEMA and key not in _SAID
    }
    title = cast("str | None", schema.get("title"))
    description = cast("str | None", schema.get("description"))
    extra = own or None
    if required:
        return pydantic.Field(
            ..., title=title, description=description, json_schema_extra=extra
        )
    if "default" not in schema:
        # Made by a factory, which a schema does not write: made empty, as the factory of a
        # list or a mapping makes one, or of a model, as its own defaults make it.
        return pydantic.Field(
            default_factory=_factory(kind),
            title=title,
            description=description,
            json_schema_extra=extra,
        )
    default = schema["default"]
    if default is not None:
        with contextlib.suppress(pydantic.ValidationError):
            default = pydantic.TypeAdapter(kind).validate_python(default)
    return pydantic.Field(
        default, title=title, description=description, json_schema_extra=extra
    )


def _factory(kind: Any) -> Callable[[], Any]:
    """What makes the default a schema left out: an empty one of its kind, else nothing."""
    bare = get_args(kind)[0] if get_origin(kind) is Annotated else kind
    made = get_origin(bare) or bare
    if made in (list, set, dict, tuple):
        return made
    if isinstance(made, type) and issubclass(made, pydantic.BaseModel):

        def fresh() -> Any:
            try:
                return made()
            except pydantic.ValidationError:
                return None

        return fresh
    return lambda: None


def _kind(
    schema: Mapping[str, Any], defs: Mapping[str, Any], made: dict[str, Any]
) -> Any:
    """The annotation one schema was written from, its bounds on it."""
    return _bounded(_bare(schema, defs, made), schema)


def _bare(
    schema: Mapping[str, Any], defs: Mapping[str, Any], made: dict[str, Any]
) -> Any:
    """The annotation one schema was written from, without its bounds."""
    if "$ref" in schema:
        name = str(schema["$ref"]).rpartition("/")[2]
        if name not in made:
            target = cast("dict[str, Any]", defs.get(name) or {})
            made[name] = Any  # a model that names itself is read as anything below it
            made[name] = _kind(target, defs, made)
        return made[name]
    if "const" in schema:
        return Literal[schema["const"]]
    if "enum" in schema:
        return Literal[tuple(cast("list[Any]", schema["enum"]))]
    for either in ("anyOf", "oneOf"):
        if either in schema:
            return _union(
                [_kind(one, defs, made) for one in cast("list[Any]", schema[either])]
            )
    if "allOf" in schema:
        parts = cast("list[Any]", schema["allOf"])
        return _kind(parts[0], defs, made) if len(parts) == 1 else Any
    kind = schema.get("type")
    if isinstance(kind, list):
        return _union(
            [
                _bare({**schema, "type": one}, defs, made)
                for one in cast("list[str]", kind)
            ]
        )
    if kind == "string":
        return _FORMATS.get(str(schema.get("format") or ""), str)
    if kind == "array":
        if "prefixItems" in schema:
            return tuple[  # type: ignore[misc]
                tuple(
                    _kind(one, defs, made)
                    for one in cast("list[Any]", schema["prefixItems"])
                )
            ]
        items = cast("dict[str, Any]", schema.get("items") or {})
        item = _kind(items, defs, made)
        return set[item] if schema.get("uniqueItems") else list[item]
    if kind == "object":
        if "properties" in schema:
            return _model(schema, defs, made)
        values = schema.get("additionalProperties")
        value = (
            _kind(cast("dict[str, Any]", values), defs, made)
            if isinstance(values, dict)
            else Any
        )
        return dict[str, value]
    if isinstance(kind, str) and kind in _TYPES:
        return _TYPES[kind]
    return Any


def _union(kinds: list[Any]) -> Any:
    """Any one of several annotations, as `X | Y` is."""

    def either(one: Any, other: Any) -> Any:
        return one | other

    return functools.reduce(either, kinds) if kinds else Any


def _bounded(kind: Any, schema: Mapping[str, Any]) -> Any:
    """An annotation with the bounds its schema puts on a value, where it puts any."""
    bounds = {_BOUNDS[key]: value for key, value in schema.items() if key in _BOUNDS}
    return Annotated[kind, pydantic.Field(**bounds)] if bounds else kind
