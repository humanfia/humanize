"""The Agent Client Protocol's harness driver: what drives a CLI added by hand.

The ACP client itself -- :class:`~hmz.harnessdrivers.engine.AcpAgent`, its sessions and its
config -- is the engine's rather than this package's, for three readers that are not drivers:
every CLI somebody adds at the prompt is driven by it under its own name, with a profile
the engine makes for that name the way :data:`PROFILE` is made here; the
agent made for one is told which CLI it is when it is built; and a driver of a CLI that
speaks the protocol under a name of its own -- Grok Build's -- is written with its pieces,
which the engine hands out as `ACP_*`. So this driver is the protocol as a harness in its own
right, `acp`: the harness a flow's role typed `AcpAgent` is bound to, and the profile saying
the little the protocol itself says of any CLI that speaks it. It names no CLI of its own, so
it is no program on any `PATH` and is offered nowhere a harness is picked: `-a coder=acp/...`
is refused for want of a command to start, and a CLI is added under the name it runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.harnessdrivers import UNSAID, Profile

if TYPE_CHECKING:
    from hmz.harnessdrivers.engine import AcpAgent, AcpAgentConfig

__all__ = ["PROFILE", "AcpDriver"]

#: What a CLI known only by the protocol it speaks is: no home Humanize can find, no logs it
#: can read, and one rung of an effort ladder, because the protocol describes none of those.
#: What it does say is that a conversation can be picked back up -- `session/resume` restores
#: one and `session/load` replays it -- and that `session/fork` is a call in it; an agent that
#: serves neither refuses where it is asked rather than here.
PROFILE = Profile(
    name="acp",
    aliases=("acp",),
    home_var="",
    home_dir="",
    logs=(),
    efforts=(UNSAID,),
    resumes=True,
    forks=True,
)


class AcpDriver:
    """The harness driver its `hmz.toml` names: the protocol's profile, agent and config."""

    profile = PROFILE
    #: Its CLI is started by the owner of its process, and so is what that has its client do for it.
    starts = "owner"

    @property
    def agent(self) -> type[AcpAgent]:
        """The class driving it, imported with the engine it is written on."""
        from hmz.harnessdrivers.engine import AcpAgent

        return AcpAgent

    @property
    def config(self) -> type[AcpAgentConfig]:
        """What that is built from."""
        from hmz.harnessdrivers.engine import AcpAgentConfig

        return AcpAgentConfig
