"""`machines.*` and `runtimes.*`: what the env drivers say of machines, through their hosts."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import case
from .drivers import NAMED

if TYPE_CHECKING:
    from sides import Side

#: An `ssh` that notes what it was started with, and answers as a machine of its own would: what
#: this one has is on no two the same.
SSH = """\
import json, os, pathlib, sys

argv = sys.argv[1:]
with (pathlib.Path(sys.argv[0]).parent.parent / "ssh.log").open("a") as log:
    log.write(json.dumps([argv, os.environ.get("SSH_ASKPASS_REQUIRE")]) + "\\n")
if "-G" in argv:
    print("hostname far.example")
    sys.exit(0)
if any("away" in one for one in argv):
    sys.exit("ssh: connect to host away port 22: Connection refused")
if any("odd" in one for one in argv):
    print("Welcome!")
    sys.exit(0)
print("Last login: today\\nhome=/home/ada\\ncpus=12\\nmemkb=1048576")
print("gpu=0, GPU-aa, 1024\\ngpu=1, GPU-bb, 2048")
"""

CONFIG = """\
Host box *.wild
  HostName box.example
Host "two words" b/x -dash
Include more
"""

SAVED = """\
[machines.ssh.lab]  # the lab
host = "lab.example"

[machines.ssh.box]
alias = "box"
"""


def ready(on: Side) -> None:
    on.program("ssh", SSH)
    on.settings(SAVED)
    (on.home / ".ssh").mkdir()
    (on.home / ".ssh/config").write_text(CONFIG)
    (on.home / ".ssh/more").write_text("Host third\n  User ada\n")
    (on.project / "own").write_text("Host mine\n")


def reached(on: Side) -> None:
    """Keeps what `ssh` was started with."""
    at = on.root / "ssh.log"
    lines = at.read_text().splitlines() if at.exists() else []
    on.says("ssh", [json.loads(one) for one in lines])


def drivers(on: Side, of: str) -> None:
    ready(on)
    client = on.start()
    client.call(f"{of}.drivers")
    client.call(f"{of}.drivers", workspace=str(on.project))


@case(drives=True, differs=NAMED)
def driven(on: Side) -> None:
    drivers(on, "machines")


@case(drives=True, differs=NAMED)
def runtimes_driven(on: Side) -> None:
    drivers(on, "runtimes")


#: Machines as somebody may set or try one.
GIVEN: tuple[dict[str, Any], ...] = (
    {"name": "lab", "config": {"host": "lab.example"}},
    {"name": "far", "config": {"host": "far.example", "port": 2222}, "workdir": "~/work"},
    {"name": "far", "config": {"host": "x"}},
    {"name": "away", "config": {"host": "away"}, "fallback": ["ssh:lab", "local"]},
    {"name": "odd", "config": {"host": "odd", "user": "ada", "options": {"Compression": "yes"}}},
    {"name": "a", "config": {"host": "x"}, "fallback": ["ssh:nowhere"]},
    {"name": "a", "config": {"host": "x"}, "fallback": ["ssh:a"]},
    {"name": "a", "config": {"host": "x"}, "workdir": "relative"},
    {"name": "a", "config": {"host": "x", "workdir": "/y"}},
    {"name": "a", "config": {"host": "x", "port": "many"}},
    {"name": "a", "config": {"nothing": 1}},
    {"name": "a", "config": {}},
    {"name": "../a", "config": {"host": "x"}},
)  # fmt: skip


def tried(on: Side, of: str, **also: Any) -> None:
    ready(on)
    client = on.start()
    where = {"driver": "ssh", "workspace": str(on.project)}
    client.call(f"{of}.check", **where, name="lab")
    client.call(f"{of}.check", **where, name="nobody")
    for said in GIVEN:
        client.call(f"{of}.check", **where, **said)
        client.call(f"{of}.set", **where, **said)
        client.call(f"{of}.set", **where, **said, **also)
    for name in ("far", "away", "odd"):
        client.call(f"{of}.check", driver="ssh", name=name)
    client.call(f"{of}.list")
    client.call(f"{of}.remove", driver="ssh", name="far")
    client.call(f"{of}.list")
    reached(on)


@case(drives=True)
def checked(on: Side) -> None:
    tried(on, "machines", replace=True, auto=True)


@case(drives=True)
def runtimes_checked(on: Side) -> None:
    tried(on, "runtimes", replace=True)


def discovers(on: Side, of: str) -> None:
    ready(on)
    client = on.start()
    where = {"workspace": str(on.project)}
    client.call(f"{of}.discover", driver="ssh")
    client.call(f"{of}.discover", driver="ssh", **where)
    for source in (str(on.project / "own"), "~/.ssh/more", "~nobody/x", "/nowhere"):
        client.call(f"{of}.discover", driver="ssh", source=source, **where)
    for driver in ("docker", "local", "nope", ""):
        client.call(f"{of}.discover", driver=driver, **where)
    reached(on)


@case(drives=True)
def discovered(on: Side) -> None:
    discovers(on, "machines")


@case(drives=True)
def runtimes_discovered(on: Side) -> None:
    discovers(on, "runtimes")
