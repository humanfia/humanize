"""What Humanize's own harness drivers still need that is not in the driver API.

All of it, so that a driver itself imports nothing of Humanize's that is not public or shared
between drivers: the machine directory a compile cache or a relay is kept in
(:func:`~hmz.drivers._internal.places.machine`), how a length of time is said, the refusal of a
word for a turn that is not open, what a tool of a flow's is to a session, and a merger the cog
has a port of, by the name both know it by (:func:`~hmz.coganchor.homes.named_merger`).

And the merger of a driver whose owner starts its CLI, for a copy of its package, which starts it
itself: it goes with the last driver that does.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from hmz.coganchor.homes import merged, named_merger
from hmz.coganchor.types import ReflectiveToolProtocol
from hmz.drivers._internal import places
from hmz.drivers._internal.model.figures import lasting
from hmz.drivers._internal.steering import NotOpenError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

__all__ = [
    "NotOpenError",
    "ReflectiveToolProtocol",
    "lasting",
    "named_merger",
    "places",
    "rules_merged",
]

#: The execpolicy file of Humanize's in the `rules/` of a virtual home of Codex's.
_RULES = "hmz.rules"


def rules_merged(names: list[str]) -> tuple[str, str]:
    """What merges a rule allowing each of these commands into a virtual home of Codex's."""
    return merged(_ruled, names)


@named_merger("codex:rules")
def _ruled(
    home: Path,
    names: list[str],
    readable: Callable[[str], bool],
    writable: Callable[[str], bool],
) -> None:
    """Writes the rules in a `rules/` of the home's own, beside a link to each file of the user's.

    Args:
      home: The virtual home, built moments ago and not yet started in.
      names: The commands, each as the one word that runs it.
      readable: What the agent may read, which this merge has no need to ask.
      writable: What it may write, which it has no need to ask either.
    """
    del readable, writable
    into = home / "rules"
    theirs = into.resolve() if into.is_symlink() else None
    if theirs is not None:
        into.unlink()
    into.mkdir(exist_ok=True)
    if theirs is not None and theirs.is_dir():
        for entry in theirs.iterdir():
            if entry.name != _RULES:
                (into / entry.name).symlink_to(entry)
    (into / _RULES).write_text(
        "".join(
            f'prefix_rule(pattern=[{json.dumps(name)}], decision="allow")\n'
            for name in names
        ),
        encoding="utf-8",
    )
