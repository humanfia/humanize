"""The roles a collection declares, read off its annotations."""

from __future__ import annotations

import collections.abc
import inspect
import sys
import types
import typing
from typing import TYPE_CHECKING, Any, ForwardRef, cast

import typing_extensions

from hmz.flows import collecting
from hmz.flows.agents import Agent, AgentCollection, Outworlder
from hmz.flows.envs import EnvCollection, EnvPool, EnvPoolCollection
from hmz.flows.errors import FlowDefinitionError

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["is_sequence", "keys_of", "one_of_many"]

#: The qualifiers a TypedDict key's annotation may be wrapped in, from either module.
_NOT_REQUIRED = {typing.NotRequired, typing_extensions.NotRequired}

_REQUIRED = {typing.Required, typing_extensions.Required}

_READ_ONLY = {typing_extensions.ReadOnly}

_ANNOTATED = {typing.Annotated, typing_extensions.Annotated}

#: Sequence origins allowed on an `AgentCollection` role annotation.
_SEQUENCE_ORIGINS: tuple[Any, ...] = (list, tuple, collections.abc.Sequence)

#: Number of type arguments in a variable-length tuple annotation (`tuple[T, ...]`).
_VARIADIC_TUPLE_ARGS = 2

#: Sentinel for an attribute with no class default on a collection.
_NO_DEFAULT: Any = object()

#: The collections the flow API declares, whose own annotations are no roles.
_OWN_COLLECTIONS = frozenset((AgentCollection, EnvCollection, EnvPoolCollection))


def is_sequence(said: object) -> bool:
    """Whether `said` is a sequence type or alias (`list[...]`, `tuple[...]`, `Sequence[...]`)."""
    origin = typing.get_origin(said)
    return said in _SEQUENCE_ORIGINS or origin in _SEQUENCE_ORIGINS


def one_of_many(
    declared: Any, where: str
) -> tuple[type, type[list[Any] | tuple[Any, ...]] | None]:
    """Unwraps `list[X]`, `tuple[X, ...]`, or `Sequence[X]` for an agent role.

    Returns:
      `(element_type, container)` where `container` is `list`, `tuple`, or `None` for a
      scalar role.

    Raises:
      FlowDefinitionError: For a bare sequence type, a fixed-length or heterogeneous tuple,
        a non-Agent element type, or a sequence of `Outworlder`.
    """
    origin = typing.get_origin(declared)
    if declared in _SEQUENCE_ORIGINS or (
        origin in _SEQUENCE_ORIGINS and not typing.get_args(declared)
    ):
        raise FlowDefinitionError(
            f"{where}: {declared!r} must be parameterized with an Agent type, "
            "such as list[Agent] or tuple[Agent, ...]"
        )
    if origin not in _SEQUENCE_ORIGINS:
        if not isinstance(declared, type):
            raise FlowDefinitionError(
                f"{where}: {declared!r} is not a class; a role is typed as one agent "
                "or sequence of agents"
            )
        return declared, None
    args = typing.get_args(declared)
    if origin is tuple:
        if len(args) != _VARIADIC_TUPLE_ARGS or args[1] is not Ellipsis:
            raise FlowDefinitionError(
                f"{where}: {declared!r} is not a homogeneous variable-length tuple; "
                "use tuple[Agent, ...] or list[Agent]"
            )
        item = args[0]
        container: type[list[Any] | tuple[Any, ...]] = tuple
    else:
        if len(args) != 1:
            raise FlowDefinitionError(
                f"{where}: {declared!r} must be parameterized with one Agent type"
            )
        item = args[0]
        container = list if origin is list else tuple
    while typing.get_origin(item) in _ANNOTATED:
        item = item.__origin__
    if not isinstance(item, type) or Agent not in item.__mro__:
        raise FlowDefinitionError(f"{where}: {item!r} is not an Agent")
    if Outworlder in item.__mro__:
        raise FlowDefinitionError(
            f"{where}: an Outworlder role cannot be a sequence ({declared!r})"
        )
    return item, container


