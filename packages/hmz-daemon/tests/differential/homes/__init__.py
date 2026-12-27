"""Whole homes, each as an earlier hmz left it when it was killed, laid out where a case runs.

`<version>.tar.xz` was made by :mod:`homes.make`, by the code of that version, at a path, on a
machine and by a user that are nobody's. Laid out, it is the home of whoever runs this: the path
is that of the case, wherever a file or a name of one says it, and so is what is named after a
digest of it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

from cases.flowverses import commit
from sides import ORACLE, PYTHON

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sides import Side

__all__ = [
    "AT", "ECHO", "HERE", "HOST", "MACHINE", "SOCKETS", "VERSIONS", "flat", "lays", "machine",
    "moves", "things",
]  # fmt: skip

HERE = Path(__file__).parent
VERSIONS = tuple(
    sorted(one.name.removesuffix(".tar.xz") for one in HERE.glob("*.tar.xz"))
)
#: Where each was made, as long as the path of a case's own home; on which machine, by its name
#: and its id.
AT = "/srv/somebody/home-of-an-older1"
HOST = "their-machine"
MACHINE = "0123456789abcdef0123456789abcdef"
#: The file that names its sockets, which no archive holds.
SOCKETS = "sockets"
#: The CLI the harness driver drives: a prompt on stdin, one line of JSON out.
ECHO = """\
import json, sys
words = sys.argv[1:]
if "--list-models" in words:
    print("echo-small\\necho-large")
    sys.exit(0)
