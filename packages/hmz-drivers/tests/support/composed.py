"""What the daemon is held to as it composes the start of each CLI, and the drivers' part of it.

Each file of :data:`FIXTURES` has what its driver says of its harness, and what a CLI of it was
started with under each permission, placement, account and holder when the drivers last started
their CLIs themselves. That is frozen: it is the widest that the daemon may have a CLI reach, and
`packages/hmz-daemon/src/harness/composing/tests` composes each case anew and compares. What the
driver says is not, and is written again by `python -m tests.support.composed` in
`packages/hmz-drivers`, which says what changed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["FIXTURES", "drivers", "recorded", "said"]

_REPOSITORY: Final = Path(__file__).resolve().parents[4]
#: Where they are kept: a file a driver, beside the test of the daemon's that reads them.
FIXTURES: Final = _REPOSITORY / "packages/hmz-daemon/tests/composed"

#: What begins the line that a file has what its driver says on.
_SAID: Final = ' "info": '


def drivers() -> list[str]:
    """The drivers that there is a file of."""
    return sorted(at.stem for at in FIXTURES.glob("*.json") if at.stem != "differences")


def said(id_: str) -> dict[str, Any]:
    """What a driver of Humanize's own says of its harness, as far as a start comes of it."""
    from hmz.drivers._internal.hello import Plugin
    from hmz.drivers.harnessdriving.info import described
    from hmz.drivers.harnessdriving.served import Served

    root = _REPOSITORY / "packages/hmz-drivers" / id_.replace("-", "_")
    served = Served(Plugin(id=id_, root=root, format="0", object="x:y"))
    info = json.loads(json.dumps(described(served.driver())))
    return {
        "profile": {
            name: one
            for name, one in info["profile"].items()
            if name not in ("signs", "bundles", "journal")
        },
        "mirror": info["mirror"],
    }


def recorded(id_: str) -> dict[str, Any]:
    """What the file of a driver has that it says."""
    (line,) = _lines(FIXTURES / f"{id_}.json")
    return json.loads(line.removeprefix(_SAID).rstrip().removesuffix(","))


def _lines(at: Path) -> Iterable[str]:
    text = at.read_text(encoding="utf-8")
    return (one for one in text.splitlines() if one.startswith(_SAID))


def _main() -> None:
    for id_ in drivers():
        at = FIXTURES / f"{id_}.json"
        (was,) = _lines(at)
        now = f"{_SAID}{json.dumps(said(id_))},"
        if now != was:
            text = at.read_text(encoding="utf-8")
            at.write_text(text.replace(was, now, 1), encoding="utf-8")
            print(f"{at.name} changed")  # noqa: T201


if __name__ == "__main__":
    _main()
