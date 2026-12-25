"""Writes each protocol's version where the repository states it, from the one place it is said.

Three protocols carry a version that a client and a server compare as they meet: the daemon's
(`session.hello`), the coganchor controller's (its own `session.hello`) and the coganchor node
channel's (`node.hello`). Each version is said once, by the implementation that answers to it
-- its owner -- and stated again wherever a reader looks for it: the protocol's documents in
`protocol/`, a client that speaks it, the docs. Those copies are written here from the owner
rather than beside it, so that moving a protocol to another version is its owner's one line,
and then this:

    uv run python tools/protocol_versions.py            # write every copy from its owner
    uv run python tools/protocol_versions.py --check    # exit 1 where a copy is stale

`hmz/tests/integration/test_core_protocol_versions.py` holds the copies to what this writes.
A test says what it compares against by importing the owner, not by copying it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent

#: A version, as every protocol here spells one.
_VERSION = r"\d+\.\d+\.\d+"


class Stated(NamedTuple):
    """One place a protocol's version is stated: a file, and how to find the version in it.

    Attributes:
      path: The file, from the repository's root.
      pattern: A regular expression matching the version and what is around it, as `before`,
        `version` and `after`; multiline.
      times: How many times the file states it so, every one of which is written.
    """

    path: str
    pattern: str
    times: int = 1

    def matches(self, text: str) -> list[re.Match[str]]:
        """Every place the file states the version, which must be `times` many."""
        found = list(re.finditer(self.pattern, text, flags=re.MULTILINE))
        if len(found) != self.times:
            raise SystemExit(
                f"{self.path}: states the version {len(found)} times, not {self.times}; "
                "update tools/protocol_versions.py with the file"
            )
        return found


def _around(before: str, after: str, *, line: bool = False) -> str:
    """A pattern finding a version between two pieces of text, each said literally.

    With `line`, `before` begins a line and `after` ends it: a declaration, which a longer name
    ending the same way, or a line declaring something more, is not.
    """
    return (
        f"{'^' if line else ''}(?P<before>{re.escape(before)})(?P<version>{_VERSION})"
        f"(?P<after>{re.escape(after)}){'$' if line else ''}"
    )


#: Each protocol: its owner, and every other place its version is stated.
PROTOCOLS: dict[str, tuple[Stated, tuple[Stated, ...]]] = {
    "daemon": (
        Stated(
            "packages/hmz-daemon/src/hmz/daemon/_internal/rpc/hello.py",
            _around('PROTOCOL = "', '"', line=True),
        ),
        (
            Stated(
                "packages/hmz-sdk-python/src/hmz/sdk/_internal/rpc/hello.py",
                _around('PROTOCOL = "', '"', line=True),
            ),
            Stated(
                "packages/hmz-cli/src/hmz/cli/_internal/rpc/hello.py",
                _around('PROTOCOL = "', '"', line=True),
            ),
            Stated(
                "packages/hmz-tui/src/hmz/tui/_internal/rpc/hello.py",
                _around('PROTOCOL = "', '"', line=True),
            ),
            Stated(
                "packages/hmz-web/src/hmz/web/_internal/rpc/hello.py",
                _around('PROTOCOL = "', '"', line=True),
            ),
            Stated(
                "packages/hmz-coganchor/src/hmz/coganchor/_internal/rpc/hello.py",
                _around('PROTOCOL = "', '"', line=True),
            ),
            Stated(
                "protocol/daemon/openrpc.json",
                _around('"title": "Humanize daemon",\n    "version": "', '"'),
            ),
            Stated(
                "protocol/daemon/asyncapi.yaml",
                _around("title: Humanize daemon session\n  version: ", "\n"),
            ),
            Stated(
                "protocol/daemon/asyncapi.yaml",
                _around("the protocol this document defines is ", ")"),
            ),
            Stated(
                "protocol/web/openapi.yaml",
                _around("title: hmz web\n  version: ", "\n"),
            ),
            Stated(
                "packages/hmz-sdk-javascript/src/client.js",
                _around("export const PROTOCOL = '", "'", line=True),
            ),
            Stated(
                "packages/hmz-web/src/hmz/web/static/rpc/client.js",
                _around("export const PROTOCOL = '", "'", line=True),
            ),
            Stated(
                "docs/reference/daemon.md", _around("This release uses protocol `", "`")
            ),
            Stated("docs/tutorials/custom-client.md", _around("protocol: '", "',")),
            Stated(
                "docs/tutorials/custom-client.md",
                _around("hello: hmz 0.0.0, protocol ", ", device "),
                times=2,
            ),
        ),
    ),
    "controller": (
        Stated(
            "packages/hmz-coganchor/src/controller/mod.rs",
            _around('pub const PROTOCOL: &str = "', '";', line=True),
        ),
        (
            Stated(
                "packages/hmz-coganchor/src/hmz/coganchor/controller.py",
                _around('PROTOCOL = "', '"', line=True),
            ),
            Stated(
                "protocol/coganchor/openrpc.json",
                _around('"title": "coganchor controller",\n    "version": "', '"'),
            ),
        ),
    ),
    "node": (
        Stated(
            "packages/hmz-coganchor/src/node/control.rs",
            _around('pub const PROTOCOL: &str = "', '";', line=True),
        ),
        (
            Stated(
                "protocol/coganchor/control.openrpc.json",
                _around(
                    '"title": "coganchor node control channel",\n    "version": "', '"'
                ),
            ),
        ),
    ),
}


def owned(protocol: str) -> str:
    """The version a protocol's owner says."""
    owner, _ = PROTOCOLS[protocol]
    (found,) = owner.matches((ROOT / owner.path).read_text(encoding="utf-8"))
    return found["version"]


def written() -> dict[str, str]:
    """Every file stating a version, as it is to read: each copy set to its owner's."""
    texts: dict[str, str] = {}
    for protocol, (_, copies) in PROTOCOLS.items():
        version = owned(protocol)
        for one in copies:
            text = texts.get(one.path)
            if text is None:
                text = (ROOT / one.path).read_text(encoding="utf-8")
            one.matches(text)
            texts[one.path] = re.sub(
                one.pattern,
                lambda found, version=version: (
                    f"{found['before']}{version}{found['after']}"
                ),
                text,
                flags=re.MULTILINE,
            )
    return texts


def stale() -> list[str]:
    """Every file whose copy of a version is not its owner's, by its path."""
    return [
        path
        for path, text in written().items()
        if (ROOT / path).read_text(encoding="utf-8") != text
    ]


def main(argv: list[str]) -> int:
    """Writes every copy, or with `--check` exits 1 naming each one that is stale."""
    if argv[1:] == ["--check"]:
        found = stale()
        for path in found:
            print(f"{path}: a protocol version is not its owner's; run {argv[0]}")
        return 1 if found else 0
    if argv[1:]:
        print(f"usage: {argv[0]} [--check]")
        return 2
    for path, text in written().items():
        at = ROOT / path
        if at.read_text(encoding="utf-8") != text:
            at.write_text(text, encoding="utf-8")
            print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
