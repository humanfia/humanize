"""Epics and chats written by hand into a home, as a run writes its own."""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import random
    from pathlib import Path

    from sides import Side

__all__ = ["Record", "began", "journal", "odd"]


def began(on: Side, **said: Any) -> dict[str, Any]:
    """A run's first line, of the flow `ralph` in the case's project."""
    return {
        "event": "began", "at": "2026-01-02T00:00:00.000Z", "kind": "flow", "flow": "ralph",
        "task": "fix it\nand well", "workspace": str(on.project), "resumable": False,
        "agents": [{
            "agent": "builder", "name": "NeiKos496", "backend": "claude", "model": "m",
            "effort": "high", "provider": "work",
        }],
        "envs": ["box=local/x"], "spelling": 2, **said,
    }  # fmt: skip


class Record:
    """One epic, or chat, of a home."""

    def __init__(
        self, on: Side, name: str, *lines: Any, chat: bool = False, where: str = ""
    ) -> None:
        kept = re.sub(r"[^a-zA-Z0-9]", "-", where or str(on.project))
        self.at = on.data / "hmz" / ("chats" if chat else "epics") / kept / name
        self.at.mkdir(parents=True)
        self.own = "chat.jsonl" if chat else "epic.jsonl"
        self.says(*lines)

    def says(self, *lines: Any, record: str = "") -> None:
        """Adds lines, each a value, or a text as it is."""
        with (self.at / (record or self.own)).open("a") as held:
            for one in lines:
                held.write(one if isinstance(one, str) else json.dumps(one) + "\n")

    def holds(self, name: str, said: str | bytes) -> Path:
        at = self.at / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(said.encode() if isinstance(said, str) else said)
        return at

    def registers(self, name: str, said: bytes, record: str = "") -> str:
        """Registers a file, its bytes kept: its digest."""
        digest = hashlib.sha256(said).hexdigest()
        self.holds(f"artifacts/{digest}", said)
        self.says(
            {"event": "artifact", "name": name, "size": len(said), "digest": digest},
            record=record,
        )
        return digest


_TEXTS = [
    "", "a", "ralph", "chat", "x\ny", "  \n ", "é\u2028z", "\x1f", "0", "done", "STRASSE",
    "2026-01-02T00:00:00.000Z", "2026-02-30T00:00:00Z", "claude", "epic.x.1.jsonl", "../up",
    "a" * 300,
]  # fmt: skip
_VALUES: list[Any] = [
    None, True, False, 0, 1, -1, 7, 0.25, 1e15, -0.5, [], {}, ["a", 1, None], {"a": 1},
]  # fmt: skip
_KEYS = {
    "began": [
        "at", "kind", "flow", "ref", "task", "resumable", "envs", "used", "params", "budget",
        "picked_up", "spent_before", "spent_before_accounted", "profile_flow", "backup",
        "spelling", "ai", "agents", "held", "profile_environment",
    ],
    "ended": ["at", "how", "error"],
    "usage": ["at", "cost", "output_tokens", "seconds", "accounted_cost"],
    "opened": [
        "at", "agent", "backend", "provider", "session", "name", "parent", "where", "harness",
    ],
    "called": ["at", "flow", "task", "epic"],
    "returned": ["at", "epic", "how", "error"],
    "set": ["agents"],
    "backed": ["at", "to", "ok", "error", "why"],
    "imported": ["at", "from", "head"],
    "reopened": ["at"],
    "migrated": ["at"],
    "artifact": ["name", "size", "digest"],
    "nothing": ["at"],
}  # fmt: skip


