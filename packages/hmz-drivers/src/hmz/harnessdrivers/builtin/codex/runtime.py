"""The programs of Codex's own runtime, which stay on this machine when its work is on another.

What its driver's `Mirroring.programs` answers. A path here is the string a traced process
named, as it is there, so `pathlib` is not reached for.
"""

from __future__ import annotations

import os
import shutil

from .profile import PROFILE

__all__ = ["programs"]

#: The npm packages the native CLI Codex hands over to comes in, one for each kind of machine,
#: and where each keeps it.
_NATIVE = (
    ("codex-linux-x64", os.path.join("vendor", "x86_64-unknown-linux-musl", "bin")),
    ("codex-linux-arm64", os.path.join("vendor", "aarch64-unknown-linux-musl", "bin")),
)

#: Where its standalone installer keeps every release it installed, under its home: a store
#: per program -- the CLI, the app server's daemon -- each with the link naming the release
#: that runs, which it updates itself by moving.
_PACKAGES = "packages"


def programs(program: str, shebang: tuple[str, ...]) -> list[str]:
    """Return the Node, native CLI and code-mode host that implement Codex.

    And the stores its standalone installer keeps every release in, whichever program was
    started: under `~/.codex`, and under the home `CODEX_HOME` names instead, where that
    installer made them -- or, asked with no program, for a Codex not installed here, wherever
    it might have.
    """
    homes = (os.path.expanduser(f"~/{PROFILE.home_dir}"), str(PROFILE.directory()))
    stores = [os.path.join(home, _PACKAGES) for home in dict.fromkeys(homes)]
    if not program:
        return stores
    kept = [store for store in stores if os.path.isdir(store)]
    node = next((part for part in shebang if os.path.basename(part) == "node"), None)
    if node:
        found = shutil.which(node) if os.path.sep not in node else node
        if found and os.path.exists(found):
            kept.extend((os.path.abspath(found), os.path.realpath(found)))

    package = os.path.dirname(os.path.dirname(program))
    candidates = [program]
    for named, vendor in _NATIVE:
        candidates.extend(
            os.path.join(one, vendor, "codex")
            for one in (
                package,
                os.path.join(package, "node_modules", "@openai", named),
                os.path.join(os.path.dirname(package), named),
            )
        )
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
