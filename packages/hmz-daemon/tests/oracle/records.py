"""What the Python daemon makes of records, for `tests/records_oracle.rs` to hold Rust to.

Run by the oracle's own Python, with a home of its own:

    records.py read ROOT               every reading of the records under ROOT
    records.py made ROOT SEED COUNT    random records, put under ROOT and read
    records.py writes ROOT SEED COUNT  random runs, written by the Python daemon under ROOT
    records.py wrote ROOT SEED COUNT   the same, and read once it has let go of them

Each prints one JSON object. ROOT holds `data/hmz`, `config/hmz` and `work/<n>`, and stands in
what is printed as `$ROOT`. A file's bytes are printed as text, a character a byte.
`golden/records.json` is `made` of seed 1 and 16 workspaces, and `golden/runs.json` is `writes`
of the same.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import random
import subprocess
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from hmz.daemon._internal.model import Refused
from hmz.daemon._internal.model.budget import Counting
from hmz.daemon._internal.model.epics import Drove, found
from hmz.runtime import epic as kept

#: What the records of 0.2 and earlier say otherwise is read no more: a chat kept as an epic is an
#: epic as any other, and an environment is as it is written, whatever `spelling` says.
kept.kind_of = lambda began: "flow"  # noqa: ARG005 -- what it is asked with
kept.chat_began = lambda began: False  # noqa: ARG005 -- the same
kept._respelled = str  # noqa: SLF001 -- its own way to the machines there were

Files = dict[str, str]


def plain(said: Any) -> Any:
    """A value as JSON that any reader takes."""
    if isinstance(said, float) and not math.isfinite(said):
        return "NaN" if math.isnan(said) else "Infinity" if said > 0 else "-Infinity"
    if isinstance(said, str):
        # Half a pair is text to Python alone.
        return "".join("\ufffd" if "\ud800" <= one < "\ue000" else one for one in said)
    if isinstance(said, dict):
        return {plain(str(key)): plain(one) for key, one in said.items()}
    if isinstance(said, list | tuple):
        return [plain(one) for one in said]
    return said


def session(one: Any) -> dict[str, Any]:
    return one._asdict()


def called(one: Any) -> dict[str, Any]:
    return {**one._asdict(), "calls": [called(under) for under in one.calls]}


def ran(one: Any) -> Any:
    if one is None:
        return None
    return {
        **one._asdict(),
        "at": one.name,
        "agents": [each._asdict() for each in one.agents],
        "sessions": [session(each) for each in one.sessions],
        "called": [called(each) for each in one.called],
    }


def tried(asked: Any) -> Any:
    """What a call answers, or what it raises, by kind and in words."""
    try:
        return asked()
    except kept.Unsaved as why:
        return {"unsaved": str(why)}
    except kept.Unreadable as why:
        return {"unreadable": str(why)}
    except kept.Uncarried as why:
        return {"uncarried": str(why)}
    except OSError as why:
        return {"error": why.strerror or str(why)}
    except ValueError as why:
        return {"error": str(why)}


def spent(one: Any) -> Any:
    return None if one is None else [one.cost, one.counting is Counting.EXACT]


def held(root: Path) -> list[Path]:
    return sorted(root.glob("data/hmz/*/*/*/.going"))


def readings(root: Path) -> dict[str, str]:
    """Every reading of every record under a root, each as the JSON of it."""
    said: dict[str, Any] = {}
    runs: list[Any] = []
    flows = ("local:f", "f", "g")
    with ExitStack() as going:
        for one in held(root):
            lock = going.enter_context((one.parent / ".held").open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX)
        for at in sorted(root.glob("data/hmz/*/*/*")):
            if at.name.startswith(".") or not at.is_dir():
                continue
            of = f"{at.parent.parent.name}/{at.parent.name}/{at.name}"
            lenient = kept.read(at)
            live = kept.liveness(at)
            if lenient is not None:
                runs.append(lenient)
                went = kept.ending(lenient, going=kept.going(at))
                said[f"{of} found"] = [
                    went,
                    *(
                        found(lenient, went, how=how, flow=flow, text=text)
                        for how, flow, text in (
                            ("done", "", ""),
                            ("", "chat", ""),
                            ("", "f", ""),
                            ("", "", "STRASSE"),
                        )
                    ),
                ]
            said[f"{of} read"] = tried(lambda at=at: ran(kept.read(at, strict=True)))
            said[f"{of} read some"] = ran(lenient)
            said[f"{of} liveness"] = str(live)
            said[f"{of} tree"] = [called(one) for one in kept.tree(at)]
            said[f"{of} records"] = [one.name for one in kept.records(at)]
            said[f"{of} historical"] = kept.historical(at)
            said[f"{of} chatted"] = kept.chatted(at)
            for flow in ("", *flows):
                said[f"{of} state {flow}"] = tried(
                    lambda at=at, flow=flow: kept.state(at, flow, strict=True)
                )
                said[f"{of} state some {flow}"] = kept.state(at, flow)
            if at.parent.parent.name == "chats":
                continue
            here = root / "work" / at.parent.name.rpartition("-")[2]
            said[f"{of} line"] = [one.name for one in kept.line(at)]
            said[f"{of} outlay"] = spent(kept.outlay(at))
            said[f"{of} certified"] = kept.certified(at)
            said[f"{of} foreign"] = kept.foreign(at)
            said[f"{of} checked"] = tried(
                lambda at=at: kept.checked(at).decode("latin-1")
            )
            said[f"{of} checked here"] = tried(
                lambda at=at, here=here: kept.checked(
                    at, here, ("local:f", "f"), named=False
                ).decode("latin-1")
            )
            said[f"{of} predecessor"] = tried(
                lambda at=at: (
                    None
                    if (one := kept.predecessor(at, at.parent)) is None
                    else one.name
                )
            )
        for here in sorted((root / "work").iterdir()):
            of = here.name
            said[f"{of} epics"] = [one.name for one in kept.epics(here)]
            said[f"{of} chats"] = [one.name for one in kept.chats(here)]
            for flow in flows:
                said[f"{of} newest {flow}"] = [
                    one.name for one in kept.newest(flow, here)
                ]
                one = kept.resumed(flow, here)
                said[f"{of} resumed {flow}"] = None if one is None else one.name
            made, unread = kept.attempted("attempt-1", here)
            said[f"{of} attempted"] = [[one.name for one, _ in made], unread]
        now = datetime(2026, 11, 20, 12, tzinfo=UTC)
        for days in (1, 7, 400):
            said[f"spending {days}"] = kept.spending(runs, days, now=now)

    def rootless(text: str) -> str:
        return text.replace(str(root), "$ROOT").replace(flat(root), "-ROOT")

    return {
        rootless(key): rootless(json.dumps(plain(one))) for key, one in said.items()
    }


def flat(root: Path | str) -> str:
    """A path as the directory of the records of a workspace there is named."""
    return "".join(one if one.isascii() and one.isalnum() else "-" for one in str(root))


# ---------------------------------------------------------------------- random records


class Making:
    """Random records, more of them odd than any Humanize wrote."""

    def __init__(self, seed: int) -> None:
        self.of = random.Random(seed)  # noqa: S311 -- records, not secrets
        self.moment = 0

    def one(self, *these: Any) -> Any:
        return self.of.choice(these)

    def often(self, chance: float) -> bool:
        return self.of.random() < chance

    def at(self) -> str:
        self.moment += self.of.randrange(1, 90_000_000)
        day, rest = divmod(self.moment // 1000, 86400)
        seconds = f"{rest // 3600:02}:{rest // 60 % 60:02}:{rest % 60:02}"
        return f"2026-11-{1 + day % 28:02}T{seconds}.{self.moment % 1000:03}Z"

    def odd(self) -> Any:
        return self.one(None, 0, 3, 1.5, True, False, "", [], {}, ["x"], {"a": None})

    def text(self) -> Any:
        if self.often(0.04):
            return self.odd()
        return self.one(
            "do it",
            "",
            " \u00e9t\u00e9\r\nmore",
            "Stra\u00dfe\u2028x",
            "STRA\u1e9eE",
            "\ud83d\ude00",
            "a'b",
            "\x1c x",
        )

    def money(self) -> Any:
        if self.often(0.06):
            return self.one(None, -1, math.nan, math.inf, "1", True, 1e308)
        return self.one(0, 0.0, 0.1, 0.2, 0.3, 1.25, 7, round(self.of.random(), 9))

    def figure(self) -> dict[str, Any]:
        said: dict[str, Any] = {}
        if self.often(0.85):
            said["cost" if self.often(0.8) else "accounted_cost"] = self.money()
            if self.often(0.03):
                said["accounted_cost"] = self.money()
        if self.often(0.9):
            said["output_tokens"] = self.one(0, 5, 12345, *([self.odd()] * 1))
        if self.often(0.9):
            # No two that come past what a float holds, which is no JSON to a client.
            said["seconds"] = one if (one := self.money()) != 1e308 else 1.5
        return said

    def agents(self) -> Any:
        if self.often(0.05):
            return self.odd()
        return [
            {
                "agent": self.one("coder", "judge"),
                "backend": self.one("claude", "codex"),
                "model": "m",
                "effort": self.one("", "auto", "high"),
                "provider": self.one("", "work"),
                "name": self.one("ada", "bob"),
            }
            if self.often(0.93)
            else self.odd()
            for _ in range(self.of.randrange(3))
        ]

    def envs(self) -> Any:
        if self.often(0.05):
            return self.odd()
        specs = (
            "local/x ssh@gpu ssh@gpu/w ssh@host/w ssh@[host]/w docker@local/w docker@box/w "
            "docker@gone/w slurm@a+b/w local@/w odd@x ssh@/w ssh docker@local"
        )
        return [
            f"env={self.one(*specs.split())}" if self.often(0.93) else self.odd()
            for _ in range(self.of.randrange(3))
        ]

    def session(self) -> dict[str, Any]:
        said: dict[str, Any] = {
            "agent": self.one("ada", "bob"),
            "backend": self.one("claude", "codex"),
            "provider": self.one("local", "work"),
            "session": self.one("s1", "s2", "a/b"),
            "name": self.one("ada-claude@local-s1", "bob-codex@work-s2"),
            "where": self.one("sessions/claude", "/elsewhere", "sessions/codex"),
        }
        if self.often(0.2):
            said["parent"] = "s0"
        if self.often(0.2):
            said["harness"] = "env"
        if self.often(0.12):
            field = self.one(*said)
            if self.often(0.4):
                del said[field]
            else:
                said[field] = self.one(
                    self.odd(),
                    "..",
                    ".",
                    "a/../b",
                    "epic.jsonl/x",
                    "epic.a.jsonl",
                    "./chat.jsonl",
                    "nul\0",
                    "q*",
                    "a\\b",
                    "x" * 40,
                    "./",
                    "it's",
                )
        return said

    def happened(self, records: list[str]) -> dict[str, Any]:
        """One line after the first."""
        which = self.one(
            *("spending", "opened", "called", "returned", "usage", "ended", "set"),
            *("backed", "held", "unsaid", "reopened", "imported", "said"),
        )
        if which in ("imported", "reopened") and self.often(0.6):
            which = "spending"
        said: dict[str, Any] = {"event": which, "at": self.at()}
        match which:
            case "spending" | "usage":
                said |= self.figure()
            case "opened":
                said |= self.session()
            case "called" | "returned":
                record = self.one(*records) if records else "epic.gone_1.jsonl"
                said |= {"flow": self.one("g", "local:f"), "epic": record}
                if which == "called":
                    said["task"] = self.text()
                if self.often(0.04):
                    said["epic"] = self.one(self.odd(), "epic.jsonl", "../x", "e")
            case "ended":
                said["how"] = self.one("done", "failed", "stopped", self.odd())
                if self.often(0.4):
                    said["error"] = "CostExceeded"
            case "set":
                key = self.one(
                    "title",
                    "auto_title",
                    "archived",
                    "prefer",
                    "permission",
                    "env",
                    "agents",
                )
                said[key] = (
                    self.agents()
                    if key == "agents"
                    else self.one(self.text(), True, "ssh@gpu")
                )
            case "backed":
                said |= {"to": self.one("a", "b", 3), "ok": self.one(True, False, 1)}
                if self.often(0.5):
                    said |= {"error": "no route", "why": self.one("ended", None)}
            case "imported":
                if self.often(0.5):
                    said["head"] = self.one("HEAD", "0" * 40, "", 5)
            case "reopened":
                said |= {"task": "on", "pid": 7}
            case _:
                said["x"] = self.odd()
        if self.often(0.02):
            said["at"] = self.odd()
        if self.often(0.02):
            del said["at"]
        return said

    def began(self, workspace: str, before: list[str], chat: bool) -> dict[str, Any]:
        said: dict[str, Any] = {"event": "began", "at": self.at()}
        if self.often(0.7) and not chat:
            said["kind"] = self.one("flow", "flow", "flow", "chat", "other")
        said |= {"flow": self.one("f", "f", "f", "g", "chat"), "task": self.text()}
        said["workspace"] = workspace if self.often(0.97) else self.one("/gone", None)
        said["pid"] = 7
        if self.often(0.95):
            said["resumable"] = True if self.often(0.9) else self.odd()
        if self.often(0.3):
            said["attempt"] = self.one("attempt-1", "attempt-2")
        if self.often(0.7):
            said["ref"] = self.one("local:f", "local:f", "local:g")
        if before and self.often(0.6):
            said["picked_up"] = (
                before[-1]
                if self.often(0.85)
                else self.one(*before, "gone", ".h", "a/b", 5, "a\x7f")
            )
            if self.often(0.8):
                said["spent_before"] = self.money() if self.often(0.8) else None
            if self.often(0.2):
                said["spent_before_accounted"] = self.money()
        elif self.often(0.2):
            said["spent_before"] = self.money() if self.often(0.5) else None
            if self.often(0.4):
                said["spent_before_accounted"] = self.money()
        if self.often(0.9):
            said["cost_accounting"] = self.one(4, 4, 4, 4, 4, 3, 4.0, "4", True)
        said |= {"agents": self.agents(), "envs": self.envs()}
        if self.often(0.3):
            said["used"] = self.envs()
        said["params"] = self.one({}, {"n": 1, "x": [math.nan]}, self.odd())
        if self.often(0.3):
            said["budget"] = self.one({"cost": 1.5}, self.odd())
        for key in ("profile_flow", "profile_environment", "ai"):
            if self.often(0.2):
                said[key] = self.one(True, self.odd())
        if self.often(0.3):
            said["backup"] = self.one(["a", "b"], [1], self.odd())
        if self.often(0.6):
            said["spelling"] = self.one(2, 2, 2, 1, 2.0)
        if chat:
            for key in ("title", "prefer", "permission", "workdir", "env"):
                if self.often(0.4):
                    said[key] = self.text()
            if self.often(0.3):
                said["forked"] = "x"
            if self.often(0.3):
                said["adopted"] = "claude:s"
        if self.often(0.7):
            said["held"] = (
                {"ino": "$INO"}
                if self.often(0.8)
                else self.one(
                    {"ino": 1},
                    {"ino": "x"},
                    {},
                    3,
                    {"ino": "$INO", "handle": "1:00"},
                    {"ino": "$INO", "handle": ""},
                )
            )
        return said

    def lines(self, said: list[dict[str, Any]]) -> str:
        lines = [json.dumps(one) for one in said]
        if self.often(0.06):
            where = self.of.randrange(len(lines) + 1)
            lines.insert(
                where,
                self.one("", "[]", "{", "\xff", "3", "\ufeff{}", ' {"event": "x"} '),
            )
        whole = "".join(f"{one}\n" for one in lines)
        if self.often(0.1):
            whole = whole[: -self.of.randrange(1, 12)]
        elif self.often(0.05):
            whole += self.one('{"event": "ended", "how": "do', "\n\n")
        return whole.encode(
            "utf-8" if self.often(0.5) else "latin-1", "replace"
        ).decode("latin-1")

    def journal(self) -> str:
        if self.often(0.05):
            return self.one(
                "", "\n", "x\n", '{"t":"journal","v":2}\n', '{"t":"journal","v":1}'
            )
        said: list[Any] = [{"t": "journal", "v": 1}]
        calls = 0
        seqs: dict[int, int] = {}
        for _ in range(self.of.randrange(1, 9)):
            if not calls or self.often(0.25):
                parent = 0 if not calls else self.of.randrange(1, calls + 1)
                seq = seqs[parent] = seqs.get(parent, -1) + 1
                calls += 1
                said.append(
                    {
                        "t": "call",
                        "id": calls,
                        "parent": parent,
                        "digest": "d",
                        "seq": seq,
                        "ref": self.one("local:f", "f", "g"),
                    }
                )
                continue
            one: dict[str, Any] = {
                "t": self.one("set", "set", "del", "end", "session", "tmp")
            }
            one["id"] = self.of.randrange(1, calls + 1)
            if one["t"] in ("set", "del"):
                one["key"] = self.one("a", "b", "\u00e9")
            if one["t"] == "set":
                one["value"] = self.one(self.odd(), math.nan, {"x": [1.5, "\ud800"]})
            if one["t"] == "end" and self.often(0.7):
                one["ok"] = self.one(True, False)
            if self.often(0.02):
                one[self.one(*one)] = self.odd()
            said.append(one)
        if self.often(0.04):
            said.pop(self.of.randrange(len(said)))
        if self.often(0.02):
            said.append(self.odd())
        whole = "".join(json.dumps(one, separators=(",", ":")) + "\n" for one in said)
        return whole + ('{"t":"set"' if self.often(0.1) else "")

    def workspace(self, number: int, root: str) -> Files:
        """The records of one workspace, by where each file is under the root."""
        here = f"{root}/work/{number}"
        kept_in = flat(here)
        files: Files = {f"work/{number}/.keep": ""}
        if self.often(0.4):
            files[f"work/{number}/.repo"] = ""
        names: list[str] = []
        for _ in range(self.of.randrange(1, 6)):
            chat = self.often(0.25)
            name = f"20261101T000000.{number:03}Z-{len(names):06x}"
            under = f"data/hmz/{'chats' if chat else 'epics'}/{kept_in}/{name}"
            calls = [
                f"epic.{self.one('g', 'local-f')}_{at}.jsonl"
                for at in range(self.of.choice((0, 0, 1, 2)))
            ]
            said = [self.began(here, names, chat)]
            said += [self.happened(calls) for _ in range(self.of.randrange(7))]
            if self.often(0.6):
                said.append({"event": "ended", "at": self.at(), "how": "stopped"})
            if self.often(0.02):
                said.append({"event": "migrated", "at": self.at()})
            if self.often(0.02):
                said.append(said[0])
            if self.often(0.02):
                said = said[1:]
            files[f"{under}/{'chat' if chat else 'epic'}.jsonl"] = self.lines(said)
            for call in calls:
                if self.often(0.08):
                    continue
                own: list[dict[str, Any]] = [
                    {
                        "event": "began",
                        "at": self.at(),
                        "flow": "g",
                        "under": "epic.jsonl",
                    },
                    *(self.happened(calls) for _ in range(self.of.randrange(4))),
                ]
                files[f"{under}/{call}"] = self.lines(own)
            if self.often(0.9):
                files[f"{under}/.held"] = ""
            if self.often(0.1) and f"{under}/.held" in files:
                files[f"{under}/.going"] = ""
            if self.often(0.85):
                files[f"{under}/resume.jsonl"] = self.journal()
            if self.often(0.03):
                files[f"{under}/resume.lost"] = ""
            if self.often(0.12):
                claims = (*names, "gone", "a/b", "")
                files[f"{under}/.taken"] = self.one(*claims) + self.one("\n", "\n", "")
            if self.often(0.04):
                files[f"{under}/manifest.json"] = "{}"
            if not chat:
                names.append(name)
        if self.often(0.04):
            files[f"data/hmz/epics/{kept_in}/20261101T000000.999Z-odd/x"] = ""
        return files


def put(root: Path, files: Files) -> None:
    """Puts files under a root, a lock's inode number and the root itself written into them."""
    for name, text in sorted(files.items()):
        at = root / name
        at.parent.mkdir(parents=True, exist_ok=True)
        lock = at.parent / ".held"
        number = str(lock.stat().st_ino) if lock.exists() else "0"
        said = text.replace("$ROOT", str(root)).replace('"$INO"', number)
        at.write_bytes(said.encode("latin-1"))
    for one in root.glob("work/*/.repo"):
        git = ["git", "-C", str(one.parent), "-c", "user.name=x", "-c", "user.email=x"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)


