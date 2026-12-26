"""Terminals under several frontends: what each is told, held against what was printed.

A terminal's whole output is known by its place (`program.py`), so whatever a frontend is told is
looked up in it: what is kept for one that comes back is the last of what was printed until then,
and what follows is told from there on, in order, none of it twice. Only one that is a mebibyte
behind while another draws may miss any, and then what is older; and anybody of one being closed.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import signal
import time
from typing import TYPE_CHECKING, Any

import program
from frontend import BOUND, Frontend

if TYPE_CHECKING:
    import random
    from collections.abc import Callable
    from pathlib import Path

CHUNK, CREDIT, KEPT = 64 << 10, 1 << 20, 256 << 10
#: Of how many bytes a place is known by what they are.
TELLING = 64
#: How many seconds what is killed may take to be gone.
GOING = 10.0


def runs(pid: int) -> bool:
    try:
        said = open(f"/proc/{pid}/stat").read()  # noqa: PTH123, SIM115
    except OSError:
        return False
    return said.rpartition(")")[2].split()[0] not in "ZX"


class Term:
    """A terminal: what was typed at it, and all it can have printed."""

    def __init__(self, ident: str, logs: Path) -> None:
        self.id, self._logs = ident, logs
        self.pid = 0
        self.first = b""
        self.asked = 0  # how much it was told to print
        self.typed: set[str] = set()  # what it was typed for certain, by its id
        self.sizes: set[tuple[int, int]] = set()
        self.children: list[int] = []
        #: What it may be told to have ended with, once it may have; whether that is by now.
        self.ends: set[int] = set()
        self.is_deaf = self.closing = self.closed = False
        #: Whether several have looked at it at once.
        self.shared = False
        #: How far it is known to have printed.
        self.seen = 0

    @property
    def most(self) -> int:
        return len(self.first) + self.asked

    def printed(self, start: int, end: int) -> bytes:
        """What it prints from one place to another."""
        mark = len(self.first)
        rest = program.lines(self.pid, max(start - mark, 0), max(end - mark, 0))
        return self.first[start:end] + rest

    def place(self, data: bytes) -> int:
        """Where some of what it printed ends, which says itself where it stands."""
        at = data.index(b"\r\n") + 2
        if at + 8 > len(data):
            return -1
        with contextlib.suppress(ValueError):
            line = int(data[at : at + 8]) - self.pid * 7919 % 1_000_000
            start = len(self.first) + line * program.LINE - at
            return start + len(data) if start >= 0 else -1
        return -1

    def notes(self) -> list[dict[str, Any]]:
        try:
            said = (self._logs / str(self.pid)).read_bytes()
        except FileNotFoundError:
            return []
        # But for one it is still writing.
        return [json.loads(line) for line in said.split(b"\n")[:-1]]


class View:
    """A terminal as one frontend is told it, from when it came to it until it goes or returns."""

    def __init__(
        self, seat: Seat, term: Term, number: int, before: View | None
    ) -> None:
        self.seat, self.term, self.number, self.before = seat, term, number, before
        self.since = term.seen  # how far anybody was told when it was asked for
        self.at: int | None = None  # how far it is told, or None until it is answered
        #: Where else it may stand: a byte or two before the answer can fit both looks.
        self.others: list[int] = []
        self.acked = self.start = 0
        self.lost = b""  # what came after a gap, until it says where it stands
        self.exits: list[int] = []
        #: What came between asking for the terminal and the answer: the last look's, or this one's.
        self.between: list[dict[str, Any]] = []
        self.refused = False

    @property
    def is_told_all(self) -> bool:
        return self.term.most in (self.at, *self.others)

    @property
    def unacked(self) -> int:
        return (self.at or 0) - self.start + len(self.lost) - self.acked

    def answered(self, said: dict[str, Any]) -> None:
        term = self.term
        if "error" in said:
            no = f"There is no terminal {term.id}."
            assert said["error"]["message"] == no, said
            assert term.closing or term.ends, f"{term.id} is not to be found: {said}"
            self.refused = True
            if self.before is not None:
                # Whoever looked at it already goes on doing so.
                self.seat.views[term.id] = self.before
            for message in self.between:
                assert self.before is not None, message
                self.before.hears(message)
            return
        replay = base64.b64decode(said["replay"])
        if term.closing:
            # What it printed last may have been dropped, but its end is told this look as well.
            self.at = self.start = term.most
            ends = [one for one in self.between if one["type"] == "term_exit"]
            for message in ends[-1:]:
                self.hears(message)
            return
        if term.pid:
            whole = len(replay) < KEPT
            self.at = len(replay) if whole else term.place(replay)
            assert len(replay) <= KEPT, len(replay)
            assert self.at <= term.most, (self.at, term.most)
            assert replay == term.printed(self.at - len(replay), self.at), (
                "another replay"
            )
            assert self.at >= self.since, (
                f"replayed to {self.at}, of {self.since} told before"
            )
        else:
            assert replay == b"", replay
            self.at = 0
        self.start = self.at
        # What the last look was told until it was over comes first, and is in the replay.
        between, self.between = self.between, []
        cuts = [n for n in range(len(between), -1, -1) if self._splits(between, n)]
        assert cuts, f"{term.id}: what came before the answer is of no look"
        for message in between[cuts[0] :]:
            self.hears(message)
        for cut in cuts[1:]:
            data = (base64.b64decode(one.get("data", "")) for one in between[cut:])
            self.others.append(self.start + sum(map(len, data)))

    def _splits(self, between: list[dict[str, Any]], cut: int) -> bool:
        """Whether so many of these messages end the last look, and the rest begin this one."""
        assert self.at is not None
        places = [self.before.at if self.before else None, self.at]
        ends = 0
        for n, message in enumerate(between):
            at = places[n >= cut]
            if message["type"] == "term_exit":
                ends += n >= cut
                continue
            data = base64.b64decode(message["data"])
            if at is None or (n < cut and at + len(data) > self.at):
                return False
            if data != self.term.printed(at, at + len(data)):
                return False
            places[n >= cut] = at + len(data)
        # Its end is told this look as well, though it was told the last one.
        return ends == any(one["type"] == "term_exit" for one in between)

    def hears(self, message: dict[str, Any]) -> None:
        term = self.term
        if self.at is None:
            self.between.append(message)
            return
        assert not self.exits, (
            f"{term.id} is told of after its end: {str(message)[:200]}"
        )
        if message["type"] == "term_exit":
            assert term.closing or term.ends, f"{term.id} ended by itself: {message}"
            status = message["status"]
            assert status in term.ends, f"{term.id} ended with {status} of {term.ends}"
            self.exits.append(status)
            return
        data = base64.b64decode(message["data"])
        assert 0 < len(data) <= CHUNK, len(data)
        if not term.pid:
            # The first there is of it says who it is.
            term.first += data
            self.at += len(data)
            if b"\n" in term.first:
                line = term.first[: term.first.index(b"\n") + 1]
                term.pid = int(line[1:])
                rest, term.first = term.first, line
                assert rest == term.printed(0, len(rest)), rest[:200]
                term.seen = len(rest)
            return
        if term.closing:
            # It is read on, whoever has room, and dropped where it holds up the end.
            self.start -= len(data)
            assert self.unacked <= CREDIT, f"{self.unacked} bytes not acknowledged"
            return
        if self.others:
            stands = [
                at + len(data)
                for at in (self.at, *self.others)
                if data == term.printed(at, at + len(data))
            ]
            # Where it fits none of them, something was lost.
            self.at = stands[0] - len(data) if stands else self.at
            self.others = stands[1:]
        end = self.at + len(data)
        if not self.lost and data == term.printed(self.at, end):
            self.at = end
        else:
            behind = term.most - self.start - self.acked
            what = (
                f"{term.id} at {self.at}, {behind} behind: {data[:80]!r}, and not "
                f"{term.printed(self.at, self.at + 80)!r}"
            )
            assert term.shared, what
            assert behind >= CREDIT, what
            self.lost += data
            if len(self.lost) >= TELLING:
                at = term.place(self.lost)
                assert at - len(self.lost) >= self.at, "what was told is told again"
                assert self.lost == term.printed(at - len(self.lost), at), (
                    "it prints that not"
                )
                self.start += at - len(self.lost) - self.at
                self.at, self.lost = at, b""
        assert self.unacked <= CREDIT, f"{self.unacked} bytes not acknowledged"
        assert self.at <= term.most, (self.at, term.most)
        term.seen = max(term.seen, self.at)


class Seat:
    """A frontend that is attached to the host, and what it looks at."""

    def __init__(self, room: Room, name: str) -> None:
        self.name = name
        self.frontend = Frontend(room.sock, name)
        said = self.frontend.does("epic.attach", **room.host, replay=False)
        self.sub = said["sub"]
        self.frontend.told(self.sub, "live")
        self.views: dict[str, View] = {}
        self.gone = False
        self._read = len(self.frontend.log)

    def reads(self) -> None:
        """Takes in what came since."""
        log = self.frontend.log
        while self._read < len(log):
            of, said = log[self._read]
            self._read += 1
            if of is None:
                for view in list(self.views.values()):
                    if view.number == said and view.at is None:
                        view.answered(self.frontend.answer(said))
            elif of == self.sub and said["type"] in ("term", "term_exit"):
                assert not self.gone, (
                    f"{self.name} has let go, and is told {str(said)[:200]}"
                )
                self.views[said["term"]].hears(said)


class Room:
    """One sequence: the terminals it opened, whoever looks at them, and what was done."""

    def __init__(
        self,
        sock: Path,
        host: dict[str, str],
        env: str,
        logs: Path,
        chance: random.Random,
    ) -> None:
        self.sock, self.host, self.env, self.logs = sock, host, env, logs
        self.chance = chance
        self.did: list[str] = []
        self.seats: list[Seat] = []
        self.terms: list[Term] = []
        self._numbers = 0
        self._waits: list[Callable[[], None]] = []

    # -- what is done, each of which answers what waits for its end

    def comes(self) -> None:
        self._numbers += 1
        self.seats.append(Seat(self, f"f{self._numbers}"))
        self.did.append(f"{self.seats[-1].name} comes")

    def leaves(self, seat: Seat, *, cut: bool) -> None:
        self.did.append(f"{seat.name} {'is cut off' if cut else 'detaches'}")
        self.seats.remove(seat)
        if cut:
            seat.frontend.close()
            return
        seat.frontend.does("epic.detach", sub=seat.sub)
        seat.reads()
        seat.gone = True
        seat.frontend.does("hosts.list")
        seat.reads()
        seat.frontend.close()

    def opens(self, seat: Seat) -> None:
        cols, rows = self.chance.randint(20, 200), self.chance.randint(5, 60)
        said = seat.frontend.does(
            "env.term.open", sub=seat.sub, env=self.env, cols=cols, rows=rows
        )
        self.did.append(f"{seat.name} opens {said['term']}")
        term = Term(said["term"], self.logs)
        term.sizes = {(cols, rows)}
        self.terms.append(term)
        view = seat.views[term.id] = View(seat, term, -1, None)
        view.at = 0
        assert said["replay"] == "", said
        self._until(lambda: term.pid and term.notes(), f"{term.id} starts")

    def looks(self, seat: Seat, term: Term) -> None:
        cols, rows = self.chance.choice(
            [*term.sizes, (self.chance.randint(20, 200), 33)]
        )
        self.did.append(f"{seat.name} looks at {term.id} as {cols}x{rows}")
        before = seat.views.get(term.id)
        if before is not None and before.at is None:
            self.answers()
        seat.reads()
        before = seat.views.get(term.id)
        term.shared |= any(
            term.id in one.views for one in self.seats if one is not seat
        )
        number = seat.frontend.asks(
            "env.term.open",
            sub=seat.sub,
            env=self.env,
            cols=cols,
            rows=rows,
            term=term.id,
        )
        view = seat.views[term.id] = View(seat, term, number, before)
        self._sizes(term, (cols, rows))
        self._waits.append(
            lambda: self._until(
                lambda: view.at is not None or view.refused,
                f"{seat.name} sees {term.id}",
            )
        )

    def _sizes(self, term: Term, size: tuple[int, int]) -> None:
        """Of those asked for at once any may be the last."""
        term.sizes = {*term.sizes, size} if self._waits else {size}

    def sizes(self, seat: Seat, term: Term) -> None:
        size = self.chance.randint(1, 300), self.chance.randint(1, 100)
        self.did.append(f"{seat.name} resizes {term.id} to {size}")
        self._sizes(term, size)
        self._asks(seat, term, "resize", cols=size[0], rows=size[1])

    def types(self, seat: Seat, term: Term, text: str) -> None:
        self._numbers += 1
        ident = f"i{self._numbers}"
        self.did.append(f"{seat.name} types at {term.id}: {ident} {text[:40]}")
        data = base64.b64encode(f"{ident} {text}\n".encode()).decode()
        if not term.ends and not term.closing:
            term.typed.add(ident)
        self._asks(seat, term, "input", data=data)

    def prints(self, seat: Seat, term: Term) -> None:
        sizes = (1, 30, 5000, 70_000, 70_000, 300_000, 1_500_000)
        size = self.chance.choice(sizes)
        term.asked += size
        self.types(seat, term, f"print {size}")

    def ends(self, seat: Seat, term: Term) -> None:
        """Has its program end: by itself, by a signal it sends itself, or one another sends it."""
        self.answers()
        how = self.chance.choice(("exit", "exit", "kill", "sent"))
        if how == "exit":
            status = self.chance.choice((0, 7, 137, 255))
            self.types(seat, term, f"exit {status}")
            term.ends.add(status)
            return
        by = self.chance.choice((signal.SIGHUP, signal.SIGTERM, signal.SIGKILL))
        if how == "kill":
            self.types(seat, term, f"kill {int(by)}")
        else:
            self.settles()
            by = signal.SIGKILL if term.is_deaf else by
            self.did.append(f"{term.id} is sent {by.name}")
            os.kill(term.pid, by)
        term.ends.add(128 + by)

    def deafens(self, seat: Seat, term: Term) -> None:
        term.is_deaf = True
        self.types(seat, term, "deaf")

    def forks(self, seat: Seat, term: Term) -> None:
        self.types(seat, term, "child")
        self.settles()
        term.children = [one["child"] for one in term.notes() if "child" in one]

    def draws(self, seat: Seat, term: Term, part: float = 1.0) -> None:
        view = seat.views[term.id]
        if view.at is None or view.refused or not view.unacked:
            return
        some = max(1, int(view.unacked * part))
        view.acked += some
        self._asks(seat, term, "ack", bytes=some)

    def closes(self, seat: Seat, term: Term) -> None:
        self.did.append(f"{seat.name} closes {term.id}")
        term.closing = True
        term.ends.add(137)
        self._asks(seat, term, "close")

        def closed() -> None:
            term.closed = True

        self._waits.append(closed)

    def _asks(self, seat: Seat, term: Term, method: str, **said: Any) -> None:
        number = seat.frontend.asks(
            f"env.term.{method}", sub=seat.sub, term=term.id, **said
        )

        def answered() -> None:
            answer = seat.frontend.answer(number)
            if "error" in answer:
                no = f"There is no terminal {term.id}."
                assert answer["error"]["message"] == no, (method, answer)
                assert term.closing or term.ends, (method, answer)

        self._waits.append(answered)

    # -- what holds

    def answers(self) -> None:
        """Waits for the answers to all that was asked."""
        while self._waits:
            self._waits.pop(0)()
        self._reads()

    def _reads(self) -> None:
        for seat in self.seats:
            seat.reads()

    def _until(self, holds: Callable[[], object], what: str) -> None:
        until = time.monotonic() + BOUND
        self._reads()
        while not holds():
            assert time.monotonic() < until, f"it hangs: {what}"
            if self.seats:
                self.seats[0].frontend.rests(0.002)
            else:
                time.sleep(0.002)
            self._reads()

    def _views(self, term: Term) -> list[View]:
        there = [seat.views[term.id] for seat in self.seats if term.id in seat.views]
        return [view for view in there if not view.refused]

    def settles(self) -> None:
        """Has everybody draw all there is, and waits until everything typed has been done."""
        self.answers()
        for term in self.terms:
            if term.closed:
                self._until(
                    lambda term=term: all(one.exits for one in self._views(term)),
                    f"the end of {term.id}, closed, is told",
                )
                continue

            def is_over(term: Term = term) -> bool:
                for seat in self.seats:
                    if term.id in seat.views:
                        self.draws(seat, term)
                self.answers()
                views = self._views(term)
                if term.ends and not self._held(term):
                    return all(one.exits for one in views)
                heard = {one.get("id") for one in term.notes()}
                return term.typed <= heard and all(one.is_told_all for one in views)

            self._until(is_over, f"{term.id} is told whole")
            views = self._views(term)
            assert all(one.is_told_all for one in views), (
                f"{term.id} ended at {[one.at for one in views]}, of {term.most}"
            )
            for one in views:
                one.at, one.others = term.most, []

    @staticmethod
    def _held(term: Term) -> bool:
        """Whether a job of its own still has the terminal."""
        return any(runs(one) for one in term.children)

    def sized(self, seat: Seat, term: Term) -> None:
        """Its program, and the list, say the size last asked for."""
        self.settles()
        self.types(seat, term, "size")
        self.settles()
        size = next(one["size"] for one in reversed(term.notes()) if "size" in one)
        assert tuple(size) in term.sizes, (term.id, size, term.sizes)
        listed = seat.frontend.does("env.term.list", sub=seat.sub, env=self.env)[
            "terms"
        ]
        (one,) = [one for one in listed if one["term"] == term.id]
        assert [one["cols"], one["rows"], one["alive"]] == [*size, True], (one, size)
        term.sizes = {(size[0], size[1])}

    def over(self) -> None:
        """Closes everything, after which nothing is told, listed or left running."""
        self.settles()
        if not self.seats:
            self.comes()
        seat = self.chance.choice(self.seats)
        for term in self.terms:
            if not term.closed:
                self.closes(seat, term)
        self.settles()
        listed = seat.frontend.does("env.term.list", sub=seat.sub, env=self.env)[
            "terms"
        ]
        left = {one["term"] for one in listed} & {one.id for one in self.terms}
        assert not left, f"closed and listed: {left}"
        until = time.monotonic() + GOING
        for term in self.terms:
            for pid in (term.pid, *term.children):
                while runs(pid):
                    assert time.monotonic() < until, (
                        f"{pid} of {term.id} still runs, a job of it: {pid != term.pid}"
                    )
                    time.sleep(0.005)
        self._reads()
        for one in self.seats:
            for term in self.terms:
                view = one.views.get(term.id)
                assert view is None or view.refused or len(view.exits) == 1, term.id

    def goes(self) -> None:
        """Lets go of every frontend."""
        for seat in self.seats:
            seat.frontend.close()


def steps(room: Room) -> None:
    """Does a sequence at random."""
    chance = room.chance
    most = chance.randint(1, 4)
    room.comes()
    room.opens(room.seats[0])
    for _ in range(chance.randint(4, 28)):
        if not room.seats or (len(room.seats) < most and chance.random() < 0.3):
            room.comes()
        seat = chance.choice(room.seats)
        live = [one for one in room.terms if not one.closed and not one.ends]
        if not live or (len(room.terms) < 3 and chance.random() < 0.1):
            room.opens(seat)
            continue
        term = chance.choice(live)
        seen = [one for one in room.terms if one.id in seat.views and not one.closed]
        does = chance.choices(
            ("prints", "looks", "draws", "sizes", "says", "sized", "leaves", "ends", "closes",
             "deafens", "forks", "settles", "late"),
            (30, 20, 12, 6, 6, 4, 8, 4, 3, 3, 3, 6, 3),
        )[0]  # fmt: skip
        if does == "leaves":
            room.answers()
            room.leaves(seat, cut=chance.random() < 0.4)
        elif does == "draws":
            if seen:
                room.draws(seat, chance.choice(seen), chance.choice((0.1, 0.5, 1.0)))
        elif does == "says":
            many = chance.choice((1, 40, 9000))
            text = "says " + "\xe9\u6f22" * many
            if many < 1000:
                room.types(seat, term, text)
                continue
            # Longer than a terminal takes at once, so by itself: its program is to read it.
            room.settles()
            room.types(seat, term, text)
            room.answers()
        elif does == "settles":
            room.settles()
        elif does == "late":
            # One that has ended, or was closed, is asked for.
            if gone := [one for one in room.terms if one.closed or one.ends]:
                room.looks(seat, chance.choice(gone))
        else:
            getattr(room, does)(seat, term)
        # Some are asked at once, by one or several.
        if chance.random() < 0.6:
            room.answers()
    room.over()
