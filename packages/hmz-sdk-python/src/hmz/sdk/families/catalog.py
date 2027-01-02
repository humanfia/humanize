"""The flows a catalogue lists, to look at (`catalog.*`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from . import Family

__all__ = ["Catalog", "Listed", "Listing", "Passed"]


@dataclass(frozen=True)
class Listed:
    """One flow a catalogue lists."""

    id: str
    """Its whole id, as `hmz run -f` takes it."""
    description: str
    """The line the catalogue gives of it."""
    versions: tuple[str, ...]
    """The tags of its repository, newest first."""


@dataclass(frozen=True)
class Passed:
    """An entry of a catalogue that could not be read."""

    at: str
    why: str


@dataclass(frozen=True)
class Listing:
    """What a catalogue lists."""

    catalog: str
    """The id of the catalogue read."""
    flows: tuple[Listed, ...]
    skipped: tuple[Passed, ...]
    answer: dict[str, Any]
    """Everything the daemon answered."""


class Catalog(Family):
    """The flows a catalogue lists: nothing it lists is fetched or run."""

    METHODS: ClassVar = ("catalog.list",)

    def list(self, catalog: str | None = None) -> Listing:
        """The flows of the public catalogue, or of the one whose id `catalog` is.

        Raises:
          hmz.sdk.Refused: 400, for a `catalog` that is no id; 404, for one that cannot be
            fetched or holds no catalogue.
        """
        said = self._call("catalog.list", catalog=catalog or None)
        return Listing(
            said["catalog"],
            tuple(
                Listed(one["id"], one.get("description") or "", tuple(one["versions"]))
                for one in said["flows"]
            ),
            tuple(Passed(one["at"], one["why"]) for one in said["skipped"]),
            dict(said),
        )
