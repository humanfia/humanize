"""The skills a session carries: the ones its CLI installs, and the ones a flow brings.

Two halves, and the difference between them is who they belong to.

The first is a reading. A skill installed on this machine is the CLI's own -- installed the
way that CLI installs one and switched off the way that CLI switches one off -- so Humanize
lists them so that whoever is setting an agent up can see what it will be carrying, and
changes nothing about any of them. Nothing is asked of the CLI itself, for the reason nothing
else here asks it either: starting one costs seconds a prompt does not have. Where each of
them looks is written down in :mod:`hmz.coganchor.backends`, and reading a `SKILL.md` is reading its
front matter and stopping.

The second is what a flow brings: the skills it works by, which every session its agents
open gets. They go into the virtual home the session's CLI is started in
(:attr:`~hmz.coganchor.profile.Profile.lodges`), beside links to
the user's own, or are named in its configuration where a CLI reads them from a list -- never
into the workspace, which is the project's and holds nothing of Humanize's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "SKILLS",
    "Loaded",
    "Skill",
    "shortened",
]

_ABOUT = 90

#: The layout every one of these CLIs reads a skill in: a directory of skills, one directory
#: apiece, each holding the file that is the skill. It is what a flow keeps its own in too, so
#: that a skill written for one of these CLIs is a skill a flow can carry unchanged.
SKILLS = "skills"


@dataclass(frozen=True, slots=True)
class Skill:
    """One skill a backend would load.

    Attributes:
      name: What the CLI knows it by, which is what a turn is told about: the name in its
        front matter, or the directory it is in where it states none -- which is the rule
        every one of these CLIs reads a skill by.
      about: The line it describes itself with, which is what says whether to switch it off.
      whose: Where it came from: yours, or this project's.
    """

    name: str
    about: str
    whose: str


def shortened(about: str) -> str:
    """A skill's description, on one line and cut to what a row has room for."""
    about = " ".join(about.split())
    return about[:_ABOUT] + ("…" if len(about) > _ABOUT else "")


@dataclass(frozen=True, slots=True)
class Loaded:
    """One skill a flow brings, to be given to every session its agents open.

    Attributes:
      name: What it is called, which is the directory it is in -- and the name the CLI will
        know it by once it is lodged.
      at: Where it is now: inside the flow, or inside the clone of a repository the flow
        named.
      whose: What brought it, for whoever is being shown what a flow works by: the flow
        itself, or the repository it was named in.
    """

    name: str
    at: Path
    whose: str = ""
