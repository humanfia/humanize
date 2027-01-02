"""`workspaces.*` and `paths.*`: the directories there are to work in."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from . import case

if TYPE_CHECKING:
    from sides import Side


@case()
def listed(on: Side) -> None:
    """The client's own, those something was had in, and those written down."""
    places = [on.project / one for one in ("a", "b", "c")]
    for one in places:
        one.mkdir()
    (on.project / "link").symlink_to(places[1])
    folderless = on.root / "state/hmz/nofolder/tmp1"
    kept = (
        ("epics", "a1", places[0], 1, {"flow": "x"}),
        ("epics", "a2", places[0], 3, {"flow": "chat"}),
        ("epics", "f1", folderless, 9, {"flow": "x"}),
        ("epics", "n1", on.project / "gone/../gone", 2, {"flow": "x"}),
        ("chats", "b1", on.project / "link", 4, {}),
        ("chats", "h1", places[2], 5, {"ai": True}),
    )
    for group, name, workspace, day, more in kept:
        at = on.data / "hmz" / group / "-w" / name
        at.mkdir(parents=True)
        began = {
            "event": "began",
            "at": f"2026-01-0{day}T00:00:00.000Z",
            "workspace": str(workspace),
            "task": "hi",
            **more,
        }
        record = "epic.jsonl" if group == "epics" else "chat.jsonl"
        (at / record).write_text(f"not a line\n{json.dumps(began)}\n")
    empty = on.data / "hmz/chats/-w/none"
    empty.mkdir()
    (empty / "chat.jsonl").write_text("")
    on.settings(f'[workspaces."/gone"]\n[workspaces."{places[2]}"]\nflow = "x"\n')
    client = on.start()
    client.call("workspaces.list")
    client.call("workspaces.list", here=str(places[2]))
    client.call("workspaces.list", here=str(on.project / "link"))
    client.call("workspaces.add", workspace=str(on.project / "link"))
    client.call("workspaces.add", workspace=str(on.project / "none"))
    client.call("workspaces.add", workspace="a")
    client.call("workspaces.add", workspace="~", here=str(places[0]))
    client.call("workspaces.forget", workspace="/gone")
    client.call("workspaces.forget", workspace="/gone")


@case(drives=True)
def paths(on: Side) -> None:
    """Directories listed and completed, as they are typed."""
    tree = on.home / "tree"
    for one in (
        "Beta",
        "alpha",
        "ß",
        "Sr",
        "st",
        "\u0131",
        ".hidden",
        "é",
        "two words",
    ):
        (tree / one).mkdir(parents=True)
    for n in range(60):
        (tree / f"alpha/n{n:02}").mkdir()
    (on.home / "many").mkdir()
    for n in range(505):
        (on.home / f"many/{n}").touch()
    (tree / "file").touch()
    (tree / "link").symlink_to("alpha")
    (tree / "broken").symlink_to("nowhere")
    on.settings("[machines.docker.box]\n")
    client = on.start()
    for typed in (
        "", "~", "~/", "~/tr", "~/tree/", "~/tree/a", "~/tree/.", "~/tree/alpha/n", "~/none/x",
        "~/tree//a", str(tree), f"{tree}/", "/", "//", "tree/", "tree/B", "~nobody-here/",
        "~/tree/link/n0", "~/tree/file/",
    ):  # fmt: skip
        if typed not in ("/", "//"):
            client.call("paths.complete", typed=typed)
    for at in (
        "", "~", "~/tree", "tree", str(tree / "link"), "~/tree/file", "~/none", "/nowhere",
        "~/tree/../tree/./alpha/..", "~nobody-here",
    ):  # fmt: skip
        client.call("paths.list", at=at)
    client.call("paths.list", at="~/tree", files=True, hidden=True)
    client.call("paths.list", at="~/many", files=True)
    client.call("paths.list", at="~/tree", env="local")
    client.call("paths.list", at="~/tree", env="docker")
    client.call("paths.list", at="~/tree", env="docker@box")


@case(drives=True)
def unsaved(on: Side) -> None:
    """The directories of machines that are not saved, or are no machine."""
    client = on.start()
    for env in ("docker@none", "docker@", "nope", "local@one", "ssh", "ssh@none"):
        client.call("paths.list", at="~", env=env)


@case(drives=True)
def trusted(on: Side) -> None:
    """The project settings of a folder, trusted as they are and forgotten."""
    repo = on.project / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "deep").mkdir()
    client = on.start()
    client.call("folders.trust", path=str(repo / "deep"))
    hooks = {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}
    (repo / ".claude").mkdir()
    (repo / ".claude/settings.json").write_text(json.dumps({"hooks": hooks}))
    client.call("folders.trust", path=str(repo / "deep"))
    client.call("folders.trust", path=str(repo / "deep"), env="local")
    client.call("folders.trust", path=str(repo / "none"))
    client.call("folders.trust", path="repo")
    (repo / ".mcp.json").symlink_to(on.home)
    client.call("folders.trust", path=str(repo))
    client.call("folders.distrust", path=str(repo / "deep"))
    client.call("folders.distrust", path=str(repo / "gone"))
    client.call("folders.distrust", path="repo")