# --------------------------------------------------------------------------- random runs


class Running(Making):
    """Random runs and chats, as what is asked of whatever writes them down."""

    def spec(self) -> dict[str, Any]:
        return {
            "agent": self.one("coder", "judge"),
            "backend": self.one("claude", "codex"),
            "model": "m",
            "effort": self.one("auto", "high"),
            "provider": self.one("", "work"),
            "name": self.one("ada", "bob"),
        }

    def words(self) -> str:
        return self.one(
            "do it",
            "",
            " \u00e9t\u00e9\nmore",
            "Stra\u00dfe",
            "\U0001f600 '\"\\\x7f",
            "a/b c",
        )

    def spends(self) -> dict[str, Any]:
        cost = self.one(0.0, 0.1, 0.2, 1.25, round(self.of.random(), 9), 1e-7, 1e16, 3)
        said = {self.one("cost", "cost", "cost", "accounted_cost"): cost}
        if self.often(0.1):
            said = {}
        return said | {"output_tokens": self.of.randrange(9999), "seconds": 0.5}

    def kept_session(self) -> dict[str, Any]:
        backend = self.one("claude", "codex")
        return {
            "agent": self.one("ada", "bob d", "\u00e9"),
            "backend": backend,
            "provider": self.one("", "work"),
            "ident": self.one("s-1", "a/b", "x y"),
            "parent": self.one("", "", "s-0"),
            "kept": self.one(None, None, f"sessions/{backend}", ".", "/elsewhere"),
            "harness": self.one("", "env", "ssh@gpu"),
            "holder": self.one(None, {"kind": "native", "limitations": []}),
        }

    def asks(self, number: int) -> list[dict[str, Any]]:
        """What is asked of the records of one workspace, in order."""
        asked: list[dict[str, Any]] = []
        going: list[str] = []
        made: list[str] = []
        chats: list[str] = []

        def ask(what: str, **said: Any) -> None:
            asked.append({"ask": what, "workspace": number, **said})

        def ends(which: str) -> None:
            how = self.one("done", "stopped", "failed", "exceeded")
            error = self.one("CostExceeded", "RuntimeError") if how[0] in "fe" else ""
            ask("end", of=which, how=how, error=error)

        for step in range(self.of.randrange(8, 40)):
            which = self.one(
                *(["epic"] * (3 if not made else 1)),
                "resume",
                "chat",
                "reopen",
                "fork",
                "adopt",
                "torn",
                "settled",
                "vanish",
                *["write"] * 6,
                "note",
            )
            name = f"{number}.{step}"
            match which:
                case "epic":
                    envs = [
                        f"env={self.one('local/x', 'ssh@gpu/w')}"
                    ] * self.of.randrange(3)
                    ask(
                        "epic",
                        name=name,
                        resumes=None,
                        begins={
                            "flow": self.one("f", "\u00e9/g"),
                            "task": self.words(),
                            "ref": self.one("", "local:f"),
                            "attempt": self.one("", "attempt-1"),
                            "agents": [
                                self.spec() for _ in range(self.of.randrange(3))
                            ],
                            "envs": envs,
                            "used": self.one(None, envs, ["env=local/y"]),
                            "params": self.one({}, {"n": 1.5, "\u00e9": [None, "x"]}),
                            "budget": self.one(None, {"cost": 1.5, "duration": None}),
                            "resumable": self.often(0.8),
                            "backup": self.one([], ["a", "b"]),
                            "ai": self.often(0.2),
                        },
                    )
                    going.append(name)
                    made.append(name)
                case "resume" if made:
                    source = self.one(*made[-3:])
                    if source in going and self.often(0.8):
                        ends(source)
                        going.remove(source)
                    if self.often(0.8):
                        ask(
                            "journal", of=source, said=self.journal().split("\n", 1)[-1]
                        )
                    begins = next(one for one in asked if one.get("name") == source)[
                        "begins"
                    ]
                    ask("epic", name=name, resumes=source, begins=begins)
                    going.append(name)
                    made.append(name)
                case "chat":
                    ask(
                        "chat",
                        name=name,
                        task=self.words(),
                        agent=self.spec(),
                        backup=self.one([], ["a"]),
                        ai=self.often(0.2),
                        prefer=self.one(None, "gpu"),
                        permission=self.one(None, "read-only"),
                        workdir=self.one("", "/elsewhere"),
                        env=self.one("", "ssh@gpu"),
                    )
                    going.append(name)
                    chats.append(name)
                case "reopen" if chats:
                    ask(
                        "reopen",
                        name=name,
                        of=(of := self.one(*chats)),
                        task=self.words(),
                    )
                    going.append(name)
                    chats.append(name)
                    if of not in going:
                        continue
                    ends(of)
                    going.remove(of)
                case "fork" if chats:
                    ask("fork", name=name, of=self.one(*chats, *made))
                    chats.append(name)
                case "adopt":
                    ask(
                        "adopt",
                        name=name,
                        agent=self.spec(),
                        session=self.one("s-1", "s 2"),
                        files=self.one(
                            {"p/x.jsonl": "x"}, {"p/x.jsonl": "x", "p/q/y": "y"}
                        ),
                        title=self.words(),
                    )
                    chats.append(name)
                case "torn" if made or chats:
                    ask("torn", of=self.one(*made, *chats))
                case "vanish" if going:
                    ask("vanish", of=(of := self.one(*going)))
                    going.remove(of)
                    ask("settled", of=of, pid=0, elsewhere=False)
                case "settled" if made or chats:
                    ask(
                        "settled",
                        of=self.one(*made, *chats),
                        pid=self.one(0, 1),
                        elsewhere=self.often(0.2),
                    )
                case "note" if made or chats:
                    ask(
                        "write",
                        of=self.one(*made, *chats),
                        by="note",
                        event="backed",
                        said={"to": "a", "ok": self.often(0.5)},
                    )
                case "write" if going:
                    of = self.one(*going)
                    match self.one(
                        "session", "held", "spending", "usage", "called", "set", "end"
                    ):
                        case "session":
                            ask("session", of=of, line=self.kept_session())
                        case "held":
                            # What nothing is known to hold is never said to be held anew.
                            holder = {"kind": "native", "limitations": []}
                            line = self.kept_session() | {"holder": holder}
                            ask("held", of=of, line=line)
                        case "called":
                            ask(
                                "called",
                                name=name,
                                of=of,
                                flow=self.one("local:g/\u00e9", "", "g"),
                                task=self.words(),
                                resumable=self.often(0.5),
                            )
                            if of not in chats:
                                going.append(name)
                        case "end":
                            ends(of)
                            going.remove(of)
                        case "set":
                            ask(
                                "write",
                                of=of,
                                by="write",
                                event="set",
                                said={"title": self.words()},
                            )
                        case event:
                            ask(
                                "write",
                                of=of,
                                by="keep",
                                event=event,
                                said=self.spends(),
                            )
                case _:
                    pass
        return asked


