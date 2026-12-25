"""Which notices there are, and which of them a person wants told.

An epic ending, a question for a person, a chat's turn done: the daemon works each out of how
the runs stand and tells every client of every one, and which kinds a person is told of -- and
whether the system is asked to show them too -- is kept under `notifications` in this machine's
`settings.toml`. Written here, at the bottom, so that the daemon reading that answer and the
terminal interface drawing it spell the kinds alike without either reaching into the other.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["KINDS", "preferences"]

#: Every kind of notice there is: an epic of a flow or a chat's turn done, an epic failed, an
#: epic of a flow stopped, a person asked, and a flow listening for what to say next.
KINDS = ("done", "failed", "stopped", "asked", "listening")


def preferences(held: Mapping[str, Any]) -> dict[str, Any]:
    """Which notifications are wanted, as `settings.toml` holds them: every one, where it is silent.

    Args:
      held: Everything `settings.toml` holds.

    Returns:
      `kinds`, whether each kind is told, and `system`, whether the system is asked to show
      them too.
    """
    said: object = held.get("notifications")
    wanted = cast("dict[str, Any]", said) if isinstance(said, dict) else {}
    kinds: object = wanted.get("kinds")
    each = cast("dict[str, Any]", kinds) if isinstance(kinds, dict) else {}
    return {
        "kinds": {kind: each.get(kind) is not False for kind in KINDS},
        "system": wanted.get("system") is not False,
    }
