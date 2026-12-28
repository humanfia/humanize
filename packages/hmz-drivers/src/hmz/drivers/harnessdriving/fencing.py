"""How a permission becomes the fence an agent's processes are held to.

Each of its rules -- its preset's, then its own -- is handed to coganchor's
:class:`~hmz.coganchor.fence.Fence` as it is said, and the last that matches a path decides it.
Where the network is cut, the hosts of the CLI's model and sign-in are still let through, as the
account the session runs as names them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from hmz.flows import Access, Permission, Rule, deny

from .faults import invalid

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.coganchor.fence import Fence
    from hmz.coganchor.profile import Profile

    from . import params

__all__ = ["NARROWEST", "confined", "fenced", "permitted", "unconfined"]

#: The permission no other is narrower than: nothing reached beyond what every program needs,
#: and the network cut. A driver of Humanize's own, which holds a fence in full or not at all
#: short of what it carves out, holds this one where it holds any narrowing of a grant.
NARROWEST: Final = Permission(preset="read-only", network=False, granular=(deny("/"),))


def permitted(said: params.Permission) -> Permission:
    """A permission as a flow says one.

    Raises:
      Fault: InvalidParams, for a rule of a path no fence could be drawn by.
    """
    try:
        rules = tuple(Rule(one.path, Access(one.access)) for one in said.granular)
        return Permission(preset=said.preset, network=said.network, granular=rules)
    except ValueError as why:
        raise invalid(f"permission: {why}") from why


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
        rules=_rules(permission),
        online=permission.network,
        workdir=workdir,
        home=home,
        hosts=backends.reachable(profile, environ) if profile is not None else (),
    )


def confined(permission: Permission, *, home: str) -> bool:
    """Whether every fence a permission comes to holds something, drawn anywhere but at `/`."""
    from hmz.coganchor import fence

    return fence.confined(_rules(permission), online=permission.network, home=home)


def unconfined(permission: Permission, *, home: str) -> bool:
    """Whether every fence a permission comes to holds nothing, wherever it is drawn."""
    from hmz.coganchor import fence

    return fence.unconfined(_rules(permission), online=permission.network, home=home)


def _rules(permission: Permission) -> list[tuple[str, str]]:
    return [(rule.path, str(rule.access)) for rule in permission.rules]