def keys_of(
    collection: type,
    globals_: Mapping[str, Any],
    locals_: Mapping[str, Any],
    *,
    allow_sequence: bool = False,
) -> list[tuple[str, Any, bool]]:
    """Each role of a collection, the type it holds, and whether it is required.

    Read from the annotations of the collection and every collection it derives from, short
    of the flow API's own: a role annotated `NotRequired[X]`, `X | None` with the default
    `None`, or (when `allow_sequence` is true) a sequence role with an empty sequence default
    (`()` or `[]`), is not required. Under `from __future__ import annotations` either is a
    string the class could not look inside, and is only found by resolving it.

    Raises:
      FlowDefinitionError: For a role that is not one class, and one named as what the
        mapping itself reads (`get`, `items`, `keys`, `values`).
    """
    annotations: dict[str, tuple[type, Any]] = {}
    for one in reversed(collection.__mro__):
        if one.__module__ == collecting.__name__ or one in _OWN_COLLECTIONS:
            continue
        if not issubclass(one, collecting.RoleCollection):
            continue
        for name, said in _own_annotations(cast("type", one)).items():
            annotations[name] = (one, said)
    keys: list[tuple[str, Any, bool]] = []
    for name, (owner, said) in annotations.items():
        required = True
        declared: Any = said
        for _ in range(32):
            if isinstance(declared, (str, ForwardRef)):
                declared = _resolved(owner, name, declared, globals_, locals_)
                continue
            origin = typing.get_origin(declared)
            if origin is typing.ClassVar:
                declared = None
                break
            if origin in _NOT_REQUIRED:
                required = False
            elif origin in _REQUIRED:
                required = True
            elif origin in (typing.Union, types.UnionType) and type(None) in (
                args := typing.get_args(declared)
            ):
                rest = [arg for arg in args if arg is not type(None)]
                if len(rest) != 1 or getattr(collection, name, ...) is not None:
                    raise FlowDefinitionError(
                        f"{collection.__qualname__}.{name}: an optional role is one "
                        "type or None, with the default None"
                    )
                required = False
                declared = rest[0]
                continue
            elif origin not in _READ_ONLY and origin not in _ANNOTATED:
                break
            declared = (
                declared.__origin__
                if origin in _ANNOTATED
                else typing.get_args(declared)[0]
            )
        if declared is None:
            continue
        if name in collecting.RoleCollection.RESERVED:
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: a role may not be named {name!r}, "
                "which the collection reads as a mapping"
            )
        if typing.get_origin(declared) is EnvPool:
            # A pool typed as `EnvPool[E]` itself rather than a class deriving from one:
            # what `pool_roles` reads `E` off.
            keys.append((name, declared, required))
            continue
        if allow_sequence and is_sequence(declared):
            default = getattr(collection, name, _NO_DEFAULT)
            if (
                isinstance(default, (list, tuple))
                and len(cast("list[Any] | tuple[Any, ...]", default)) == 0
            ):
                required = False
            keys.append((name, declared, required))
            continue
        if not isinstance(declared, type):
            raise FlowDefinitionError(
                f"{collection.__qualname__}.{name}: {declared!r} is not a class; a role "
                "is typed as one agent or environment type"
            )
        keys.append((name, declared, required))
    return keys


def _own_annotations(cls: type) -> dict[str, Any]:
    """The annotations a class itself declares, a name not yet defined as a forward reference."""
    if sys.version_info >= (3, 14):
        import annotationlib

        return dict(
            annotationlib.get_annotations(cls, format=annotationlib.Format.FORWARDREF)
        )
    return dict(inspect.get_annotations(cls))


def _resolved(
    collection: type,
    name: str,
    said: str | ForwardRef,
    globals_: Mapping[str, Any],
    locals_: Mapping[str, Any],
) -> Any:
    """What one annotation written as a string names.

    In the module the collection's annotation was written in, with the namespace the flow
    was decorated in in front of it -- which is where a collection declared inside a
    function finds the types declared beside it.
    """
    if isinstance(said, ForwardRef):
        text = said.__forward_arg__
        module = said.__forward_module__
    else:
        text, module = said, None
    owner = sys.modules.get(module or collection.__module__)
    namespace = dict(owner.__dict__) if owner is not None else {}
    namespace.update(globals_)
    try:
        return eval(text, namespace, dict(locals_))  # noqa: S307 -- an annotation is code
    except Exception as error:
        raise FlowDefinitionError(
            f"{collection.__qualname__}.{name}: {text!r} cannot be resolved: {error}"
        ) from error
