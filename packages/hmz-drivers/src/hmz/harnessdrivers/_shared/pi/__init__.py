"""pi, as its own driver and its fork omp's both drive it.

The agent holding `pi --mode rpc` open (:mod:`.agent`), the reader of the session logs both
write (:mod:`.traces`), and the thinking levels and the log names the two have alike.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["LADDER", "dated"]

#: What pi calls its thinking levels, hardest first. `off` is the model asked not to think at
#: all, which is an effort like any other here: it is the least of them, not the absence of a
#: setting.
LADDER = ("max", "xhigh", "high", "medium", "low", "minimal", "off")


def dated(path: Path) -> str:
    """The id of a log named `<started>_<id>`, as pi and omp name one."""
    return path.stem.partition("_")[2] or path.stem
