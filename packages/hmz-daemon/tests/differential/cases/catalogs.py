"""`catalog.list`: the flows a catalogue lists, each by its id and the tags of its repository.

Every repository is one of this machine's own, which an id reaches through the user's `insteadOf`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import case
from .repos import commit, flow, put, verse

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

#: The host every id here names.
HOST = "git.example"


def listing(at: Path, flow_id: str, description: str = "") -> None:
    """Has a catalogue list a flow by its id."""
    said = f'format = "0"\ntype = "ref"\n\n[ref]\nof = "flow"\nid = "{flow_id}"\n'
    if description:
        said += f'description = "{description}"\n'
    put(at / "hmz.toml", said)


def served(on: Side) -> None:
    """Sends what is asked of the host of every id to the repositories of this machine."""
    with on.gits.open("a") as gits:
        gits.write(f'[url "file://{on.root}/srv/"]\n\tinsteadOf = https://{HOST}/\n')


@case()
def listed(on: Side) -> None:
    """One whose flows are in its own repository, in another, and nowhere; and what is none."""
    theirs, other = on.root / "srv/theirs", on.root / "srv/other"
    flows = verse(theirs)
    listing(flows / "a", f"{HOST}/theirs//a", "the first")
    listing(flows / "b", f"{HOST}/other")
    listing(flows / "gone", f"{HOST}/gone")
    put(flows / "broken/hmz.toml", "not = [toml")
    flow(flows / "plain", "plain")
    flow(theirs / "a", "a")
    commit(theirs, "v1.0.0")
    commit(theirs, "v1.1.0", "v2.0.0-rc.1", "not-a-version")
    flow(other, "b")
    commit(other, "v0.1.0")
    served(on)
    client = on.start()
    client.call("catalog.list", catalog=f"{HOST}/theirs")
    client.call("catalog.list", catalog=f"{HOST}/theirs@v1.0.0")


@case()
def refusals(on: Side) -> None:
    """What is no id, what cannot be fetched, and what holds no catalogue."""
    plain = on.root / "srv/plain"
    flow(plain, "plain")
    commit(plain)
    outside = on.root / "srv/outside"
    put(
        outside / "hmz.toml",
        'format = "0"\ntype = "flowverse"\nname = "o"\nflows = "../up"\n',
    )
    commit(outside)
    served(on)
    client = on.start()
    for catalog in (
        f"{HOST}/plain",
        f"{HOST}/outside",
        f"{HOST}/nowhere",
        f"{HOST}/plain@v9",
        "nope",
        "",
        "./srv/plain",
        str(plain),
        "@theirs",
        f"git+https://{HOST}/plain",
        f"{HOST}/plain:main",
    ):
        client.call("catalog.list", catalog=catalog)
    # The public one, which is nowhere here.
    client.call("catalog.list")
