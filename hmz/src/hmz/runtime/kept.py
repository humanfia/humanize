"""What an agent is, written down.

An agent is a CLI, an account, and a model at an effort, or the name of a virtual nous, which
stands for whichever of those its graph comes to. What it may do, the capabilities it
is granted and the skills it carries are not its own to hold: they are the flow's, declared
where the flow declares the agent's role. Where its work lands is not its own either: that is
the environment the flow opens its session in. So this is a shape and the two directions it
goes in, and nothing else -- the same word `-a` takes after the role.

The shape and both directions are :mod:`hmz.model.agents`, which every end reads; what is
here is reading one back the way this machine's settings must, where a word that is a
harness's name -- an added CLI's among them -- is no virtual nous.
"""

from __future__ import annotations

from hmz.model.agents import Runs, written
from hmz.model.agents import read_back as _read_back

__all__ = ["Runs", "read_back", "written"]


def read_back(said: object) -> Runs | None:
    """One agent as it comes back off a settings file, or None where it is not one.

    Args:
      said: What the file holds for it.

    Returns:
      The agent, as :func:`hmz.model.agents.read_back` reads it, where a bare word that is a
      harness's name is no virtual nous -- asked of :func:`hmz.coganchor.backends.names`,
      which writes nothing; or None.
    """
    from hmz.coganchor import backends

    return _read_back(said, harness=backends.names)
