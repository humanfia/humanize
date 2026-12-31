"""The effect manifests of `protocol/`, each with what it takes of another's.

The manifest of a program that stands on `hmz.sdk` lists its own entries, and its header says that
all of `protocol/sdk/effects.yaml` stands beside them but the entries named there.
"""

import re
from pathlib import Path
from typing import Any, cast

import yaml

PROTOCOL = Path(__file__).parents[2] / "protocol"

_BESIDE = re.compile(
    r"# Beside what stands below, all of protocol/(\w+)/effects\.yaml but"
)
_BUT = re.compile(r"#   (\w+)\.(\w+): (.+)")


def taken(unit: str) -> tuple[str, dict[tuple[str, str], set[str]]] | None:
    """The unit whose entries a manifest takes, and which of them it does not, by their list."""
    lines = iter((PROTOCOL / unit / "effects.yaml").read_text("utf-8").splitlines())
    other = next((found[1] for line in lines if (found := _BESIDE.fullmatch(line))), "")
    if not other:
        return None
    but: dict[tuple[str, str], set[str]] = {}
    for line in lines:
        if not line.startswith("#"):
            break
        found = _BUT.fullmatch(line)
        assert found, f"{unit}: no exception can be read of {line!r}"
        but.setdefault((found[1], found[2]), set()).update(found[3].split(", "))
    return other, but


def manifest(unit: str) -> dict[str, Any]:
    """What a unit may do: its own entries, and those it takes of another's."""
    own = yaml.safe_load((PROTOCOL / unit / "effects.yaml").read_text("utf-8"))
    if (takes := taken(unit)) is None:
        return own
    other, but = takes
    for surface, lists in manifest(other).items():
        if not isinstance(lists, dict):
            continue
        for key, listed in cast("dict[str, Any]", lists).items():
            if isinstance(listed, list):
                entries = cast("list[str]", listed)
                without = but.pop((surface, key), set())
                assert without <= {*entries}, f"{unit}: {other} has no {without}"
                left = [one for one in entries if one not in without]
                mine = own[surface][key]
                own[surface][key] = mine + [one for one in left if one not in mine]
    assert not but, f"{unit}: {other} has no list {but}"
    return own
