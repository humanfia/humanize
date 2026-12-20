"""Where the page's own files are: the web unit's `web/static`, as this install carries it.

The page is a unit of its own, beside this package rather than in it: `web/static` at the root
of the repository. The wheel carries a copy of it under `web/static/` beside this module, which
publish.yml stages there before building. :func:`static` reaches the checkout's `web/static`
first, for a run from a checkout, and that copy otherwise: a copy left behind by a local build
then never hides an edit to the page, as `hmz.rpc` reads `protocol/daemon/openrpc.json` first too.

Under every layer, as `hmz.where` is: `hmz.web` serves these files, and `hmz.words` reads the
page's catalogs among them (`i18n/<lang>.json`), which are what the command line and the
terminal interface say too.
"""

from __future__ import annotations

from pathlib import Path

__all__ = ["static"]


def static() -> Path:
    """The directory the page's files are in: `index.html`, its modules, `i18n/`, `vendor/`, ...

    This checkout's `web/static` where there is one, else the wheel's copy beside this module.

    Returns:
      Its path, whether or not anything is there.
    """
    here = Path(__file__).resolve().parent
    root = here.parents[3]
    for checkout in (
        root / "packages" / "hmz-web-ui" / "static",
        root / "web" / "static",
    ):
        if (checkout / "index.html").is_file():
            return checkout
    return here / "web" / "static"
