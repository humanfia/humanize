"""The ways a CLI's accounts are made, which its profile lists: a :class:`Way`, and what it asks.

And how an effort is written where it is none of a model's own rungs: :data:`AUTO`, whatever the
CLI makes it, and :data:`SWARM`, what goes before the rung of a turn taken as a fleet.
"""

from __future__ import annotations

from hmz.coganchor.types import Asked, Way, accounts

__all__ = ["AUTO", "SWARM", "Asked", "Way"]

AUTO = accounts.AUTO
SWARM = accounts.SWARM
