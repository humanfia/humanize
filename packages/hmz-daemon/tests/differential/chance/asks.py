"""Plays a sequence of requests to a daemon in a home of its own, and finds what is wrong of it."""

from __future__ import annotations

import contextlib
import json
import re
import socket
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import contract
import scene
from sides import Side, environments, programs, protocol

if TYPE_CHECKING:
    from drawn import Asked

#: How long a call may take before it is cancelled, and to be answered then.
BOUND, CANCELLED = 20.0, 10.0
#: How long everything of a home may take to have gone once its daemon has.
GOES = 15.0
#: How long nothing is told before what a request began is taken to stand still.
STILL = 0.03
#: Calls that begin or end something, which is waited for longer.
STIRS = {
    "epic.attach", "epic.start", "epic.say", "epic.answer", "epic.stop", "epic.force", "epic.quit",
    "epic.detach", "chat.start", "chat.say", "chat.stop", "chat.move", "chat.set", "hosts.open",
    "hosts.stop", "hosts.detach", "env.term.open", "env.term.input", "env.term.close",
    "aichan.create", "aichan.forget", "session.cancel", "runs.backup", "chat.backup",
}  # fmt: skip
STIRRED = 0.4
#: Words of a program that ended as none may.
BROKEN = re.compile(
    r"panicked at|Traceback \(most recent call last\)|stack overflow|SIGSEGV|"
    r"fatal runtime error|memory allocation of|already borrowed"
)
_OVER = -32800


class Hung(Exception):  # noqa: N818 -- the daemon did, and it is one of the things looked for
    """A daemon closed a session, or answers nothing on it."""


#: What a request names where nothing of a kind was made, each as its schema has it.
NONE = {"slot": "chat:0d", "digest": "0" * 64}


class Names:
    """What a daemon made and whose it is, by kind, for the requests that name it."""

    def __init__(self) -> None:
        self._made: dict[tuple[str, int], list[Any]] = defaultdict(list)
        self._gone: dict[str, list[Any]] = defaultdict(list)
        self._lock = threading.Lock()

    def knows(self, kind: str, session: int, one: Any) -> None:
        with self._lock:
            made = self._made[kind, session]
            if one not in made and one != "":
                made.append(one)

    def forgets(self, kind: str, one: Any) -> None:
        with self._lock:
            for (of, _), made in self._made.items():
                if of == kind and one in made:
                    made.remove(one)
                    self._gone[kind].append(one)

    def knows_only(self, kind: str, session: int, those: list[Any]) -> None:
        """Has a session know exactly those of a kind, the others it knew having gone."""
        with self._lock:
            made, gone = self._made[kind, session], self._gone[kind]
            gone += [one for one in made if one not in those and one not in gone]
            self._made[kind, session] = those

    def one(self, kind: str, whose: str, session: int) -> Any:
        with self._lock:
            if whose == "gone":
                known = self._gone[kind]
            else:
                known = self._made[kind, session if whose == "mine" else 1 - session]
            return known[-1] if known else NONE.get(kind, "nope")

    def looked_up(self, said: Any, session: int, root: str) -> Any:
        if isinstance(said, str):
            return said.replace("{root}", root)
        if isinstance(said, list):
            return [self.looked_up(one, session, root) for one in said]
        if isinstance(said, dict):
            if "$named" in said:
                return self.one(said["$named"], said["whose"], session)
            return {
                key: self.looked_up(one, session, root) for key, one in said.items()
            }
        return said


#: What ends what a parameter of it names.
ENDS = {
    "epic.detach": "sub", "epic.quit": "sub", "notices.unsubscribe": "sub", "files.close": "handle",
    "env.term.close": "term", "hosts.stop": "slot", "chat.delete": "chat",
}  # fmt: skip


