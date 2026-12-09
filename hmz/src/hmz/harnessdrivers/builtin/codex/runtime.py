"""The programs of Codex's own runtime, which stay on this machine when its work is on another.

Moved out of :mod:`hmz.coganchor.statepaths`, where it was `_codex_runtime_programs`. A path
here is the string a traced process named, as it is there, so `pathlib` is not reached for.
"""

from __future__ import annotations

import os
import shutil

__all__ = ["programs"]

#: Where Codex's npm package keeps the native CLI it hands over to, under the package.
_VENDOR_BIN = os.path.join("vendor", "x86_64-unknown-linux-musl", "bin")


def programs(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Return the Node, native CLI and code-mode host that implement Codex."""
    kept: list[str] = []
    node = next((part for part in shebang if os.path.basename(part) == "node"), None)
    if node:
        found = shutil.which(node) if os.path.sep not in node else node
        if found and os.path.exists(found):
            kept.extend((os.path.abspath(found), os.path.realpath(found)))

    package = os.path.dirname(os.path.dirname(program))
    candidates = [
        program,
        os.path.join(package, _VENDOR_BIN, "codex"),
        os.path.join(
            package,
            "node_modules",
            "@openai",
            "codex-linux-x64",
            _VENDOR_BIN,
            "codex",
        ),
        os.path.join(
            os.path.dirname(package),
            "codex-linux-x64",
            _VENDOR_BIN,
            "codex",
        ),
    ]
    for candidate in candidates:
        if os.path.basename(candidate) != "codex" or not os.path.isfile(candidate):
            continue
        native = os.path.realpath(candidate)
        kept.extend((os.path.abspath(candidate), native))
        for directory in {os.path.dirname(candidate), os.path.dirname(native)}:
            host = os.path.join(directory, "codex-code-mode-host")
            if os.path.isfile(host):
                kept.extend((os.path.abspath(host), os.path.realpath(host)))
    return kept
