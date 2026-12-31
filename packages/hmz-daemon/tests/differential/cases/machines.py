"""`machines.*`: what the env drivers say of machines, through their hosts."""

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


@case(drives=True, differs=NAMED)
def driven(on: Side) -> None:
    ready(on)
    client = on.start()
    client.call("machines.drivers")
    client.call("machines.drivers", workspace=str(on.project))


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


@case(drives=True)
def checked(on: Side) -> None:
    ready(on)
    client = on.start()
    where = {"driver": "ssh", "workspace": str(on.project)}
    client.call("machines.check", **where, name="lab")
    client.call("machines.check", **where, name="nobody")
    for said in GIVEN:
        client.call("machines.check", **where, **said)
        client.call("machines.set", **where, **said)
        client.call("machines.set", **where, **said, replace=True, auto=True)
    for name in ("far", "away", "odd"):
        client.call("machines.check", driver="ssh", name=name)
    client.call("machines.list")
    client.call("machines.remove", driver="ssh", name="far")
    client.call("machines.list")
    reached(on)


@case(drives=True)
def discovered(on: Side) -> None:
    ready(on)
    client = on.start()
    where = {"workspace": str(on.project)}
    client.call("machines.discover", driver="ssh")
    client.call("machines.discover", driver="ssh", **where)
    for source in (str(on.project / "own"), "~/.ssh/more", "~nobody/x", "/nowhere"):
        client.call("machines.discover", driver="ssh", source=source, **where)
    for driver in ("docker", "local", "nope", ""):
        client.call("machines.discover", driver=driver, **where)
    reached(on)