said = sys.stdin.read()
session = words[words.index("--resume") + 1] if "--resume" in words else "echo-0001"
print(json.dumps({"session": session, "answer": said.strip(), "tokens": 3}))
"""


def flat(path: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "-", path)


def machine() -> str:
    """What this machine is called where homes are shared, as every hmz finds it."""
    if sys.platform == "linux":
        try:
            if said := Path("/etc/machine-id").read_text().strip():
                return said
        except OSError:
            pass
    elif sys.platform == "darwin":
        ran = subprocess.run(
            ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        if found := re.search(r'"IOPlatformUUID" = "([^"]+)"', ran.stdout):
            return found[1]
    return socket.gethostname().split(".")[0]


def things(root: Path) -> Iterator[Path]:
    """Everything under a directory, each directory before what is in it."""
    for above, inner, files in os.walk(root):
        inner.sort()
        for one in sorted([*inner, *files]):
            yield Path(above, one)


def _backed(at: Path) -> bool:
    """Whether something is within the clone of a backup repository."""
    return "/hmz/backup/" in str(at)


def moves(root: Path, *said: tuple[str, str]) -> None:
    """Says one thing for another in every file under a directory, and in their names."""
    changes = [(one.encode(), other.encode()) for one, other in said]
    for at in things(root):
        # A git object is what it is named after; the names in one are of where it was made.
        if at.is_symlink() or not at.is_file() or "objects" in at.parts:
            continue
        # Nor is what a repository tracks to be other than it is there.
        if _backed(at) and at.name != "config":
            continue
        before = text = at.read_bytes()
        for one, other in changes:
            text = text.replace(one, other)
        if text != before:
            was = at.stat()
            at.chmod(0o600)
            at.write_bytes(text)
            at.chmod(was.st_mode & 0o7777)
            os.utime(at, ns=(was.st_atime_ns, was.st_mtime_ns))
    for at in reversed(list(things(root))):
        if _backed(at):
            continue
        name = at.name
        for one, other in said:
            name = name.replace(one, other)
        if name != at.name:
            at.rename(at.with_name(name))


def lays(on: Side, version: str) -> None:
    """Lays a home out in the place of the empty one a case is given."""
    with tarfile.open(HERE / f"{version}.tar.xz") as held:
        held.extractall(on.root, filter="tar")
    # Left today, however old the archive is: a list of prices is fetched anew after a day.
    (on.runtime / "hmz/prices.json").touch()
    root = str(on.root)
    moves(on.root, (AT, root), (flat(AT), flat(root)), (MACHINE, machine()))
    moves(on.root, *_heirs(on))
    _digests(on, root)
    _gone(on)
    # What git writes down of who fetched is of nobody of this machine.
    with on.gits.open("a") as gits:
        gits.write("[user]\n\tname = A Person\n\temail = person@example.com\n")
    # One of its refs is to where the other flowverse is now.
    commit(on.root / "srv/more")
    for name in (on.root / SOCKETS).read_text().splitlines():
        # One that nothing listens at any more.
        with socket.socket(socket.AF_UNIX) as left:
            left.bind(str(on.root / name))
    (on.root / SOCKETS).unlink()
    on.had = {at: at.read_bytes() for at in things(on.root) if at.is_file()}


def _heirs(on: Side) -> list[tuple[str, str]]:
    """The names its agents were given, each with one that no hmz gives.

    There are few of them, so an agent of now would be called as one of these every so often.
    """
    names = set()
    for at in on.data.glob("hmz/*/*/*/*.jsonl"):
        if at.stem in {"chat", "epic"}:
            for said in re.findall(r'"agents": (\[.*?\])', at.read_text()):
                names.update(one["name"] for one in json.loads(said) if "name" in one)
    return [(name, f"Heir{n}") for n, name in enumerate(sorted(names))]


def _gone(on: Side) -> None:
    """Has what ran be no process of this machine, and each lock be the file its record says."""
    held = [*on.data.rglob("*.jsonl"), *on.runtime.glob("hmz/*.json")]
    for at in [*held, *on.runtime.glob("hmz/hosts/*.json")]:
        before = at.read_text()
        text = re.sub(r'("pid": ?)\d+', r"\g<1>999999999", before)
        lock = at.with_name(".held")
        if lock.exists():
            ino = f'"held": {{"ino": {lock.stat().st_ino}}}'
            text = re.sub(r'"held": \{[^}]*\}', ino, text)
        if text != before:
            at.write_text(text)
    for at in on.runtime.glob("hmz-ssh-*"):
        at.rename(at.with_name(f"hmz-ssh-{os.getuid()}"))


def _digests(on: Side, root: str) -> None:
    """Names again what is named after a digest of a path."""

    def again(at: Path, digest: str) -> None:
        if at.exists() and at.name != digest:
            at.rename(at.with_name(digest))

    for at in list(on.runtime.glob("hmz/hosts/*.json")):
        of = json.loads(at.read_text())
        key = f"{of['workspace']}\0{of['slot']}".encode()
        name = hashlib.sha256(key).hexdigest()[:16]
        again(at.with_name(f"{at.name}.lock"), f"{name}.json.lock")
        again(at, f"{name}.json")
    for at in list(on.runtime.glob("hmz/pinned/*")):
        config = next(at.glob("*/.git/config")).read_text()
        url = config.partition("url = ")[2].partition("\n")[0]
        again(at, hashlib.blake2b(url.encode(), digest_size=8).hexdigest())
    for at in list(on.data.glob("hmz/flowverses/*/clones/*")):
        url = (at / ".git/config").read_text().partition("url = ")[2].partition("\n")[0]
        again(at, hashlib.blake2b(f"git+{url}".encode(), digest_size=16).hexdigest())
    for at in list((on.root / "cache/hmz").glob("*drivers/*/*")):
        # Whoever upgrades hmz goes on with the Python it runs on.
        again(at, _site(on, at.parent.name))
    for at in list((on.root / "state/hmz/envs").glob("project-*")):
        of = hashlib.blake2b(f"{root}/project".encode(), digest_size=6).hexdigest()
        moves(on.root, (at.name, f"project-{of}"))


def _site(on: Side, driver: str) -> str:
    """What the environment of a driver is called for the Python this side runs drivers on."""
    (manifest,) = on.data.glob(f"hmz/*drivers/{driver}/hmz.toml")
    needs = tomllib.loads(manifest.read_text())["dependencies"]
    asks = """import json, platform, sys
print(json.dumps({"python": "%d.%d" % sys.version_info[:2], "implementation":
sys.implementation.name, "platform": f"{sys.platform}-{platform.machine()}"}))"""
    runs = ORACLE / ".venv/bin/python" if on.side == "python" else PYTHON
    said = subprocess.run([str(runs), "-c", asks], capture_output=True, check=True)
    wanted = {**json.loads(said.stdout), "dependencies": needs}
    return hashlib.sha256(json.dumps(wanted, sort_keys=True).encode()).hexdigest()[:16]
