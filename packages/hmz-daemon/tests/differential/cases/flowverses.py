"""`flowverses.*`: what is fetched, listed, installed, updated and removed.

Every repository is one of this machine's own.
"""

from __future__ import annotations

import io
import subprocess
import tarfile
from typing import TYPE_CHECKING

from . import UNREAD, Meant, case, puts

if TYPE_CHECKING:
    from pathlib import Path

    from sides import Side

#: A role type, up to what it sets.
ROLE = "from hmz.flows import Agent\n\n\nclass A(Agent):\n"


def git(at: Path, *words: str) -> None:
    alone = {"PATH": "/usr/bin:/bin", "HOME": str(at), "GIT_CONFIG_SYSTEM": "/dev/null"}
    when = dict.fromkeys(
        ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"), "2026-01-01T00:00:00Z"
    )
    said = ["git", "-c", "user.name=t", "-c", "user.email=t@t.test", *words]
    subprocess.run(said, cwd=at, env=alone | when, check=True, capture_output=True)


def commit(at: Path, *tags: str) -> None:
    if not (at / ".git").exists():
        git(at, "init", "--quiet", "--initial-branch=main")
    git(at, "add", "--all")
    git(at, "commit", "--quiet", "--allow-empty", "-m", "x")
    for one in tags:
        git(at, "tag", one)


def put(at: Path, text: str) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text)
    # One left where it is compared has the same mode whoever runs this.
    at.chmod(0o644)


def flow(at: Path, flow_id: str, *entries: str) -> None:
    said = f'format = "0"\ntype = "flow"\nid = "{flow_id}"\nname = "The {flow_id}"\n'
    said += f'description = "About {flow_id}"\n'
    for one in entries or ("main",):
        said += f'[entries.{one}]\nfunction = "__init__:{one}"\nname = "{one}"\n'
    put(at / "hmz.toml", said)
    put(at / "__init__.py", "def main(): ...\n")


def ref(at: Path, url: str, of: str = "flow") -> None:
    said = f'format = "0"\ntype = "ref"\n\n[ref]\nof = "{of}"\nurl = "{url}"\n'
    put(at / "hmz.toml", said)


def verse(at: Path, flows: str = "flows") -> Path:
    said = f'format = "0"\ntype = "flowverse"\nname = "Theirs"\nflows = "{flows}"\n'
    put(at / "hmz.toml", said)
    return at / flows


@case()
def life(on: Side) -> None:
    """One added, listed, fetched again, edited and removed."""
    theirs = on.root / "srv/theirs"
    flows = verse(theirs)
    flow(flows / "inner", "inner", "one", "two")
    flow(flows / "deep/er", "deeper")
    commit(theirs)
    url = f"git+file://{theirs}"
    client = on.start()
    client.call("flowverses.list")
    client.call("flowverses.add", url=url)
    client.call("flowverses.add", url=url)
    client.call("flowverses.add", url=f"{url}@main", name="again")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/inner")
    client.call("flowverses.install", flow="@theirs/inner", version="v9")
    kept = on.data / "hmz/flowverses/theirs"
    clone = next(one for one in kept.iterdir() if one.name != "installed")
    put(clone / "hmz.toml", "written over")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.uninstall", flow="@theirs/inner")
    client.call("flowverses.uninstall", flow="@theirs/inner")
    client.call("flowverses.install", flow="@theirs/deeper")
    client.call("flowverses.remove", name="theirs")
    client.call("flowverses.remove", name="theirs")
    client.call("flowverses.remove", name="again")
    client.call("flowverses.list")


def unlisted(call: int, name: str) -> dict[str, Meant]:
    """That a flow behind a ref nobody can read is refused with why, as the listing says it."""
    at = f"<root>/srv/{name}"
    why = (
        f": the tags of file://{at}: fatal: '{at}' does not appear to be a git repository\n"
        "fatal: Could not read from remote repository.\n\n"
        "Please make sure you have the correct access rights\nand the repository exists."
    )
    return {
        f"/calls/{call}/error/message": (
            "why a ref is not listed is said where what it names is asked for",
            puts((r"$", why)),
        )
    }


@case(differs=UNREAD | unlisted(14, "other"))
def versions(on: Side) -> None:
    """Refs ahead of the flows they name: their tags, the default, a switch and an update."""
    held = on.root / "srv/flows"
    for tag in ("v1.0.0", "v1.1.0", "x-v1.5.0", "y-v9.0.0", "v2.0.0-rc.1", "other"):
        flow(held / "x", "x", "one", "two")
        put(held / "x/version", tag)
        commit(held, tag)
    git(held, "tag", "-a", "v0.9.0", "-m", "x")
    there = on.root / "theirs"
    flows = verse(there)
    url = f"git+file://{held}"
    ref(flows / "x", f"{url}#x")
    ref(flows / "pinned/x2", f"{url}@v1.0.0#y")
    ref(flows / "z", "https://x.test/z.tar.gz")
    ref(flows / "driver", f"{url}#d", of="env-driver")
    client = on.start()
    client.call("flowverses.add", url=str(there))
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/x")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/x", version="v1.0.0")
    client.call("flowverses.install", flow="@theirs/y")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/x", version="v2.0.0-rc.1")
    client.call("flowverses.install", flow="@theirs/x", version="other")
    client.call("flowverses.install", flow="@theirs/x", version="nope")
    put(held / "x/version", "v1.6.0")
    commit(held, "v1.6.0")
    client.call("flowverses.install", flow="@theirs/x")
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.install", flow="@theirs/x")
    ref(flows / "x", f"git+file://{on.root}/srv/other#x")
    client.call("flowverses.install", flow="@theirs/x")


