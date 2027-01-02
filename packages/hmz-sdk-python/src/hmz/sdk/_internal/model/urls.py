"""URLs as Humanize shows them: with nothing that was signed into them."""

from __future__ import annotations

import re

__all__ = ["plain"]


def plain(url: str) -> str:
    """One URL with whatever was signed into it taken out.

    A URL may carry a sign-in, as `https://x-access-token:$TOKEN@github.com/org/repo` does,
    and whatever prints it would print the token with it into a scrollback and into the log of
    every job that ran it.

    Args:
      url: The URL, as somebody wrote it.

    Returns:
      The same URL with any user and password between `//` and `@` replaced, and the URL
      untouched where there is none -- which is nearly always.
    """
    return re.sub(r"(?<=//)[^/@]+@", "***@", url, count=1)
