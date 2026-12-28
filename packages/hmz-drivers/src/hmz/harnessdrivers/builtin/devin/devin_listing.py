"""How Devin CLI is asked which models it runs: `devin models list --format json`, read.

`devin models list --format json` returns a JSON object with a `families` list, each family
holding its `variants` (`model_uid`). Variants that differ only by a trailing effort suffix
(`claude-opus-5-low`, `claude-opus-5-high`, `claude-opus-5-max`) collapse into their base
model id with those exact efforts ordered hardest-first; when a dotted family's variants use
hyphens (`claude-opus-4-7-low` under slug `claude-opus-4.7`) and no bare hyphenated UID exists,
the canonical family `slug` is emitted rather than an unlisted synthetic id. Standalone variants
(`kimi-k2-6`, `swe-2-1-high-lightning`, `fusion-*` pairings) are offered as-is.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.drivers._internal.model.accounts import Model
from hmz.harnessdrivers.engine import loaded

if TYPE_CHECKING:
    from collections.abc import Callable

    from hmz.harnessdrivers import Profile

__all__ = ["catalogue"]


def catalogue(profile: Profile, run: Callable[..., str]) -> list[Model]:
    """Reads `devin models list --format json` into Humanize's model list.

    Args:
      profile: Devin CLI's profile, which holds its effort ladder hardest-first.
      run: Invokes `devin` under the account being queried.

    Returns:
      One :class:`~hmz.model.accounts.Model` per base model or standalone variant, in the
      order Devin listed its families and variants, with each model narrowed to the efforts
      its own variants advertise.
    """
    payload = loaded(run(["models", "list", "--format", "json"]))
    raw_families = payload.get("families")
    if not isinstance(raw_families, list):
        return []

    ordered: list[str] = []
    efforts_by_name: dict[str, set[str]] = {}

    def record(name: str, rung: str = "") -> None:
        if name not in efforts_by_name:
            ordered.append(name)
            efforts_by_name[name] = set()
        if rung:
            efforts_by_name[name].add(rung)

    for item in cast("list[Any]", raw_families):
        if not isinstance(item, dict):
            continue
        family = cast("dict[str, Any]", item)
        family_uid = str(family.get("family_uid") or "").strip()
        slug = str(family.get("slug") or "").strip()
        raw_variants = family.get("variants")
        if not isinstance(raw_variants, list):
            continue
        uids = [
            str(cast("dict[str, Any]", one).get("model_uid") or "").strip()
            for one in cast("list[Any]", raw_variants)
            if isinstance(one, dict)
        ]
        uids = [uid for uid in uids if uid]
        if family_uid == "fusion":
            for uid in uids:
                record(uid)
            continue
        _collect_family(uids, slug, profile.efforts, record)

    return [
        Model(
            name,
            tuple(rung for rung in profile.efforts if rung in efforts_by_name[name]),
            profile.swarms,
        )
        for name in ordered
    ]


def _collect_family(
    uids: list[str],
    slug: str,
    ladder: tuple[str, ...],
    record: Callable[[str, str], None],
) -> None:
    """Groups effort-suffixed variants of one family onto their canonical model id."""
    uid_set = set(uids)
    slug_hyphen = slug.replace(".", "-") if slug else ""
    for uid in uids:
        matched = next((rung for rung in ladder if uid.endswith(f"-{rung}")), "")
        if matched:
            base = uid.removesuffix(f"-{matched}")
            if base:
                canonical = (
                    slug
                    if slug and base not in uid_set and base == slug_hyphen
                    else base
                )
                record(canonical, matched)
                continue
        record(uid, "")
