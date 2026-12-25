"""A driver's package, loaded into the process the bridge (:mod:`.bridge`) runs as.

It runs as `python -Pm` on Humanize's interpreter, handed the package's directory and, for one
that depends on something, the site that is installed into (`--site`). As in every process a
driver is imported into, that site goes last on the module path, with whatever its `.pth`
files add, and the package's directory after it: what the driver depends on comes after what
Humanize does. The driver's top-level module is found in its own directory whatever else the
path holds. The object its `hmz.toml` names under `[driver] object` is then imported, and made
where it is a class.

Nothing here reads anything of Humanize's but the flow API's errors: it runs in the driver's
process, and its layer is the driver API's.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import site
import sys
import tomllib
from typing import TYPE_CHECKING, Any, cast

from . import EnvDriver

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["loaded", "put_last"]


def put_last(at: str) -> None:
    """Puts a directory last on the module path, with what its `.pth` files add after it."""
    if at not in sys.path:
        site.addsitedir(at)


def loaded(package: Path) -> EnvDriver[Any]:
    """The driver a package's `hmz.toml` names, imported, and made where it is a class.

    Args:
      package: The directory holding its `hmz.toml`.

    Raises:
      ValueError: If its `hmz.toml` names no object, or what it names is no env driver.
      ImportError: If the module cannot be imported.
      OSError: If the `hmz.toml` cannot be read.
    """
    with (package / "hmz.toml").open("rb") as held:
        said = tomllib.load(held)
    table: object = said.get("driver")
    named = (
        cast("dict[str, object]", table).get("object")
        if isinstance(table, dict)
        else None
    )
    if not isinstance(named, str) or ":" not in named:
        raise ValueError(f"{package}/hmz.toml names no [driver] object as MODULE:ATTR")
    module, _, attr = named.partition(":")
    root = str(package.absolute())
    if root not in sys.path:
        sys.path.append(root)
    top = module.partition(".")[0]
    if top not in sys.modules:
        spec = importlib.machinery.PathFinder.find_spec(top, [root])
        if spec is not None and spec.loader is not None:
            held = importlib.util.module_from_spec(spec)
            sys.modules[top] = held
            try:
                spec.loader.exec_module(held)
            except BaseException:
                sys.modules.pop(top, None)
                raise
    found: object = importlib.import_module(module)
    for part in attr.split("."):
        found = getattr(found, part)
    if isinstance(found, type):
        found = found()
    if not isinstance(found, EnvDriver):
        raise ValueError(  # noqa: TRY004 -- what a package says, not a type
            f"{named} is no env driver: it needs config, open, close and check"
        )
    return cast("EnvDriver[Any]", found)
