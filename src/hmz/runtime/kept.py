"""What an agent is, written down.

An agent is a CLI, an account, and a model at an effort, or the name of a virtual nous, which
stands for whichever of those its graph comes to. What it may do, the capabilities it
is granted and the skills it carries are not its own to hold: they are the flow's, declared
where the flow declares the agent's role. Where its work lands is not its own either: that is
the environment the flow opens its session in. So this is a shape and the two directions it
goes in, and nothing else -- the same word `-a` takes after the role.

Here rather than beside the interface because both ways in read it: the interface writes an
agent down per workspace per flow and a command line reads the same file back, and a command
line that had to load a terminal interface to read a file of six lines would be paying for a
layer it does not use.
"""

from __future__ import annotations

from typing import NamedTuple

from hmz.coganchor.spelling import parted

__all__ = ["Runs", "read_back", "written"]


class Runs(NamedTuple):
    """What one agent of a flow was set up to run.

    Attributes:
      spec: The agent itself, as `cli/model:effort`, or the name of a virtual nous.
      provider: The account its turns run as, by the name a provider of its CLI was made
        under, or "" to run as this machine is already signed in.
    """

    spec: str
    provider: str = ""


def written(runs: Runs) -> str:
    """One agent as it goes into a file: the word `-a` takes after `<role>=`.

    Args:
      runs: What the agent is.

    Returns:
      `cli@provider/model:effort`, or `cli/model:effort` for one that runs as this machine
      is signed in; a virtual nous is its name alone.
    """
    cli, slash, rest = runs.spec.partition("/")
    if not slash:
        return runs.spec
    account = f"@{runs.provider}" if runs.provider else ""
    return f"{cli}{account}/{rest}"


def read_back(said: object) -> Runs | None:
    """One agent as it comes back off a file, or None where what is there is not one.

    Read from both ends, as a command line reads one: see
    :func:`hmz.coganchor.spelling.parted`.

    Args:
      said: What the file holds for it.

    Returns:
      The agent, or None for an entry written by hand and not the way these are written.
    """
    if not isinstance(said, str):
        return None
    if "/" not in said:
        from hmz.coganchor import nous

        # A word with no `/` is a virtual nous by name (Section 3.4.13 of [HMZ-EXEC]).
        return Runs(said) if nous.virtual(said) else None
    head, slash, rest = said.partition("/")
    cli, _, provider = head.partition("@")
    model, effort = parted(rest)
    if not (slash and cli and model.strip()):
        return None
    # No effort is written `auto`, as a line writes it: see `hmz.coganchor.backends.AUTO`.
    return Runs(f"{cli}/{model}:{effort.strip() or 'auto'}", provider)
