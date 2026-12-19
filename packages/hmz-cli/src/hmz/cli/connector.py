"""``hmz connector`` -- run or list transport connectors via ``hmz.connectors`` entry points."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import sys
from typing import Final

from .tree import DONE, UNREAD, missing_plugin

__all__ = ["KNOWN_CONNECTORS", "connector"]

#: Known built-in connector kinds mapped to (package, extra).
KNOWN_CONNECTORS: Final[dict[str, tuple[str, str]]] = {
    "stdio": ("hmz-connector-stdio", "connector-stdio"),
    "tcp": ("hmz-connector-tcp", "connector-tcp"),
    "p2p": ("hmz-connector-p2p", "connector-p2p"),
}


def _discovered() -> dict[str, importlib.metadata.EntryPoint]:
    return {
        ep.name: ep for ep in importlib.metadata.entry_points(group="hmz.connectors")
    }


def _list(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="hmz connector list",
        allow_abbrev=False,
        description="List installed transport connectors.",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    eps = _discovered()
    all_kinds = sorted(set(KNOWN_CONNECTORS) | set(eps))
    items = [
        {
            "kind": kind,
            "installed": kind in eps,
            "entry_point": eps[kind].value if kind in eps else None,
        }
        for kind in all_kinds
    ]
    if args.json:
        print(json.dumps({"connectors": items}, ensure_ascii=False))
        return DONE
    for item in items:
        status = "installed" if item["installed"] else "not installed"
        print(f"{item['kind']:<8s} {status}")
    return DONE


def _help_text() -> str:
    return (
        "usage: hmz connector <command> [args...]\n\n"
        "Run or inspect transport connectors bridging a controller.\n\n"
        "commands:\n"
        "  list     list installed transport connectors\n"
        "  stdio    bridge stdio to a controller socket or route\n"
        "  tcp      expose a local controller over TLS/TCP\n"
        "  p2p      expose a local controller over peer-to-peer transport\n"
    )


def connector(argv: list[str]) -> int:
    """Runs ``hmz connector <kind> ...``."""
    if not argv or argv[0] in ("-h", "--help"):
        print(_help_text(), end="")
        return DONE

    kind, rest = argv[0], argv[1:]
    if kind == "list":
        return _list(rest)

    eps = _discovered()
    ep = eps.get(kind)
    if ep is None:
        if kind in KNOWN_CONNECTORS:
            package, extra = KNOWN_CONNECTORS[kind]
            return missing_plugin(
                f"connector {kind}",
                package,
                extra,
                as_json="--json" in rest,
            )
        print(
            f"hmz connector: unknown connector {kind!r} (expected one of: "
            f"{', '.join(sorted({'list', *KNOWN_CONNECTORS, *eps}))})",
            file=sys.stderr,
        )
        return UNREAD

    try:
        entry = ep.load()
    except ModuleNotFoundError as missing:
        if kind in KNOWN_CONNECTORS:
            package, extra = KNOWN_CONNECTORS[kind]
            return missing_plugin(
                f"connector {kind}",
                package,
                extra,
                as_json="--json" in rest,
            )
        print(f"hmz connector {kind}: {missing}", file=sys.stderr)
        return UNREAD

    return int(entry(rest))
