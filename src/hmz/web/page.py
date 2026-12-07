"""Where the page's own files are: the web unit's `web/static`, as this install carries it.

The page is a unit of its own, beside this package rather than in it: `web/static` at the root
of the repository. The wheel carries a copy of it under `static/` beside this module, which
publish.yml stages there before building; :func:`static` is what reaches that copy, else the
checkout's `web/static`, for a run from a checkout.
"""

from __future__ import annotations

from pathlib import Path

__all__ = ["static"]


def static() -> Path:
    """The directory the page's files are in: `index.html`, its modules, `vendor/`, ...

    The wheel's copy beside this module where there is one, else this checkout's `web/static`.

    Returns:
      Its path, whether or not anything is there.
    """
    here = Path(__file__).resolve().parent
    packaged = here / "static"
    if (packaged / "index.html").is_file():
        return packaged
    return here.parents[2] / "web" / "static"
