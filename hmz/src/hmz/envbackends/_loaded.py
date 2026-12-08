"""A backend's package, loaded into the process that runs it: the host's and the bridge's.

Both run as `python -m` on Humanize's interpreter, handed the package's directory and, for one
that depends on something, the site that is installed into (`--site`). That site goes first
on the module path, with whatever its `.pth` files add, and the package's directory before
it: so the backend's own modules are found ahead of anything of the same name installed with
Humanize, and what it depends on ahead of what Humanize does. The object its `hmz.toml` names
under `[backend] object` is then imported, and made where it is a class.

Nothing here reads anything of Humanize's but the flow API's errors: it runs in the backend's
process, and its layer is the backend API's.
"""

from __future__ import annotations

import importlib
import site
import sys
import tomllib
from typing import TYPE_CHECKING, Any, cast

from . import EnvBackend

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["loaded", "put_first"]


def put_first(at: str) -> None:
    """Puts a directory first on the module path, with what its `.pth` files add after it."""
    before = list(sys.path)
    site.addsitedir(at)
    added = [one for one in sys.path if one not in before]
    sys.path[:] = [*added, *before]


def loaded(package: Path) -> EnvBackend[Any]:
    """The backend a package's `hmz.toml` names, imported, and made where it is a class.

    Args:
      package: The directory holding its `hmz.toml`.

    Raises:
      ValueError: If its `hmz.toml` names no object, or what it names is no env backend.
      ImportError: If the module cannot be imported.
      OSError: If the `hmz.toml` cannot be read.
    """
    with (package / "hmz.toml").open("rb") as held:
        said = tomllib.load(held)
    table: object = said.get("backend")
    named = (
        cast("dict[str, object]", table).get("object")
        if isinstance(table, dict)
        else None
    )
    if not isinstance(named, str) or ":" not in named:
        raise ValueError(f"{package}/hmz.toml names no [backend] object as MODULE:ATTR")
    module, _, attr = named.partition(":")
    root = str(package.absolute())
    if root not in sys.path:
        sys.path.insert(0, root)
    found: object = importlib.import_module(module)
    for part in attr.split("."):
        found = getattr(found, part)
    if isinstance(found, type):
        found = found()
    if not isinstance(found, EnvBackend):
        raise ValueError(  # noqa: TRY004 -- what a package says, not a type
            f"{named} is no env backend: it needs config, open, close and check"
        )
    return cast("EnvBackend[Any]", found)