class Line:
    """One session, whose every message is held to the contract."""

    def __init__(self, on: Side, names: Names, number: int) -> None:
        self._socket = socket.socket(socket.AF_UNIX)
        self._socket.settimeout(BOUND)
        self._socket.connect(str(on.runtime / "hmz/daemon.sock"))
        self._read = b""
        self._asked = 0
        self._names, self._number, self._root = names, number, str(on.root)
        #: What was told otherwise than the contract states, and the last of what was told at all.
        self.wrong: list[str] = []
        self.told: list[dict[str, Any]] = []
        client = {"name": f"chance-{number}", "kind": "cli"}
        said = self.call("session.hello", {"protocol": protocol(), "client": client})
        if "result" not in said:
            raise Hung(f"no hello: {said}")

    def close(self) -> None:
        self._socket.close()

    def _hears(self, until: float) -> dict[str, Any] | None:
        """The next message, or None where none comes until then."""
        while b"\n" not in self._read:
            left = until - time.monotonic()
            if left <= 0:
                return None
            self._socket.settimeout(left)
            try:
                more = self._socket.recv(1 << 20)
            except TimeoutError:
                return None
            except OSError as why:
                raise Hung(f"the session broke: {why}") from why
            if not more:
                raise Hung("the daemon closed the session")
            self._read += more
        line, _, self._read = self._read.partition(b"\n")
        try:
            said = json.loads(line)
        except ValueError:
            self.wrong.append(f"no JSON was said: {line[:300]!r}")
            return {}
        if "method" in said:
            self._takes(said)
        return said

    def _takes(self, said: dict[str, Any]) -> None:
        if why := contract.miscalls(said):
            self.wrong.append(why)
        params = said.get("params")
        message = params.get("message", params) if isinstance(params, dict) else {}
        self.told.append(message)
        del self.told[:-200]
        for one in message.get("envs", ()) if message.get("type") == "envs" else ():
            self._names.knows("env", self._number, one["id"])
        for kind, snapshot, key, by in (
            ("line", "waiting", "queued", "id"),
            ("question", "pending", "pending", "question"),
        ):
            if message.get("type") == snapshot:
                those = [one[by] for one in message.get(key, ())]
                self._names.knows_only(kind, self._number, those)
        if isinstance(message.get("epic"), str) and message["epic"]:
            self._names.knows("epic", self._number, message["epic"])
            self._names.knows("chat", self._number, message["epic"])

    def notes(self, method: str, params: Any) -> None:
        """Sends what is never answered."""
        self._sends({"jsonrpc": "2.0", "method": method, "params": params})

    def _says(self, method: str, params: Any) -> int:
        self._asked += 1
        self._sends(
            {
                "jsonrpc": "2.0",
                "id": self._asked,
                "method": method,
                "params": params,
            }
        )
        return self._asked

    def _sends(self, said: dict[str, Any]) -> None:
        try:
            self._socket.settimeout(BOUND)
            self._socket.sendall(json.dumps(said).encode() + b"\n")
        except OSError as why:
            raise Hung(f"the session took nothing: {why}") from why

    def _answered(self, number: int, until: float) -> dict[str, Any] | None:
        while (said := self._hears(until)) is not None:
            if "method" not in said and said.get("id") == number:
                return said
        return None

    def call(self, method: str, params: Any) -> dict[str, Any]:
        """Asks, and gives the answer, of a call cancelled where it takes too long."""
        number = self._says(method, params)
        said = self._answered(number, time.monotonic() + BOUND)
        if said is None:
            self.notes("session.cancel", {"id": number})
            said = self._answered(number, time.monotonic() + CANCELLED)
            if said is None:
                raise Hung(f"{method} was neither answered nor cancelled")
        self._learns(method, params, said.get("result"))
        return said

    def _learns(self, method: str, params: Any, result: Any) -> None:
        if not isinstance(result, dict):
            return
        for kind, key in (
            ("sub", "sub"), ("slot", "slot"), ("handle", "handle"), ("term", "term"),
            ("etag", "etag"), ("chat", "chat"), ("digest", "digest"),
        ):  # fmt: skip
            if isinstance(result.get(key), str):
                self._names.knows(kind, self._number, result[key])
        if (
            method == "epic.attach"
            and isinstance(params, dict)
            and isinstance(params.get("slot"), str)
        ):
            self._names.knows("slot", self._number, params["slot"])
        for one in result.get("artifacts", ()) if method == "runs.artifacts" else ():
            if isinstance(one, dict) and isinstance(one.get("digest"), str):
                self._names.knows("digest", self._number, one["digest"])
        if method in ENDS and isinstance(params, dict):
            self._names.forgets(ENDS[method], params.get(ENDS[method]))

    def settles(self, still: float) -> None:
        """Takes in what is told, until nothing is for a while."""
        until = time.monotonic() + 3
        while time.monotonic() < until:
            if self._hears(time.monotonic() + still) is None:
                return

    def waits(self, prologue: str) -> None:
        has: set[str] = set()
        until = time.monotonic() + 60
        for one in self.told:
            if scene.is_ready(prologue, one, has):
                return
        while time.monotonic() < until:
            before = len(self.told)
            if self._hears(until) is None:
                break
            for one in self.told[before:] or self.told[-1:]:
                if scene.is_ready(prologue, one, has):
                    return
        raise Hung(f"{prologue} was never ready, but for {sorted(has)}")


