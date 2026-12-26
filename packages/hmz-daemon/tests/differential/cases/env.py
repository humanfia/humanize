"""`env.*` and `hosts.env.*`: what is done in the environments a run holds."""

from __future__ import annotations

import base64
import subprocess
from typing import TYPE_CHECKING, Any

from sides import Session, protocol

from . import case
from .chat import AGENT, listens, standin

if TYPE_CHECKING:
    from sides import Side


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


@case()
def with_no_run(on: Side) -> None:
    client = on.start()
    where = str(on.project)
    asked = {
        "list": {},
        "read": {"env": "a", "path": "b"},
        "write": {"env": "a", "path": "b", "text": "c"},
        "exec": {"env": "a", "argv": ["touch", "ran"]},
        "grep": {"env": "a", "pattern": "b"},
    }
    for name, said in asked.items():
        client.call(f"hosts.env.{name}", workspace=where, **said)
        client.call(f"hosts.env.{name}", workspace=where, slot="nope", **said)
    client.call("hosts.env.list", workspace="here")
    client.call("hosts.env.list", workspace=f"{where}/gone")
    client.call("hosts.env.exec", workspace=where, env="a")
    client.call("env.list", sub="s9", env="a", path=".")
    sub = client.call("epic.attach", workspace=where)["sub"]
    client.call("env.list", sub=sub, env="1:local", path=".")
    client.call("env.read", sub=sub, env="1:local")
    client.call("env.git.stage", sub=sub, env="1:local", paths="a")
    client.call("env.term.open", sub=sub, env="1:local", cols=80, rows=24)
    client.call("env.term.input", sub=sub, term="t1", data="")
    client.call("hosts.env.list", workspace=where)
    on.says("left", sorted(one.name for one in on.project.iterdir()))


@case(drives=True)
def of_a_chat(on: Side) -> None:
    on.program("claude", standin())
    for args in (
        ["init", "-q", "-b", "main"],
        ["config", "user.name", "Ada"],
        ["config", "user.email", "ada@example.com"],
    ):
        subprocess.run(["git", *args], cwd=on.project, env=on.env, check=True)
    (on.project / "src").mkdir()
    (on.project / "src/a.py").write_text("print('Needle')\n")
    client = on.start()
    where = str(on.project)
    slot = client.call("chat.start", workspace=where, agent=AGENT, task="one")["slot"]
    # Another waits for its first turn to end, so that all of it is replayed to this one.
    other = Session(on.runtime / "hmz/daemon.sock", "other", [])
    other.call(
        "session.hello", protocol=protocol(), client={"name": "o", "kind": "cli"}
    )
    other.call("epic.attach", workspace=where, slot=slot)
    other.until(listens)
    other.close()
    sub = client.call("epic.attach", workspace=where, slot=slot)["sub"]
    envs: list[dict[str, Any]] = []

    def is_live(one: dict[str, Any]) -> bool:
        envs.extend(one.get("envs", ()) if one["type"] == "envs" else ())
        return one["type"] == "live"

    client.until(is_live)
    held = {"sub": sub, "env": envs[-1]["id"]}
    for one in client.call("env.list", **held, path=".")["entries"]:
        if one["kind"] == "dir":
            # The file system's to say.
            one["size"] = "<size>"
    client.call("env.read", **held, path="src/a.py")
    client.call("env.write", **held, path="b", data=b64("new\n"), if_match="")
    client.call("env.write", **held, path="b", data=b64("newer\n"), if_match="")
    client.call("env.find", **held)
    client.call("env.search", **held, query="needle")
    client.call("env.git.stage", **held, paths=["src", "b"])
    client.call("env.git.status", **held)
    client.call("env.git.commit", **held, message="first")
    client.call("env.git.log", **held)
    client.call("env.git.diff", **held, path="b", staged=True)
    client.call("env.git.discard", **held, paths=["nope"])
    client.call("env.git.snapshots", **held)
    client.call("env.remove", **held, path="b")
    client.call("env.stat", **held, path="b")
    client.call("env.term.list", **held)
    outside = {"workspace": where, "slot": slot}
    client.call("hosts.env.list", **outside)
    named = {**outside, "env": "workspace"}
    client.call("hosts.env.read", **named, path="src/a.py")
    client.call("hosts.env.read", **named, path="../home")
    client.call("hosts.env.exec", **named, argv=["sh", "-c", "echo out; exit 3"])
    client.call("hosts.env.grep", **named, pattern="N.*e", path="src")
    client.call("chat.say", workspace=where, slot=slot, text="")
    client.until(lambda one: one["type"] == "ended")
