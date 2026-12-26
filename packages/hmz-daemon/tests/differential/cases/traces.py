"""`runs.trace` to `runs.span`: what an epic is traced and drawn as."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import case

if TYPE_CHECKING:
    from sides import Side

EPIC = "20260101T000000.000000Z-abcdef"
#: 2026-01-01T00:00:00Z.
T0 = 1_767_225_600.0


def _lines(at: Path, *rows: dict[str, Any]) -> None:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("".join(json.dumps(one) + "\n" for one in rows))


def _epic(on: Side, *events: dict[str, Any]) -> Path:
    """Writes an epic of ten minutes, with the programs it ran and where its flow was."""
    epic = on.data / "hmz/epics/-somewhere" / EPIC
    agent = {"agent": "coder", "backend": "claude", "model": "opus", "effort": "auto"}
    began = {
        "event": "began",
        "at": "2026-01-01T00:00:00+00:00",
        "flow": "ship",
        "kind": "flow",
    }
    began |= {"task": "do it", "workspace": str(on.project)}
    began |= {"agents": [agent | {"provider": "local", "name": "ada"}]}
    ended = {"event": "ended", "at": "2026-01-01T00:10:00+00:00", "how": "done"}
    _lines(epic / "epic.jsonl", began, *events, ended)
    make = {
        "event": "ran",
        "pid": 7,
        "ppid": 1,
        "name": "make",
        "argv": ["make", "-j", "a b"],
    }
    make |= {"began": T0 + 21, "seen": T0 + 21.02, "ended": T0 + 21.02}
    left = {"event": "left", "ended": T0 + 60}
    first, last = [[7, T0 + 21, T0 + 21, 0.0]], [[7, T0 + 21, T0 + 60, 1.5]]
    cc = make | {"pid": 8, "ppid": 7, "name": "cc", "argv": ["/usr/bin/cc", "é.c"]}
    _lines(
        epic / "profile.jsonl",
        make | {"threads": first},
        cc | {"threads": []},
        cc | left | {"threads": []},
        make | left | {"threads": last},
    )
    stacks = (
        ["main flow.py:3"],
        ["main flow.py:3", "step flow.py:9"],
        ["main flow.py:5"],
    )
    _lines(
        epic / "flow-profile.jsonl",
        *({"t": T0 + n, "dt": 1.0, "stack": stack} for n, stack in enumerate(stacks)),
    )
    return epic


def _asks(on: Side) -> None:
    client = on.start()
    client.call("runs.trace", name=EPIC)
    line = client.call("runs.timeline", name=EPIC)
    # Past the last of them too, and one of a timeline never laid out.
    for span in range(12):
        client.call("runs.span", name=EPIC, id=span, layout=line["layout"])
    client.call("runs.span", name=EPIC, id=0, layout="0" * 16)
    windows: tuple[dict[str, Any], ...] = (
        {"keep": False},
        {"start": "2026-01-01T00:00:30Z", "keep": False},
        {"end": "2026-01-01T00:00:02Z", "keep": False},
        {"start": "Jan 1 2026 00:00:30 UTC", "keep": False},
        {"start": "1 janvier 2026 00:00:30 EST", "keep": False},
        {"start": "2026-01-01 00:00:30 -0130", "keep": False},
        {"start": "01/02/2026", "end": "two weeks ago", "keep": False},
        {},
    )
    for window in windows:
        traced = client.call("runs.traced", name=EPIC, **window)
        # How a handle is spelled is each daemon's own.
        asked = on.kept[-1]["result"]
        on.kept[-1]["result"] = {**asked, "handle": "<handle>"}
        read = client.call(
            "files.read", handle=traced["handle"], offset=0, length=1 << 20
        )
        on.kept.pop()
        if traced["at"]:
            # As the umask has it, which is not this repository's to say.
            Path(traced["at"]).chmod(0o600)
        on.says("trace", base64.b64decode(read["data"]).decode())
    for said in ("gibberish", "2026-02-30", "last monday", "'); 1/0 #"):
        client.call("runs.traced", name=EPIC, start=said)
    for method in ("runs.trace", "runs.traced", "runs.timeline"):
        client.call(method, name="nothing-of-the-kind")


@case()
def programs(on: Side) -> None:
    _epic(on)
    _asks(on)


@case(drives=True)
def sessions(on: Side) -> None:
    opened = {"event": "opened", "at": "2026-01-01T00:00:01+00:00", "agent": "ada"}
    opened |= {
        "backend": "claude",
        "provider": "local",
        "session": "one",
        "name": "ada-one",
    }
    epic = _epic(on, opened | {"where": "sessions/claude"})
    usage = {"input_tokens": 7, "output_tokens": 3}
    tool = {
        "type": "tool_use",
        "id": "t1",
        "name": "Bash",
        "input": {"command": "make"},
    }
    result = {"type": "tool_result", "tool_use_id": "t1", "content": "built"}
    said = [{"type": "text", "text": "Building."}, tool]
    message = {
        "role": "assistant",
        "id": "m1",
        "model": "opus",
        "content": said,
        "usage": usage,
    }
    _lines(
        epic / "sessions/claude/projects/-p/one.jsonl",
        {
            "type": "user",
            "sessionId": "one",
            "cwd": str(on.project),
            "timestamp": "2026-01-01T00:00:10.000Z",
            "message": {"role": "user", "content": "do it"},
        },
        {
            "type": "assistant",
            "sessionId": "one",
            "requestId": "r1",
            "timestamp": "2026-01-01T00:00:20.000Z",
            "message": message,
        },
        {
            "type": "user",
            "sessionId": "one",
            "timestamp": "2026-01-01T00:01:20.000Z",
            "message": {"role": "user", "content": [result]},
        },
    )
    _asks(on)
