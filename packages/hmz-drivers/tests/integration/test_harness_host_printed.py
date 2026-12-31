"""What a session's CLI writes to its standard error, as the driver's process tells its owner.

The CLIs are stand-ins, whose standard error a test writes into itself: so it says when a line
comes, and in what pieces.
"""

from __future__ import annotations

import contextlib
import json
import os
import random
import shutil
import signal
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from tests.support import doubles_agents, doubles_core

from ..support.harness_owner import BUILTIN, SCRIPTED, Owner
from ..support.harness_programs import standing_alone, starting
from ..support.harness_talk import Talk, agent, homed

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="writes into a CLI's pipes by /proc"
)

#: The most characters of a line, the most lines, and the most characters of them, that wait.
LINE, LINES, WAITING = 65536, 1024, 1048576
#: More than any pipe between a driver and its owner holds.
FILLS = 2 << 20

KEY = "my-own-gateway-key"


def claude(**over: Any) -> dict[str, Any]:
    return agent(harness="claude", model=doubles_core.MODEL, effort="low", **over)


def account(**env: str) -> dict[str, Any]:
    return {"cli": "claude", "name": "mine", "way": "env", "env": env}


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = doubles_core.install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir()
    return project


@pytest.fixture
def owner(work: Path, tmp_path: Path) -> Iterator[Owner]:
    del work
    with starting(Owner(BUILTIN / "claude"), tmp_path) as one:
        yield one


@pytest.fixture
def itself(work: Path, tmp_path: Path) -> Iterator[Owner]:
    """One whose driver starts Claude Code itself.

    Its CLI writes to the driver, whatever the owner reads: one its owner starts writes to that.
    """
    del work
    with Owner(standing_alone("claude", tmp_path)) as one:
        yield one


def running() -> int:
    """The pid of the one CLI that runs, in no turn: one in a turn may be starting another."""
    at = shutil.which("claude")
    (cli,) = [
        one.pid
        for one in psutil.process_iter(["cmdline"])
        if at in (one.info["cmdline"] or ())[:2]
    ]
    return cli


def writes(cli: int, *pieces: bytes, to: int = 2) -> None:
    """Has a CLI write these to its standard error, one after the other."""
    with Path(f"/proc/{cli}/fd/{to}").open("wb", buffering=0) as at:
        for one in pieces:
            left = memoryview(one)
            while left:
                left = left[at.write(left) :]


class Cli:
    """One session whose CLI is a stand-in for Claude Code, held in a turn for as long as asked."""

    def __init__(self, owner: Owner, work: Path, id_: str = "s1", **over: Any) -> None:
        self.owner, self.id = owner, id_
        self._talk = Talk(owner, work, id_, agent=claude(**over))
        self._work = work
        self._pid = 0

    def begins(self) -> Any:
        """Begins a turn, which goes on until it is let go of."""
        n = self._talk.n + 1
        gate = self._work / f"goes-{self.id}-{n}"
        comes = self._work / f"came-{self.id}-{n}"
        # Its shell knows it by pid, and says so whole.
        says = f"echo $PPID > {comes}.part; mv {comes}.part {comes}"
        waits = f"{says}; until test -e {gate}; do sleep 0.02; done"
        going = self._talk.start(
            prompt=f"run: {json.dumps([['/bin/sh', '-c', waits]])}"
        )
        self.owner.waits(comes.exists)
        self._pid = int(comes.read_text())
        return going

    def runs(self, script: str) -> None:
        """One turn, in which its CLI runs a script."""
        self._talk.turn(prompt=f"run: {json.dumps([['/bin/sh', '-c', script]])}")

    def lets_go(self) -> None:
        (self._work / f"goes-{self.id}-{self._talk.n}").touch()

    def turn(self, *written: bytes) -> None:
        """One turn, in which its CLI writes these to its standard error."""
        going = self.begins()
        self.writes(*written)
        self.logged(b"".join(written).rstrip().rpartition(b"\n")[2][-60:])
        self.lets_go()
        going.result()

    def writes(self, *pieces: bytes, to: int = 2) -> None:
        """Has its CLI, that of its last turn, write these, one after the other."""
        writes(self._pid, *pieces, to=to)

    def logged(self, last: bytes) -> None:
        """Waits until the driver has read a line, which it logs once it has."""
        self.owner.waits(lambda: last in self.owner.log)

    def stops_the_owner(self) -> None:
        """Has the owner read nothing more, and what the driver sends it wait."""
        self.owner.reading.clear()
        text = {"type": "text", "text": "." * FILLS}
        said = {"type": "assistant", "message": {"content": [text]}}
        line = json.dumps(said).encode() + b"\n"
        # A read of the owner's under way takes the first of them.
        threading.Thread(
            target=self.writes, args=(line, line), kwargs={"to": 1}
        ).start()
        self.owner.waits(self.owner.waits_for_us)

    def printed(self) -> list[tuple[str | None, str]]:
        """The turn and the text of each line told, in their order."""
        said = self.owner.of("turn.printed", session_id=self.id)
        return [(one["turn_id"], one["text"]) for one in said]

    def tells(self, count: int) -> list[tuple[str | None, str]]:
        """The same, once there are so many."""
        self.owner.waits(lambda: len(self.printed()) >= count)
        return self.printed()