@dataclass
class Went:
    """What came of a sequence: each answer, by a word, and everything that was wrong."""

    answers: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    took: list[float] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)


def kind(answer: dict[str, Any]) -> str:
    return "ok" if "result" in answer else str(answer.get("error", {}).get("code"))


def _judged(asked: Asked, params: Any, answer: dict[str, Any]) -> list[str]:
    """What is wrong of an answer by itself."""
    found = []
    if why := contract.breaks(asked.method, answer):
        found.append(f"{asked.method}: {why}")
    code = answer.get("error", {}).get("code")
    if code == contract.FAILED:
        found.append(f"{asked.method}: failed: {answer['error']['message'][:300]}")
    why, is_shape = contract.out_of_schema(asked.method, params)
    # A second hello is refused as one, whatever it says.
    is_shape &= asked.method != "session.hello"
    told = kind(answer)
    if told == "ok" and contract.is_neared(asked.method, params):
        return found
    if why and (told == "ok" or (is_shape and code != contract.BAD_PARAMS)):
        found.append(
            f"{asked.method}: answered {told} though {why}: {str(answer)[:200]}"
        )
    if not why and code == contract.BAD_PARAMS and not contract.is_miswritten(params):
        said = answer["error"]["message"]
        if said not in contract.MEANT:
            found.append(f"{asked.method}: bad params that are as stated: {said[:300]}")
    return found


def _asks(
    line: Line,
    one: Asked,
    names: Names,
    root: str,
    went: Went,
    at: int,
    *,
    strict: bool,
) -> None:
    params = names.looked_up(one.params, one.session, root)
    if one.method == "session.cancel":
        line.notes(one.method, params)
        went.answers[at] = "told"
        return
    began = time.monotonic()
    answer = line.call(one.method, params)
    went.took[at] = time.monotonic() - began
    went.answers[at] = kind(answer)
    went.said[at] = str(answer.get("error", {}).get("message", ""))
    if strict:
        went.wrong += [f"step {at}: {why}" for why in _judged(one, params, answer)]


def _begins(prologue: str, lines: list[Line], names: Names, root: str) -> None:
    line = lines[0]
    for method, params in scene.PROLOGUES[prologue]:
        given = {
            key: names.one(one[1:-1], "mine", 0) if one in {"{sub}", "{slot}"} else one
            for key, one in params.items()
            if not isinstance(one, dict)
        }
        given = {**params, **given}
        answer = line.call(method, names.looked_up(given, 0, root))
        if "result" not in answer:
            raise Hung(f"the prologue {prologue} was refused {method}: {answer}")
    if prologue != "nothing":
        line.waits(prologue)
    if prologue in scene.FOLLOWED:
        at = {"workspace": f"{root}/project"}
        slot = {"slot": names.one("slot", "mine", 0)} if prologue == "chat" else {}
        lines[1].call("epic.attach", at | slot)
        lines[1].waits(prologue)