def lets_go(made: Any) -> bool:
    """Lets go of the lock of one made here, ending nothing, and says whether it had one."""
    lock, made._held = made._held, None  # noqa: SLF001 -- nothing else goes without ending
    if lock is not None:
        os.close(lock)
    return lock is not None


class Doing:
    """What was asked, done by the Python daemon's own records."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.made: dict[str, Any] = {}
        self.at: dict[str, Path] = {}

    def does(self, one: dict[str, Any]) -> Any:
        """Does one, and answers what came of it: "" for its being done."""
        try:
            return self._does(one)
        except (kept.Uncarried, Refused, ValueError, KeyError) as why:
            return [type(why).__name__, "" if isinstance(why, KeyError) else str(why)]

    def goes(self) -> None:
        """Lets go of every lock it holds, as its process going would."""
        for one in self.made.values():
            lets_go(one)

    def _does(self, one: dict[str, Any]) -> Any:
        here = self.root / "work" / str(one["workspace"])
        here.mkdir(parents=True, exist_ok=True)
        match one["ask"]:
            case "epic":
                said = {**one["begins"]}
                said["agents"] = [Drove(**each) for each in said["agents"]]
                flow, task = said.pop("flow"), said.pop("task")
                if one["resumes"] is None:
                    made = kept.Epic(flow, task, here, **said)
                else:
                    flows = tuple(each for each in (said["ref"], flow) if each)
                    with kept.taking(self.at[one["resumes"]], here, flows) as taken:
                        made = kept.Epic(flow, task, here, taken=taken, **said)
                self.made[one["name"]] = made
                self.at[one["name"]] = made.path
            case "chat" | "reopen" as which:
                said = {
                    key: one[key]
                    for key in (
                        "backup",
                        "ai",
                        "prefer",
                        "permission",
                        "workdir",
                        "env",
                    )
                    if key in one
                }
                made = kept.Epic(
                    "",
                    one["task"],
                    here,
                    kind="chat",
                    agents=[Drove(**one["agent"])] if which == "chat" else [],
                    reopens=self.at[one["of"]] if which == "reopen" else None,
                    **said,
                )
                self.made[one["name"]] = made
                self.at[one["name"]] = made.path
            case "fork":
                self.at[one["name"]] = kept.forked(self.at[one["of"]])
            case "adopt":
                home = self.root / "cli"
                for name, said in one["files"].items():
                    (home / name).parent.mkdir(parents=True, exist_ok=True)
                    (home / name).write_text(said)
                self.at[one["name"]] = kept.adopted(
                    here,
                    Drove(**one["agent"]),
                    one["session"],
                    {name: home / name for name in one["files"]},
                    title=one["title"],
                )
            case "called":
                if self.made[one["of"]].record == "chat.jsonl":
                    raise ValueError("a chat calls no flow")
                self.made[one["name"]] = self.made[one["of"]].called(
                    one["flow"], one["task"], resumable=one["resumable"]
                )
            case "session":
                line = {**one["line"]}
                where = line.pop("kept")
                into = self.made[one["of"]]
                into.session(
                    *(
                        line[key]
                        for key in ("agent", "backend", "provider", "ident", "parent")
                    ),
                    into.path / where if where is not None else None,
                    harness=line["harness"],
                    holder=line["holder"],
                )
            case "held":
                line = one["line"]
                self.made[one["of"]].write(
                    "held",
                    name=kept.called(
                        *(
                            line[key]
                            for key in ("agent", "backend", "provider", "ident")
                        )
                    ),
                    holder=dict(line["holder"]),
                )
            case "write" if one["by"] == "note":
                kept.note(self.at[one["of"]], one["event"], **one["said"])
            case "write":
                getattr(self.made[one["of"]], one["by"])(one["event"], **one["said"])
            case "end":
                made = self.made[one["of"]]
                how = one["how"]
                if isinstance(made, kept.Sub):
                    made.ended(None, "stopped" if how == "exceeded" else how)
                    return ""
                if one["error"]:
                    made.raised(one["error"])
                if how in ("stopped", "exceeded"):
                    made.stopped()
                made.__exit__(RuntimeError if how != "done" else None, None, None)
            case "journal":
                with (self.at[one["of"]] / "resume.jsonl").open("a") as journal:
                    journal.write(one["said"])
            case "vanish":
                made = self.made.pop(one["of"])
                if not lets_go(made):
                    raise ValueError("a call has no lock")
            case "torn":
                with kept.journal(self.at[one["of"]]).open("a") as record:
                    record.write('{"event": "se')
            case "settled":
                return kept.settled(
                    self.at[one["of"]],
                    "failed",
                    pid=os.getpid() + one["pid"],
                    workspace=str(here) + "x" * one["elsewhere"],
                )
        return ""


def tree(root: Path) -> dict[str, list[Any]]:
    """Every file of the records under a root, with what it allows whom and what it holds."""
    return {
        str(one.relative_to(root)): [
            one.stat().st_mode & 0o755,
            one.read_bytes().decode("latin-1").replace(str(root), "$ROOT"),
        ]
        for one in sorted((root / "data").rglob("*"))
        if one.is_file()
    }


SETTINGS = '[machines.ssh.gpu]\nhost = "h"\n[machines.docker.box]\nimage = "i"\n'


def random_files(seed: int, count: int) -> Files:
    files: Files = {"config/hmz/settings.toml": SETTINGS}
    for number in range(count):
        # Made as though the root were `/ROOT`, so that one seed is one set of files.
        said = Making(seed * 1000 + number).workspace(number, "/ROOT")
        files |= said
    return files


def main() -> None:
    what, at, *rest = sys.argv[1:]
    root = Path(at).resolve()
    if what == "read":
        said: dict[str, Any] = {"readings": readings(root)}
    elif what == "made":
        seed, count = map(int, rest)
        files = random_files(seed, count)
        put(
            root,
            {
                name.replace("-ROOT", flat(root)): said.replace("/ROOT", "$ROOT")
                for name, said in files.items()
            },
        )
        said = {"files": files, "readings": readings(root)}
    elif what in ("wrote", "writes"):
        seed, count = map(int, rest)
        put(root, {"config/hmz/settings.toml": SETTINGS})
        asked = [
            one for at in range(count) for one in Running(seed * 1000 + at).asks(at)
        ]
        doing = Doing(root)
        came = [doing.does(one) for one in asked]
        text = json.dumps(came).replace(str(root), "$ROOT")
        said = {
            "root": str(root),
            "asked": asked,
            "came": json.loads(text),
            "tree": tree(root),
            "names": {name: at.name for name, at in doing.at.items()},
        }
        if what == "wrote":
            doing.goes()
            said["readings"] = readings(root)
    else:
        raise SystemExit(f"nothing is {what}")
    sys.stdout.write(json.dumps(said) + "\n")


if __name__ == "__main__":
    main()
