"""What an earlier hmz wrote and somebody still has: its bundles, and a repository it backed up to.

`brought/<version>` was written by the code of that version, in a home of its own: two epics, the
second picked up from the first, as bundles; and those and a chat, as the backup repository they
were pushed to, put in a bundle of git's. All ran at a path that is on no machine.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from . import case
from .backups import HELD, git, holds, modes, repository, target, went
from .runs import made_by, moved

if TYPE_CHECKING:
    from sides import Side

BROUGHT = Path(__file__).parents[1] / "brought"
WORKSPACE = (
    "/srv/somebody/project/a deeper/"
    "directory-than-most-with-a-name-that-goes-on-for-a-while"
)
VERSIONS = sorted(one.name for one in BROUGHT.iterdir())


@case()
def bundles(on: Side) -> None:
    """Each is an epic here, whichever of the two is brought in first."""
    client = on.start()
    for turned in (False, True):
        for version in VERSIONS:
            made = sorted((BROUGHT / version).glob("*.hmzepic"), reverse=turned)
            assert len(made) == 2
            for one in made:
                at = on.root / "tmp" / one.name
                shutil.copyfile(one, at)
                said = client.call("runs.import", path=str(at))
                assert "error" not in said, said
                client.call("runs.import", path=str(at))
            epics = []
            for one in made:
                name = one.name.removesuffix(".hmzepic")
                epics.append(Path(client.call("runs.get", name=name)["at"]))
                client.call("runs.artifacts", name=name)
                on.says("modes", modes(epics[-1]))
            client.call("runs.list")
            for epic in () if turned else epics:
                shutil.rmtree(epic)


@case()
def goes_on(on: Side) -> None:
    """One brought in where it ran is one a run goes on from, or why it is not."""
    client = on.start()
    for version in VERSIONS:
        made = sorted((BROUGHT / version).glob("*.hmzepic"))
        for one in made:
            at = on.root / "tmp" / one.name
            at.write_bytes(moved(one.read_bytes(), WORKSPACE, on))
            said = client.call("runs.import", path=str(at))
            assert "error" not in said, said
        for one in made:
            client.call("runs.get", name=one.name.removesuffix(".hmzepic"))


@case(drives=True, differs=made_by(HELD))
def repositories(on: Side) -> None:
    """All of it is told of and brought in, and backed up again as this machine's beside it."""
    named = {version: version.replace(".", "-") for version in VERSIONS}
    own = {version: repository(on, f"{version}.git") for version in VERSIONS}
    for version in VERSIONS:
        git(
            own[version],
            "fetch",
            "-q",
            str(BROUGHT / version / "own.bundle"),
            "main:main",
        )
    on.settings("".join(target(named[one], own[one]) for one in VERSIONS))
    client = on.start()
    for version, to in named.items():
        stored = client.call("backups.epics", target=to)["epics"]
        assert len(stored) == 3
        for one in stored:
            said = client.call("backups.pull", target=to, key=one["key"])
            assert "error" not in said, said
            of, of_it = ("chat", "chat") if one["chat"] else ("runs", "name")
            asked = {of_it: said["name"]}
            epic = Path(client.call(f"{of}.get", **asked)["at"])
            on.says("modes", modes(epic))
            client.call(f"{of}.backup", **asked, to=[to])
            went(epic, 1)
        client.call("backups.epics", target=to)
        on.says("held", holds(own[version]))
