"""How a person's terminal interface looks: which side of its theme is drawn.

The terminal interface keeps its preset, its side and its language under `tui` in this
machine's `settings.toml`, through the daemon's `settings.*` as every setting is. Written
here, at the bottom, so that the daemon refusing a side that is none and the interface drawing
one name the sides alike.
"""

from __future__ import annotations

from typing import Final

__all__ = ["APPEARANCES"]

#: Which side of the theme in use is drawn: the one the terminal asks for, one of the two,
#: or neither -- the terminal's own colours.
APPEARANCES: Final = ("auto", "light", "dark", "terminal")