def journal(chance: random.Random | None = None, *kept: Any) -> str:
    """What a resumable run kept: `kept` as its state, or, by chance, anything."""
    said: list[Any] = [
        {"t": "journal", "v": 1},
        {"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0, "ref": "ralph"},
        *(
            {"t": "set", "id": 1, "key": f"k{n}", "value": one}
            for n, one in enumerate(kept)
        ),
    ]
    if chance is not None:
        for _ in range(chance.randint(0, 4)):
            kind = chance.choice(
                ["set", "set", "del", "call", "end", "session", "tmp", "no"]
            )
            one = {
                "t": kind,
                "id": chance.choice([1, 1, 1, 2, "1"]),
                "ok": chance.choice([True, 1]),
            }
            one |= {"key": f"k{chance.randint(0, 2)}", "value": chance.choice(_VALUES)}
            if kind == "call":
                one |= {
                    "id": 2,
                    "parent": 1,
                    "digest": "d",
                    "seq": chance.randint(0, 1),
                }
            said.append(one)
        del said[: chance.choice([0, 0, 0, 0, 0, 1, 2])]
    text = "".join(json.dumps(one) + "\n" for one in said)
    return text[: -3 if chance is not None and chance.random() < 0.05 else None]


def odd(on: Side, chance: random.Random, name: str, names: list[str]) -> Record:
    """An epic of random lines, most of them what a run writes, and some what none does."""

    def value(key: str) -> Any:
        if key == "at":
            at = (
                f"2026-01-{chance.randint(1, 28):02}T0{chance.randint(0, 9)}:00:00.000Z"
            )
            return at if chance.random() < 0.9 else chance.choice(_TEXTS)
        if chance.random() < 0.15:
            return chance.choice(_VALUES)
        if key in ("cost", "seconds", "spent_before", "accounted_cost"):
            return round(chance.random() * 10 ** chance.randint(-4, 6), 4)
        if key in ("output_tokens", "size"):
            return chance.randint(0, 10 ** chance.randint(1, 9))
        if key in ("resumable", "ok", "profile_flow", "profile_environment"):
            return chance.random() < 0.5
        if key == "ai":
            return chance.random() < 0.1
        if key == "picked_up":
            return chance.choice(["", "", *names[-3:]])
        if key == "how":
            return chance.choice(["done", "failed", "stopped"])
        if key == "kind":
            return chance.choice(["flow", "flow", "flow", "chat"])
        if key == "epic":
            return f"epic.{chance.randint(1, 3)}.jsonl"
        if key == "spelling":
            return chance.choice([1, 2, 2])
        if key == "digest":
            return hashlib.sha256(chance.randbytes(1)).hexdigest()
        if key in ("envs", "used", "backup"):
            return [
                chance.choice(["a", "box=local/x", "b=ssh@lab/y", 3]) for _ in range(2)
            ]
        if key == "agents":
            keys = ("agent", "name", "backend", "model", "effort", "provider")
            count = chance.randint(0, 2)
            return [
                {one: chance.choice(_TEXTS) for one in keys if chance.random() < 0.9}
                for _ in range(count)
            ]
        if key in ("params", "budget"):
            return {"cost": chance.choice(_VALUES), "k": chance.choice(_TEXTS)}
        return chance.choice(_TEXTS)

    def line(event: str) -> dict[str, Any]:
        held = [one for one in _KEYS[event] if chance.random() < 0.8]
        return {"event": event} | {one: value(one) for one in held}

    first = began(on) | {
        one: value(one) for one in _KEYS["began"] if chance.random() < 0.3
    }
    if chance.random() < 0.05:
        first["workspace"] = chance.choice([None, "", str(on.root / "elsewhere")])
    made = Record(on, name, first)
    events = [one for one in _KEYS if one != "began"]
    for record in ("", *(f"epic.{n}.jsonl" for n in (1, 2, 3))):
        if record and chance.random() < 0.6:
            continue
        if record:
            made.says(line("began"), record=record)
        for _ in range(chance.randint(0, 6)):
            made.says(line(chance.choice(events)), record=record)
        if not record and chance.random() < 0.6:
            made.says(line("ended"))
        broken = chance.random()
        if broken < 0.04:
            made.says('{"event": "usage", "co', record=record)
        elif broken < 0.07:
            made.says(
                chance.choice(["no\n", "[]\n", "\n\n", "NaN\n", "\x00\n"]),
                record=record,
            )
    if chance.random() < 0.6:
        made.holds("resume.jsonl", journal(chance))
    if chance.random() < 0.1:
        made.holds(".taken", chance.choice(["", "x\n", "\n"]))
    return made