@case(differs=UNREAD | unlisted(3, "gone"))
def unreachable(on: Side) -> None:
    """A repository of a ref that is not there: said in each listing until the next fetch."""
    flows = verse(on.root / "theirs")
    ref(flows / "gone", f"git+file://{on.root}/srv/gone")
    client = on.start()
    client.call("flowverses.add", url=str(on.root / "theirs"))
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/gone")
    flow(on.root / "srv/gone", "gone")
    commit(on.root / "srv/gone", "v1.0.0")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.fetch", name="theirs")
    client.call("flowverses.get", name="theirs")
    client.call("flowverses.install", flow="@theirs/gone")


@case()
def refusals(on: Side) -> None:
    theirs = on.root / "srv/flow"
    flow(theirs, "flow")
    commit(theirs)
    client = on.start()
    for url, name in (
        ("", ""),
        ("ftp://x.test/v", ""),
        ("owner/repo", ""),
        ("https://x.test/v.rar", ""),
        ("git+file:///srv/x", "official"),
        ("git+file:///srv/x", "local"),
        ("git+file:///srv/x", "../up"),
        ("git+file:///srv/x", "no name"),
        (f"git+file://{theirs}", ""),
        (f"git+file://{theirs}#sub", ""),
        (f"git+file://{theirs}#../up", ""),
        (str(on.root / "nowhere"), ""),
    ):
        client.call("flowverses.add", url=url, name=name)
    for name in ("official", "local", "user", "none"):
        client.call("flowverses.get", name=name)
        client.call("flowverses.remove", name=name)
    for name in ("local", "user", "none"):
        client.call("flowverses.fetch", name=name)
    for name in ("x", "@local/x", "@none/x", "@", "@x", "../x", "a/b", "X"):
        client.call("flowverses.install", flow=name)
        client.call("flowverses.uninstall", flow=name)
    client.call("flowverses.list", workspace="not/whole")
    client.call("flowverses.list", workspace=str(on.root / "gone"))


@case()
def workspaces(on: Side) -> None:
    """Refs to flowverses by hand, a workspace's own, and those passed over."""
    there = on.root / "there"
    flow(verse(there, ".") / "a", "a")
    mine, local = on.data / "hmz/flows", on.project / ".hmz/flows"
    for at in (mine / "deep/alpha", local / "near", local / "alpha", mine / "official"):
        ref(at, str(there), of="flowverse")
    ref(mine / "no name", str(there), of="flowverse")
    ref(mine / "bad", "git+file:///x#../y", of="flowverse")
    flow(mine / "own", "own")
    flow(mine / "own2", "own")
    flow(local / "ours", "ours")
    put(local / "wrong/hmz.toml", 'type = "nope"\n')
    client = on.start()
    where = {"workspace": str(on.project)}
    client.call("flowverses.list")
    client.call("flowverses.list", **where)
    for name in ("alpha", "near", "local", "user"):
        client.call("flowverses.get", name=name)
        client.call("flowverses.get", name=name, **where)
    client.call("flowverses.install", flow="@near/a", **where)
    client.call("flowverses.list")
    client.call("flowverses.remove", name="near", **where)
    client.call("flowverses.list", **where)


@case()
def archives(on: Side) -> None:
    """A flowverse in an archive, with one of a flow in it."""
    inside = on.root / "inside"
    flow(inside / "x", "x")
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as tar:
        tar.add(inside / "x", "top")
    flows = verse(on.root / "whole", "flows")
    flows.mkdir()
    (flows / "x.tar.gz").write_bytes(held.getvalue())
    flow(flows / "y", "y")
    with tarfile.open(on.root / "packed.tar", "w") as tar:
        tar.add(on.root / "whole", "top")
    client = on.start()
    client.call("flowverses.add", url=str(on.root / "packed.tar"))
    client.call("flowverses.get", name="packed")
    client.call("flowverses.install", flow="@packed/x")
    client.call("flowverses.install", flow="@packed/y")
    client.call("flowverses.list")


@case()
def skills(on: Side) -> None:
    """What an install brings of the skills a flow's roles name."""
    theirs = on.root / "srv/acme/skills"
    for name in ("x", "y"):
        put(theirs / f"skills/{name}/SKILL.md", f"# {name}\n")
    commit(theirs)
    flows = verse(on.root / "theirs")
    flow(flows / "a", "a")
    url = f"file://{theirs}"
    said = f"{ROLE}    skills = ('own', '{url}#x')\n"
    put(flows / "a/roles.py", said)
    put(flows / "a/skills/own/SKILL.md", "# own\n")
    flow(flows / "b", "b")
    put(flows / "b/roles.py", f"{ROLE}    skills = ('{url}#z',)\n")
    client = on.start()
    client.call("flowverses.add", url=str(on.root / "theirs"))
    client.call("flowverses.install", flow="@theirs/a")
    client.call("flowverses.install", flow="@theirs/b")
    client.call("flowverses.list")
