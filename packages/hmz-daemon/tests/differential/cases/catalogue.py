"""The newest release, learned from a source of the case's own as a hello asks for it."""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING

from sides import PATIENCE, QUIET, protocol

from . import case

if TYPE_CHECKING:
    from sides import Side

CLIENT = {"name": "test", "kind": "cli"}


def learns(on: Side, name: str, said: object, within: float = PATIENCE) -> None:
    """Has a daemon started anew learn the newest release from a file that says this.

    Whether it kept one is looked at once it has, or `within` so many seconds.
    """
    kept = on.runtime / "hmz/releases.json"
    kept.unlink(missing_ok=True)
    source = on.root / "pypi.json"
    source.write_text(json.dumps(said))
    settings = QUIET.replace(
        "releases = false", f"releases = {json.dumps(str(source))}"
    )
    (on.config / "hmz/settings.toml").write_text(settings)
    on.start()
    client = on.session(hello=False)
    client.call("session.hello", protocol=protocol(), client=CLIENT, newest=True)
    until = time.monotonic() + within
    while not kept.exists() and time.monotonic() < until:
        time.sleep(0.02)
    on.says(name, kept.read_text() if kept.exists() else None)
    on.stop()


@case()
def releases(on: Side) -> None:
    learns(on, "a release", {"info": {"version": "99.1.0"}})
    learns(on, "a pre-release", {"info": {"version": "99.2rc1"}})
    learns(on, "no release", {"info": {"version": "x.y"}}, within=1)
    learns(on, "another answer", {"info": 5}, within=1)
