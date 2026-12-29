"""Whether a turn is open where a rewind puts files back, whichever host of the daemon has it.

A rewind puts back the whole git worktree an environment is in, and every other host of the
daemon may have a session at work in it. So the daemon has each of them hold the turns about to
begin on that machine and say which are open there (:meth:`hmz.daemon.hosts.Hosts.rewinding`),
and the host that rewinds asks git, on the machine itself, whether one of those is in what the
rewind puts back.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, Self, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hmz.runtime.flowing.spi import Placement

__all__ = ["LONGEST", "WITHIN", "Machine", "Working"]

#: How long, in seconds, a turn waits for a rewind nobody says is over, as where the daemon that
#: said it began has gone: longer than a host gives one.
LONGEST = 300.0

#: Of each directory given, prints a line: 1 where rewinding the git worktree this is run in
#: changes what is there, 0 where it does not. A repository inside that worktree is another's
#: only where cleaning the worktree leaves it be: in the workspace's own `.hmz/`, or ignored
#: and in no other that is cleaned away.
WITHIN = r"""
top=$(git rev-parse --show-toplevel) && [ -n "$top" ] || exit 3
for at in "$@"; do
  case $at in '~') at=$HOME ;; '~/'*) at=$HOME/${at#'~/'} ;; esac
  at=$(cd -- "$at" 2>/dev/null && pwd -P || printf '%s\n' "$at")
  case $at/ in "${top%/}"/*) ;; *) echo 0; continue ;; esac
  own=$(cd -- "$at" 2>/dev/null && git rev-parse --show-toplevel 2>/dev/null) || own=$top
  here=0
  case ${own#"${top%/}/"} in .hmz/*) echo 0; continue ;; esac
  [ "$own" != "$top" ] || here=1
  while [ "$own" != "$top" ]; do
    git -C "$top" check-ignore -q -- "$own" 2>/dev/null || { here=1; break; }
    own=$(cd -- "${own%/*}/" && git rev-parse --show-toplevel 2>/dev/null) || own=$top
  done
  echo $here
done
"""


@dataclass(frozen=True, slots=True)
class Machine:
    """The machine a session or an environment works on, as hosts tell each other of it.

    Attributes:
      driver: Which kind of machine.
      provider: Which one of that kind.
      target: What its anchor reaches it by, which tells two containers of one provider apart;
        "" for this machine, and for one not up yet.
    """

    driver: str
    provider: str
    target: str

    @classmethod
    def of(cls, placed: Placement) -> Self:
        """The machine a placement is on."""
        anchor = getattr(placed.machine, "anchor", None)
        target = getattr(anchor, "target", None)
        return cls(str(placed.driver), placed.provider, str(target or ""))

    @classmethod
    def heard(cls, said: object) -> Self | None:
        """The machine another process said, or None where it said none: it may be any."""
        if not isinstance(said, dict):
            return None
        one = cast("Mapping[str, Any]", said)
        return cls(str(one["driver"]), str(one["provider"]), str(one["target"]))

    def said(self) -> dict[str, str]:
        """It, as it is said to another process."""
        return asdict(self)

    def may_be(self, other: Machine | None) -> bool:
        """Whether the two may be one, None being any."""
        if other is None:
            return True
        if bool(self.target) == bool(other.target):
            return self.target == other.target
        return (self.driver, self.provider) == (other.driver, other.provider)


@dataclass(frozen=True, slots=True)
class Working:
    """A session whose turn is open.

    Attributes:
      role: What it was opened for.
      workdir: Where it works on its machine, `~` as its driver says it.
    """

    role: str
    workdir: str

    @classmethod
    def heard(cls, said: Mapping[str, Any]) -> Self:
        """The session another process said."""
        return cls(str(said["role"]), str(said["workdir"]))

    def said(self) -> dict[str, str]:
        """It, as it is said to another process."""
        return asdict(self)
