"""The parser every command of `hmz` reads its line with."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from .output import colours

__all__ = ["Parser"]


class Parser(argparse.ArgumentParser):
    """A parser whose help and errors are coloured only where a run would be."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Read by the versions of argparse that colour what they write, and by no other.
        self.color = colours(sys.stdout) and colours(sys.stderr)
