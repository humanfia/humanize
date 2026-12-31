"""Whether a driver has its owner start its CLIs, which its class says: `starts = "owner"`.

Heeded of Humanize's own drivers alone (:attr:`.served.Served.starts`), while they go over to it
one by one: in a package from anywhere else it is not read, and that driver starts its CLIs itself.
It goes once no driver does.

Apart from what that takes (:mod:`.owning`), for the many processes that only say it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import ast
    from pathlib import Path

__all__ = ["OWNER", "STARTS", "says"]

#: The attribute of a driver's class that says who starts its CLIs, and what it says of its owner.
STARTS: Final = "starts"
OWNER: Final = "owner"

#: What a class that says it holds, so that no other module is read to its end.
_SAID: Final = re.compile(rf"^[ \t]+{STARTS}\b.*\b{OWNER}\b", re.MULTILINE)


def says(root: Path, object_: str) -> bool:
    """Whether the class that a manifest's `[driver] object` names says its owner starts its CLIs.

    Read off its source, without importing any of it: `driver.hello` is answered with it, which
    loads nothing. So the class says it in its own body, `starts = "owner"`.

    Args:
      root: The directory of the package.
      object_: What the manifest names: a module, `:`, and a class or what is made of one.
    """
    module, _, name = object_.partition(":")
    source = _source(root, module)
    if source is None or not _SAID.search(source):
        return False
    import ast

    try:
        body = ast.parse(source).body
    except (SyntaxError, ValueError):
        return False  # Which loading it says.
    classes = {one.name: one for one in body if isinstance(one, ast.ClassDef)}
    for one in body:
        # `driver = Driver(...)`
        if (
            isinstance(one, ast.Assign)
            and isinstance(one.value, ast.Call)
            and isinstance(one.value.func, ast.Name)
            and any(isinstance(to, ast.Name) and to.id == name for to in one.targets)
        ):
            name = one.value.func.id
    found = classes.get(name)
    return found is not None and any(map(_is_said, found.body))


def _is_said(one: ast.stmt) -> bool:
    """Whether a statement of a class's body is the one that says it."""
    import ast

    if isinstance(one, ast.Assign):
        to, value = one.targets, one.value
    elif isinstance(one, ast.AnnAssign):
        to, value = [one.target], one.value
    else:
        return False
    return (
        isinstance(value, ast.Constant)
        and value.value == OWNER
        and any(isinstance(it, ast.Name) and it.id == STARTS for it in to)
    )


def _source(root: Path, module: str) -> str | None:
    """The source of a module of a package, or None where there is none that can be read.

    One of Humanize's own may be named whole, from `hmz` on: what follows its directory is it.
    """
    parts = module.split(".")
    for first in range(len(parts)):
        at = root.joinpath(*parts[first:])
        for one in (at.with_name(f"{at.name}.py"), at / "__init__.py"):
            if one.is_file():
                try:
                    return one.read_text(encoding="utf-8")
                except (OSError, ValueError):
                    return None
    return None
