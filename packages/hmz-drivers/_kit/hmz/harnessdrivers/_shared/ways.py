"""The ways a CLI's accounts are made, which its profile lists: a :class:`Way`, and what it asks.

An account made by one is a :class:`Provider`.

And how an effort is written where it is none of a model's own rungs: :data:`AUTO`, whatever the
CLI makes it, and :data:`SWARM`, what goes before the rung of a turn taken as a fleet.
"""

from __future__ import annotations

from hmz.drivers._internal.model import accounts
from hmz.drivers._internal.model.accounts import Asked, Provider, Way

__all__ = ["AUTO", "SWARM", "Asked", "Provider", "Way"]

AUTO = accounts.AUTO
SWARM = accounts.SWARM