def before_the_answer(owner: Owner, turn_id: str) -> bool:
    """Whether every line told of a turn came before that was answered."""
    heard = list(owner.heard)
    named = [
        at
        for at, (method, said) in enumerate(heard)
        if method == "turn.printed" and said["turn_id"] == turn_id
    ]
    calls = [at for at, (method, _) in enumerate(heard) if method == "answer"]
    return max(named) < calls[-1]


# ------------------------------------------------------------------------- lines of a CLI


def test_a_line_of_a_turn_is_told_as_it_comes(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-034."""
    cli = Cli(owner, work)
    going = cli.begins()
    cli.writes(b"warn: no such setting\n")
    assert cli.tells(1) == [("s1-t1", "warn: no such setting")]
    cli.lets_go()
    going.result()
    assert len(cli.printed()) == 1
    # What the driver writes to its own standard error is as it was.
    assert b"warn: no such setting\n" in owner.log


def test_lines_are_told_whole_and_in_their_order(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-034: without their ends, however they came, and an empty one too."""
    cli = Cli(owner, work)
    going = cli.begins()
    cli.writes(
        b"one\r\n\nth", b"r", b"ee\r", b"\n10%\r20%\r\r\nno \xff\xfe utf \xe4\xb8"
    )
    cli.writes(b"\xad\nlast\n")
    told = cli.tells(6)
    assert [text for _, text in told] == [
        "one",
        "",
        "three",
        "10%\r20%\r",
        "no \ufffd\ufffd utf \u4e2d",
        "last",
    ]
    cli.lets_go()
    going.result()


def test_a_line_between_two_turns_is_of_none(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-034, REQ-HRNDRV-035."""
    cli = Cli(owner, work)
    cli.turn(b"in it\n")
    cli.writes(b"after it\n")
    assert cli.tells(2) == [("s1-t1", "in it"), (None, "after it")]
    cli.turn(b"in the next\n")
    assert cli.printed()[2:] == [("s1-t2", "in the next")]
    assert before_the_answer(owner, "s1-t2")


def test_a_last_line_without_its_end_is_told(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-034."""
    talk = Talk(owner, work, agent=claude())
    dies = "printf gone > /proc/$PPID/fd/2; kill -9 $PPID"
    talk.start(prompt=f"run: {json.dumps([['/bin/sh', '-c', dies]])}").refused()
    owner.waits(lambda: owner.of("turn.printed"))
    assert [one["text"] for one in owner.of("turn.printed")] == ["gone"]


def test_a_driver_that_tells_none_is_answered_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-034: one whose program has the standard error of the driver itself."""
    work = homed(tmp_path, monkeypatch, "scripted")
    with Owner(SCRIPTED) as owner:
        said = ["/bin/sh", "-c", "echo of its program >&2"]
        landed = Talk(owner, work).turn(["spawn", said], ["end", "done"])
        assert landed["text"] == "done"
        owner.waits(lambda: b"of its program" in owner.log)
        assert owner.of("turn.printed") == []


def test_what_the_driver_logs_itself_is_not_told(work: Path, tmp_path: Path) -> None:
    """REQ-HRNDRV-034."""
    logs = (
        "import sys\n"
        "from hmz.drivers.harnessdriving import turn\n"
        "taken = turn.Turn.taken\n"
        "def noted(self, asked):\n"
        "    print('noted by the driver', file=sys.stderr, flush=True)\n"
        "    return taken(self, asked)\n"
        "turn.Turn.taken = noted\n"
    )
    with starting(Owner(BUILTIN / "claude", before=logs), tmp_path) as owner:
        cli = Cli(owner, work)
        cli.turn(b"said by the CLI\n")
        assert b"noted by the driver" in owner.log
        assert cli.printed() == [("s1-t1", "said by the CLI")]


def test_what_a_cli_started_for_no_session_writes_is_not_told(
    owner: Owner, work: Path, tmp_path: Path
) -> None:
    """REQ-HRNDRV-034: as one that is asked for its models."""
    beside = tmp_path / "bin"
    (beside / "models-held").touch()
    listing = owner.start("models.list", account=None)
    owner.waits((beside / "models-asked").exists)
    writes(running(), b"of no session\n")
    (beside / "models-held").unlink()
    assert listing.result()["models"]
    Cli(owner, work).turn(b"of one\n")
    assert [one["text"] for one in owner.of("turn.printed")] == ["of one"]


def test_each_line_is_told_of_the_session_of_its_cli(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-034."""
    one = Cli(owner, work)
    one.turn(b"of the first\n")
    owner.call("session.close", session_id="s1")
    other = Cli(owner, work, "s2")
    other.turn(b"of the second\n")
    assert one.printed() == [("s1-t1", "of the first")]
    assert other.printed() == [("s2-t1", "of the second")]


ACP = r"""
for line in sys.stdin:
    asked = json.loads(line)
    answers = {"initialize": {"protocolVersion": 1, "agentCapabilities": {}, "authMethods": []},
               "session/new": {"sessionId": "one"}, "session/prompt": {"stopReason": "end_turn"}}
    if asked.get("method") == "session/prompt":
        print("warned", file=sys.stderr, flush=True)
        print("." * 1048576, file=sys.stderr, flush=True)
    if "id" in asked:
        out({"jsonrpc": "2.0", "id": asked["id"], "result": answers.get(asked["method"], {})})
"""

CURSOR = """
print("warned", file=sys.stderr, flush=True)
out({"type": "system", "subtype": "init", "session_id": "one"})
out({"type": "result", "subtype": "success", "session_id": "one", "result": "done"})
"""


@pytest.mark.parametrize(
    ("harness", "program", "body", "asked"),
    [
        (
            "codex",
            "codex",
            'print("warned", file=sys.stderr, flush=True)\n' + doubles_agents.CODEX,
            {"model": "gpt-5.6-sol"},
        ),
        ("cursor_agent", "cursor-agent", CURSOR, {"harness": "cursor-agent"}),
        ("acp", "my-agent", ACP, {"harness": "my-agent", "command": ["my-agent"]}),
    ],
)
def test_a_cli_of_any_shape_is_told(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    program: str,
    body: str,
    asked: dict[str, Any],
) -> None:
    """REQ-HRNDRV-034: a server of its own, a command a turn, a protocol over its pipes."""
    held = doubles_agents.standins(tmp_path, monkeypatch)
    held.install(program, body)
    work = tmp_path / "project"
    work.mkdir()
    asked = {"harness": harness, "model": "as configured", "effort": "", **asked}
    with starting(Owner(BUILTIN / harness), tmp_path) as owner:
        going = Talk(owner, work, agent=agent(**asked)).start(prompt="hello")
        owner.waits(lambda: owner.of("turn.printed"))
        going.result()
        assert owner.of("turn.printed")[0]["text"] == "warned"


@pytest.mark.parametrize("harness", ["devin", "grok"])
def test_what_a_cli_that_does_not_start_writes_is_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str
) -> None:
    """REQ-HRNDRV-034: before it answered the first it was asked, and as why its turn failed."""
    held = doubles_agents.standins(tmp_path, monkeypatch)
    dies = """
if sys.stdin.readline():
    print("it is not signed in", file=sys.stderr, flush=True)
    sys.exit(1)
"""
    held.install(harness, dies)
    work = tmp_path / "project"
    work.mkdir()
    asked = agent(harness=harness, model="as configured", effort="")
    with starting(Owner(BUILTIN / harness), tmp_path) as owner:
        why = Talk(owner, work, agent=asked).start(prompt="hello").refused()
        assert "it is not signed in" in str(why)
        said = owner.of("turn.printed")
        assert said
        assert {(one["turn_id"], one["text"]) for one in said} == {
            ("s1-t1", "it is not signed in")
        }


# ------------------------------------------------------------------ before a turn's answer


def test_lines_that_wait_are_told_before_the_answer(itself: Owner, work: Path) -> None:
    """REQ-HRNDRV-035."""
    owner = itself
    cli = Cli(owner, work)
    going = cli.begins()
    cli.stops_the_owner()
    cli.writes(b"a\nb\nthe third\n")
    cli.logged(b"the third")
    cli.lets_go()
    owner.reading.set()
    going.result()
    assert cli.printed() == [("s1-t1", one) for one in ("a", "b", "the third")]
    assert before_the_answer(owner, "s1-t1")


def test_no_line_names_a_turn_once_it_is_answered(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-035: of a CLI that writes on as its turn ends."""
    cli = Cli(owner, work)
    going = cli.begins()
    stops = threading.Event()

    def writes() -> None:
        for n in range(1_000_000):
            if stops.is_set():
                return
            cli.writes(b"%d\n" % n)

    writing = threading.Thread(target=writes)
    writing.start()
    try:
        cli.tells(3)
        cli.lets_go()
        going.result()
        owner.waits(lambda: cli.printed()[-1][0] is None)
    finally:
        stops.set()
        writing.join()
    told = [turn for turn, _ in cli.printed()]
    assert told == sorted(told, key=lambda one: one is None)
    heard = list(owner.heard)
    (answer,) = [
        at
        for at, (method, said) in enumerate(heard)
        if method == "answer" and said["id"] == going.id
    ]
    assert not any(
        method == "turn.printed" and said["turn_id"] for method, said in heard[answer:]
    )


# ---------------------------------------------------------------------- credentials struck


def test_the_key_of_the_account_is_struck(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-036."""
    cli = Cli(owner, work, account=account(ANTHROPIC_AUTH_TOKEN=KEY))
    cli.turn(b"401 for my-own-gateway-key\n")
    assert cli.printed() == [("s1-t1", "401 for [redacted]")]


def test_a_key_of_nobody_s_account_is_struck(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-036."""
    cli = Cli(owner, work)
    cli.turn(b"using ghp_" + b"aBcDeF" * 6 + b"\n")
    assert cli.printed() == [("s1-t1", "using [redacted]")]


def test_a_credential_where_the_line_is_cut_is_struck_whole(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-036, REQ-HRNDRV-037."""
    cli = Cli(owner, work, account=account(ANTHROPIC_AUTH_TOKEN=KEY))
    line = "x" * 65529 + " " + KEY
    cli.turn((line + " " * (70000 - len(line))).encode() + b"\n")
    ((_, text),) = cli.printed()
    assert not any(KEY[:n] in text for n in range(3, len(KEY)))
    whole = "x" * 65529 + " [redacted]" + " " * (70000 - len(line))
    left = len(whole) - LINE
    assert text == f"{whole[:LINE]}... ({left} more characters)"


#: Values of an account: one of several lines, two that overlap in what is written, one that
#: begins a key of nobody's, and one of less than is struck.
VALUES = {
    "ANTHROPIC_AUTH_TOKEN": KEY,
    "ONE_OF_LINES": "-----BEGIN-----\r\nMIIEpAIBAAKCAQEA7\n  indented-line\nshort\n",
    "OVERLAPS": "alpha-bravo-charlie",
    "OVERLAPPED": "charlie-delta-echo",
    "BEGINS_A_KEY": "ghp_begin",
    "SMALL": "true",
    "WIDE": "\u5bc6\u7801\u5bc6\u7801\u5bc6\u7801\u5bc6\u7801",
}
SECRETS = (
    KEY,
    "-----BEGIN-----",
    "MIIEpAIBAAKCAQEA7",
    "alpha-bravo-charlie",
    "charlie-delta-echo",
    "alpha-bravo-charlie-delta-echo",
    "ghp_beginAndGoesOnForAWhile",
    VALUES["WIDE"],
    "sk-" + "a1B2" * 9,
    "AIza" + "Sy09" * 8,
)
NOISE = (*"abcxyz019", "true", "short", "\u00e9", "\u4e2d", "\U0001f680", ".", " ", "#")


def _noise(by: random.Random, least: int, most: int) -> str:
    return "".join(by.choices(NOISE, k=by.randint(least, most)))


def test_no_credential_is_told_wherever_it_stands(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-036: at any place of a line, however the line comes, and where it is cut."""
    by = random.Random(54)  # noqa: S311 -- the same again each time
    cli = Cli(owner, work, account=account(**VALUES))
    going = cli.begins()
    written: list[str] = []
    told: list[str] = []
    for n in range(400):
        # One in ten is long enough for a credential to stand where the line is cut.
        lead = _noise(by, 0, 60)
        if n % 10 == 0:
            lead = "." * (LINE - by.randint(0, 60)) + lead
        line, struck = lead, lead
        for _ in range(by.randint(1, 4)):
            after = _noise(by, 0, 30)
            line += f" {by.choice(SECRETS)} {after}"
            struck += f" [redacted] {after}"
        written.append(line)
        more = len(struck) - LINE
        cut = f"{struck[:LINE]}... ({more} more characters)" if more > 0 else struck
        told.append(cut)
    whole = "\n".join(written).encode() + b"\n"
    pieces: list[bytes] = []
    at = 0
    while at < len(whole):
        size = by.choice((1, 7, 100, 4096, 8191, 8192, 65536))
        pieces.append(whole[at : at + size])
        at += size
    cli.writes(*pieces)
    said = [text for _, text in cli.tells(len(told))]
    cli.lets_go()
    going.result()
    for is_, was in zip(said, told, strict=True):
        assert is_ == was


# ----------------------------------------------------------------------------- bounds


def test_a_line_longer_than_the_bound_is_cut(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-037."""
    cli = Cli(owner, work)
    cli.turn(b"x" * 70000 + b"\n")
    cut = "x" * LINE + "... (4464 more characters)"
    assert cli.printed() == [("s1-t1", cut)]


def test_a_line_as_long_as_the_bound_is_whole(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-037: in characters, whatever each takes."""
    cli = Cli(owner, work)
    cli.turn(b"x" * LINE + b"\n" + "\u4e2d".encode() * LINE + b"\n")
    assert [text for _, text in cli.printed()] == ["x" * LINE, "\u4e2d" * LINE]


@pytest.mark.parametrize(
    ("line", "count", "kept"),
    [("line {n}", 1500, LINES), ("{n:050000}", 40, WAITING // 50000)],
    ids=["lines", "characters"],
)
def test_the_oldest_of_too_many_lines_that_wait_are_left_out(
    itself: Owner, work: Path, line: str, count: int, kept: int
) -> None:
    """REQ-HRNDRV-038."""
    owner = itself
    cli = Cli(owner, work)
    going = cli.begins()
    cli.stops_the_owner()
    lines = [line.format(n=n) for n in range(count)]
    cli.writes("\n".join(lines).encode() + b"\n")
    cli.logged(lines[-1].encode()[-60:])
    cli.lets_go()
    owner.reading.set()
    going.result()
    left = f"... ({count - kept} lines left out)"
    assert cli.printed() == [("s1-t1", one) for one in (left, *lines[-kept:])]
    assert before_the_answer(owner, "s1-t1")


def _within(does: Callable[[], object], seconds: float) -> None:
    """Has something done that is not to wait for ever."""
    doing = threading.Thread(target=does, daemon=True)
    doing.start()
    doing.join(seconds)
    assert not doing.is_alive(), "it is kept waiting"


def test_a_cli_is_never_kept_waiting(itself: Owner, work: Path) -> None:
    """REQ-HRNDRV-039."""
    owner = itself
    cli = Cli(owner, work)
    going = cli.begins()
    cli.stops_the_owner()
    line = b"." * 1023 + b"\n"
    _within(lambda: cli.writes(line * (10485760 // len(line))), 60)
    cli.writes(b"the last\n")
    cli.logged(b"the last")  # and none is still in the pipe of the CLI
    cli.lets_go()
    assert not going.done
    owner.reading.set()
    assert "0" in going.result()["text"]
    assert cli.printed()[0][1].endswith(" lines left out)")
    assert cli.printed()[-1] == ("s1-t1", "the last")
    assert sum(len(text) for _, text in cli.printed()[1:]) <= WAITING


def test_a_session_that_closes_has_told_all_its_cli_wrote(
    owner: Owner, work: Path
) -> None:
    """REQ-HRNDRV-034: and none of a session comes once it is closed."""
    cli = Cli(owner, work)
    cli.turn(b"in it\n")
    cli.writes(b"%s" % os.linesep.join(str(n) for n in range(500)).encode())
    owner.call("session.close", session_id="s1")
    said = [text for _, text in cli.printed()]
    assert said == ["in it", *map(str, range(500))]


def test_an_owner_that_goes_leaves_no_driver_for_its_last_lines(
    itself: Owner, work: Path
) -> None:
    """REQ-HRNDRV-039: with lines that wait, and one the CLI left that may write more."""
    owner = itself
    cli = Cli(owner, work)
    lasts = "sleep 600 2>/proc/$PPID/fd/2 >/dev/null </dev/null & echo $! > left"
    cli.runs(lasts)
    cli.begins()
    cli.stops_the_owner()
    cli.writes(b"it waits\n" * 2000)
    try:
        owner.goes()
        assert owner.process.wait(12) == 0
    finally:
        left = int((work / "left").read_text())
        with contextlib.suppress(ProcessLookupError):
            os.kill(left, signal.SIGKILL)


def test_a_line_is_no_event_of_its_turn(owner: Owner, work: Path) -> None:
    """REQ-HRNDRV-034: what is told so is told in no other way."""
    cli = Cli(owner, work)
    cli.turn(b"warned\n")
    assert not any("warned" in text for _, text in owner.events("s1-t1"))
