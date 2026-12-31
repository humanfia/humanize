"""How a permission becomes the fence an agent's processes are held to.

Each of its rules -- its preset's, then its own -- is handed to coganchor's
:class:`~hmz.coganchor.fence.Fence` as it is said, and the last that matches a path decides it.
Where the network is cut, the hosts of the CLI's model and sign-in are still let through, as the
account the session runs as names them.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from .faults import invalid
from .params import Permission, Rule

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.fence import Fence
    from hmz.coganchor.profile import Profile

__all__ = ["NARROWEST", "confined", "fenced", "permitted", "rules", "unconfined"]

#: The permission no other is narrower than: nothing reached beyond what every program needs,
#: and the network cut. A driver of Humanize's own, which holds a fence in full or not at all
#: short of what it carves out, holds this one where it holds any narrowing of a grant.
#: Made without reading it, which would build what reads one in every process.
NARROWEST: Final = Permission.model_construct(
    preset="read-only",
    network=False,
    granular=[Rule.model_construct(path="/", access="none")],
)

#: The rules that each preset stands for, said ahead of a permission's own.
_EXPANSIONS: Final[Mapping[str, tuple[tuple[str, str], ...]]] = MappingProxyType(
    {
        "read-only": (("/", "read"),),
        "workspace-write": (("/", "read"), (".", "write")),
        "danger-full-access": (("/", "write"),),
    }
)

#: What a rule's path may not hold: a glob would name paths a rule cannot be held to one by
#: one, and a NUL no path at all.
_UNSAID: Final = frozenset("*?[\0")


def permitted(said: Permission) -> Permission:
    """A permission as a flow says one, the paths of its rules tidied.

    Raises:
      Fault: InvalidParams, for a rule of a path no fence could be drawn by.
    """
    try:
        rules = [
            one.model_copy(update={"path": _tidied(one.path)}) for one in said.granular
        ]
    except ValueError as why:
        raise invalid(f"permission: {why}") from why
    return said.model_copy(update={"granular": rules})


def _tidied(path: str) -> str:
    """A rule's path: its anchor, then its components, none empty and none `.`.

    Raises:
      ValueError: If it is not anchored at `/`, `~` or `.`, climbs out with `..`, or holds a
        glob or a NUL.
    """
    head, _, rest = path.partition("/")
    parts = [part for part in rest.split("/") if part not in ("", ".")]
    if (
        not path
        or head not in ("", "~", ".")
        or ".." in parts
        or not _UNSAID.isdisjoint(path)
    ):
        raise ValueError(
            "a rule's path is /..., ~, ~/..., . or ./..., with no '..' and no glob; "
            f"not {path!r}"
        )
    return "/" + "/".join(parts) if not head else "/".join((head, *parts))


def fenced(
    permission: Permission,
    *,
    workdir: str,
    home: str,
    profile: Profile | None,
    environ: Mapping[str, str],
) -> Fence:
    """The fence a session's agent is held to.

    Args:
      permission: What the session may touch.
      workdir: The directory it works in, on this machine.
      home: The home of the user its CLI runs as.
      profile: What is known of the CLI, or None, which lets it reach no host at all while the
        network is cut.
      environ: The environment its turns run under, the account's included.

    Raises:
      ValueError: If it cannot be drawn.
    """
    from hmz.coganchor import backends
    from hmz.coganchor.fence import Fence

    return Fence.of(
        rules=rules(permission),
        online=permission.network,
        workdir=workdir,
        home=home,
        hosts=backends.reachable(profile, environ) if profile is not None else (),
    )


def confined(permission: Permission, *, home: str) -> bool:
    """Whether every fence a permission comes to holds something, drawn anywhere but at `/`."""
    from hmz.coganchor import fence

    return fence.confined(rules(permission), online=permission.network, home=home)


def unconfined(permission: Permission, *, home: str) -> bool:
    """Whether every fence a permission comes to holds nothing, wherever it is drawn."""
    from hmz.coganchor import fence

    return fence.unconfined(rules(permission), online=permission.network, home=home)


def rules(permission: Permission) -> list[tuple[str, str]]:
    """Every rule of a permission, in order: the last that matches a path decides it."""
    own = ((rule.path, rule.access) for rule in permission.granular)
    return [*_EXPANSIONS[permission.preset], *own]
