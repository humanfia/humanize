"""Whether what a loaded flow lists under `dependencies` is met by what this Python has."""

from __future__ import annotations

from importlib import metadata
from typing import TYPE_CHECKING

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["unmet"]


def unmet(requirements: Iterable[str]) -> str | None:
    """The first requirement nothing installed meets, as it is written, or None.

    One is met where its marker is false here, or a distribution of its name is installed whose
    version its specifiers take (any version for a requirement by URL), and each requirement its
    extras add is met too. One that is no PEP 508 requirement is met by nothing.
    """
    for one in requirements:
        try:
            said = Requirement(one)
        except InvalidRequirement:
            return one
        if not _met(said, "", set()):
            return one
    return None


def _met(said: Requirement, extra: str, seen: set[tuple[str, str]]) -> bool:
    if said.marker is not None and not said.marker.evaluate({"extra": extra}):
        return True
    try:
        there = metadata.distribution(said.name)
    except metadata.PackageNotFoundError:
        return False
    version = there.version
    if said.url is None and said.specifier:
        try:
            if not said.specifier.contains(version, prereleases=True):
                return False
        except InvalidVersion:
            return False
    name = canonicalize_name(said.name)
    for wanted in said.extras:
        key = (name, canonicalize_name(wanted))
        if key in seen:
            continue
        seen.add(key)
        for text in there.requires or ():
            try:
                added = Requirement(text)
            except InvalidRequirement:
                continue
            # Those that extra adds: their marker holds with it and not without it.
            if added.marker is None or not added.marker.evaluate({"extra": wanted}):
                continue
            if added.marker.evaluate({"extra": ""}):
                continue
            if not _met(added, wanted, seen):
                return False
    return True