def plays(
    side: str, prologue: str, sequence: list[Asked], *, together: bool = False
) -> Went:
    """Asks a daemon of its own everything, one after another or both sessions at once.

    Only the answers of `rust` are held to the contract.
    """
    strict = side == "rust"
    many = len(sequence)
    went = Went(["unasked"] * many, [""] * many, [0.0] * many)
    with Side(side) as on:
        scene.laid(on)
        on.start().close()
        before = scene.elsewhere(on)
        names, root = Names(), str(on.root)
        lines: list[Line] = []
        try:
            lines += [Line(on, names, number) for number in (0, 1)]
            _begins(prologue, lines, names, root)
            if together:
                _at_once(lines, sequence, names, root, went, strict=strict)
            else:
                for at, one in enumerate(sequence):
                    # What it was told since it last asked, some of which it may name.
                    lines[one.session].settles(0.001)
                    _asks(lines[one.session], one, names, root, went, at, strict=strict)
                    lines[one.session].settles(
                        STIRRED if one.method in STIRS else STILL
                    )
            for line in lines:
                line.settles(STILL)
        except Hung as why:
            went.wrong.append(f"hung: {why}")
        if strict:
            went.wrong += [f"told: {why}" for line in lines for why in line.wrong]
            went.wrong += _outlives(on, before, Names())
    return went


def _at_once(
    lines: list[Line],
    sequence: list[Asked],
    names: Names,
    root: str,
    went: Went,
    *,
    strict: bool,
) -> None:
    failures: list[Hung] = []

    def asks(number: int) -> None:
        try:
            for at, one in enumerate(sequence):
                if one.session == number:
                    _asks(lines[number], one, names, root, went, at, strict=strict)
        except Hung as why:
            failures.append(why)

    threads = [threading.Thread(target=asks, args=(number,)) for number in (0, 1)]
    for one in threads:
        one.start()
    for one in threads:
        one.join()
    if failures:
        raise failures[0]


def _outlives(on: Side, before: dict[str, Any], names: Names) -> list[str]:
    """What is wrong of a daemon after all it was asked, and of what is left once it is ended."""
    found = []
    try:
        line = Line(on, names, 0)
        hosts = line.call("hosts.list", {}).get("result", {}).get("held", ())
        if "result" not in line.call("workspaces.list", {}):
            found.append("the daemon lists no workspaces any more")
        for one in hosts:
            line.call(
                "hosts.stop", {"workspace": one["workspace"], "slot": one["slot"]}
            )
        line.close()
    except (OSError, Hung) as why:
        found.append(f"the daemon answers no more: {why}")
    match on.stop():
        case 0:
            pass
        case -9:
            found.append("the daemon did not end on SIGTERM")
        case status:
            found.append(f"the daemon ended with {status}")
    until = time.monotonic() + GOES
    while left := _running(on):
        if time.monotonic() > until:
            found += [f"left running: {one}" for one in left]
            break
        time.sleep(0.05)
    if why := contract.unkept(on.config / "hmz/settings.toml"):
        found.append(f"settings.toml: {why}")
    after = scene.elsewhere(on)
    found += [
        f"changed outside what is Humanize's: {one}"
        for one in sorted({*before, *after})
        if before.get(one) != after.get(one)
    ]
    if any(on.root.rglob("pwned")):
        found.append("what was only a text was run")
    for log in [on.root / "daemon.out", *on.root.glob("state/**/*.log*")]:
        with contextlib.suppress(OSError):
            for at in BROKEN.finditer(text := log.read_text(errors="replace")):
                found.append(
                    f"{log.name}: {text[max(0, at.start() - 100) : at.end() + 600]}"
                )
                break
    return found


def _running(on: Side) -> list[str]:
    """The programs still running of a home, by their command lines."""
    # A controller, and what it holds to reach an agent or a flow, ends by itself once it has been
    # of no use for a while: whichever daemon is next takes it up.
    kept = re.compile(r"coganchor (controller|attach|cog|node) ")
    mine = f"XDG_RUNTIME_DIR={on.runtime}".encode()
    all_ = programs()
    of = (
        " ".join(all_[pid][1])[:300]
        for pid, said in environments()
        if mine in said and pid in all_
    )
    return [one for one in of if not kept.search(one)]
