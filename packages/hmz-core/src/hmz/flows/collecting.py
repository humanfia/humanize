"""What the three collections a flow declares its roles in share: a mapping read by attribute.

A collection is subclassed to declare roles, one annotation apiece, and an instance holds what
fills each: read as an attribute, typed as the role was (`envs.repo` is a `Repo`), or by key, as
flows written before collections had attributes read them (`envs["repo"]`). It is read-only.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, ClassVar

__all__ = ["RoleCollection"]


class RoleCollection[T](Mapping[str, T]):
    """Roles by name, each an attribute and a key.

    Constructed from what fills each role, by keyword or as a mapping::

        Envs(repo=env)
        Envs({"repo": env})

    A role left out reads as its class default where it declares one -- `None` for a role
    annotated `X | None = None`, or an empty sequence for a sequence role with default
    `()` -- and is not a key.
    """

    #: The names a role may not have, as they are the mapping's own.
    RESERVED: ClassVar[frozenset[str]] = frozenset(("get", "items", "keys", "values"))

    _roles: dict[str, T]

    def __init__(self, roles: Mapping[str, T] | None = None, /, **named: T) -> None:
        held = {**(roles or {}), **named}
        object.__setattr__(self, "_roles", held)
        for name, one in held.items():
            # The instance's own, so that it reads before a class default of the same name.
            object.__setattr__(self, name, one)

    def __getitem__(self, key: str) -> Any:
        # By key, a role is whatever a flow says it is, as it was when collections were
        # TypedDicts typed per key; read by attribute, it is typed as its role.
        return self._roles[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._roles)

    def __len__(self) -> int:
        return len(self._roles)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"{type(self).__name__} is read-only")

    def __delattr__(self, name: str) -> None:
        raise AttributeError(f"{type(self).__name__} is read-only")

    def __repr__(self) -> str:
        return f"{type(self).__name__}({dict(self)!r})"
