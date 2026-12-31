"""A stand-in CLI of somebody's own, `plain --acp`, which lists no command and takes no effort.

It speaks the Agent Client Protocol as far as a chat and a turn of a flow need: a handshake, a
session, and a prompt answered `heard <prompt>`. Each start and each prompt it is given is
written to `plain.log` in the directory it works in, which its fence lets it write.
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING

from tests.support.homes import setting

if TYPE_CHECKING:
    from pathlib import Path

#: What names it as an agent, after a role.
PLAIN = "plain/m"

_PLAIN = r"""
import json, pathlib, sys

LOG = pathlib.Path("plain.log")


def note(**said):
    with LOG.open("a") as log:
        log.write(json.dumps(said) + "\n")


def out(**said):
    print(json.dumps({"jsonrpc": "2.0", **said}), flush=True)


note(started=sys.argv[1:])
for line in sys.stdin:
    told = json.loads(line)
    method, params = told.get("method"), told.get("params") or {}
    answer = {}
    if method == "initialize":
        answer = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True},
                  "authMethods": []}
    elif method == "session/new":
        answer = {"sessionId": "plain-1"}
    elif method == "session/prompt":
        said = "".join(one.get("text", "") for one in params["prompt"])
        note(prompt=said)
        out(method="session/update", params={"sessionId": params["sessionId"], "update": {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": "heard " + said}}})
        answer = {"stopReason": "end_turn"}
    if "id" in told:
        out(id=told["id"], result=answer)
"""


def install_plain(binaries: Path) -> None:
    """Puts it among the programs of a test, and adds it to Humanize as a person does."""
    program = binaries / "plain"
    program.write_text(f"#!{sys.executable}\n{_PLAIN}")
    program.chmod(0o755)
    setting("clis", "plain", value=["plain", "--acp"])


def plainly(workspace: Path) -> tuple[int, list[str]]:
    """How often it was started in `workspace`, and every prompt it was given, oldest first."""
    log = workspace / "plain.log"
    kept = (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )
    return (
        sum("started" in one for one in kept),
        [one["prompt"] for one in kept if "prompt" in one],
    )
