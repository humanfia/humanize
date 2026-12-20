from __future__ import annotations

import itertools
import json
import time
import types
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from hmz.runtime.tracing import profile
from hmz.runtime.tracing.profile import (
    FLOW_PROFILE,
    PROFILE,
    Frame,
    Process,
    Profiler,
    Sample,
    Sampler,
    Thread,
    frames,
    read,
    samples,
)
from tests.unit.runtime.tracing.logs import jsonl

if TYPE_CHECKING:
    from pathlib import Path

NOW = 1_000.0


def line(pid: int, began: float, **extra: Any) -> dict[str, Any]:
    return {
        "event": "ran",
        "pid": pid,
        "ppid": 1,
        "name": f"p{pid}",
        "began": began,
        **extra,
    }


def test_label_names_the_program_and_which_one() -> None:
    assert Process(7, 1, "make", (), 0.0, 1.0).label == "make · 7"


def test_read_takes_the_last_word_on_each_program(tmp_path: Path) -> None:
    path = jsonl(
        tmp_path / PROFILE,
        [
            line(2, 20.0, argv=["b", 1], ended=21.0),
            line(1, 10.0, ended=11.0, threads=[[1, 10.0, 11.0, 0.5], [9, 9]]),
            line(1, 10.0, ended=15.0, event="left"),
            "{torn",
            "[1]",
            {"pid": 3},  # no start
            {"pid": "x", "began": 1.0},
        ],
    )
    assert read(path) == read(tmp_path)  # the epic that holds it reads the same
    first, second = read(path)
    assert first == Process(1, 1, "p1", (), 10.0, 15.0)
    assert second == Process(2, 1, "p2", ("b", "1"), 20.0, 21.0)


def test_read_keeps_threads_whole(tmp_path: Path) -> None:
    jsonl(tmp_path / PROFILE, [line(1, 10.0, threads=[[1, 10.0, 11.0, 0.5], [2, 3]])])
    [one] = read(tmp_path)
    assert one.threads == (Thread(1, 10.0, 11.0, 0.5),)
    assert one.ended == 10.0  # never said to have ended: ended where it began


def test_read_lines_starts_up_with_the_clock(tmp_path: Path) -> None:
    jsonl(
        tmp_path / PROFILE,
        [
            line(1, 10.0, seen=10.4, ended=30.0),
            line(2, 20.0, seen=20.3, ended=20.1),  # smallest gap, 0.3
            line(3, 25.0, ended=26.0),  # never seen sampled: left alone
        ],
    )
    held = {one.pid: one for one in read(tmp_path)}
    assert held[1].began == pytest.approx(10.3)
    assert held[2].began == 20.1  # no later than it ended
    assert held[3].began == 25.0


def test_read_does_not_move_starts_backwards(tmp_path: Path) -> None:
    jsonl(tmp_path / PROFILE, [line(1, 10.0, seen=9.0, ended=12.0)])
    assert read(tmp_path)[0].began == 10.0


def test_read_of_no_profile_is_nothing(tmp_path: Path) -> None:
    assert read(tmp_path) == []
    assert read(tmp_path / "missing.jsonl") == []


class FakeThread(types.SimpleNamespace):
    id: int
    user_time: float
    system_time: float


class FakeProcess:
    def __init__(
        self,
        pid: int,
        *,
        threads: bool = True,
        gone: bool = False,
        parent: int = 1,
        began: float | None = None,
    ) -> None:
        self.pid = pid
        self.has_threads = threads
        self.gone = gone
        self.parent = parent
        self.began = NOW - pid if began is None else began

    def create_time(self) -> float:
        if self.gone:
            raise psutil.NoSuchProcess(self.pid)
        return self.began

    def ppid(self) -> int:
        return self.parent

    def name(self) -> str:
        return f"proc{self.pid}"

    def cmdline(self) -> list[str]:
        return [f"proc{self.pid}", "--flag"]

    def threads(self) -> list[FakeThread]:
        if not self.has_threads:
            raise NotImplementedError
        return [FakeThread(id=self.pid, user_time=1.0, system_time=0.5)]


def fake_psutil(
    monkeypatch: pytest.MonkeyPatch, sightings: list[list[FakeProcess]]
) -> None:
    """Each look under the root sees the next of `sightings`, then the last one forever."""
    looks = iter(sightings)
    last: list[list[FakeProcess]] = [[]]

    class Root:
        def __init__(self, pid: int | None) -> None:
            assert pid == 1

        def children(self, *, recursive: bool) -> list[FakeProcess]:
            assert recursive
            last[0] = next(looks, last[0])
            return last[0]

    monkeypatch.setattr(
        profile, "psutil", types.SimpleNamespace(Process=Root, Error=psutil.Error)
    )
    monkeypatch.setattr(profile, "time", types.SimpleNamespace(time=lambda: NOW))
    # A platform that says a program's threads, whichever this test runs on.
    monkeypatch.setattr(profile, "sys", types.SimpleNamespace(platform="linux"))


def written(path: Path) -> list[tuple[str, int]]:
    return [
        (said["event"], said["pid"])
        for said in map(json.loads, path.read_text().splitlines())
    ]


def test_profiler_writes_what_ran_and_when_it_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stays, goes = FakeProcess(3), FakeProcess(5, threads=False)
    # nothing under the root as sampling begins, which is the first look
    fake_psutil(monkeypatch, [[], [stays, goes, FakeProcess(9, gone=True)], [stays]])
    at = tmp_path / "epic" / PROFILE
    profiler = Profiler(at, root=1)
    profiler.start()
    profiler.start()  # already sampling: nothing more
    profiler.stop()

    assert written(at) == [("ran", 3), ("ran", 5), ("left", 5), ("left", 3)]
    said = json.loads(at.read_text().splitlines()[0])
    assert (said["began"], said["seen"]) == (NOW - 3, NOW)
    held = {one.pid: one for one in read(at)}
    assert set(held) == {3, 5}
    # read back, each start is moved by the smallest gap between starting and being seen
    assert held[3] == Process(
        pid=3,
        ppid=1,
        name="proc3",
        argv=("proc3", "--flag"),
        began=NOW,
        ended=NOW,
        threads=(Thread(3, NOW, NOW, 1.5),),
        seen=NOW,
    )
    assert held[5].threads == ()
    assert held[5].began == NOW - 2


def test_profiler_leaves_out_what_was_running_before_it_began(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # under the root already: two programs, and one that goes as it is looked at
    old, gone = FakeProcess(3), FakeProcess(4)
    # started since: by the old one, by the run, and by what the run started -- and one
    # given the pid of a program that was there before, which is another program
    theirs, ours, under = (
        FakeProcess(5, parent=3),
        FakeProcess(7),
        FakeProcess(8, parent=7),
    )
    again = FakeProcess(4, began=NOW)
    fake_psutil(
        monkeypatch,
        [
            [old, gone, FakeProcess(6, gone=True)],
            [old, theirs, ours, under, again, FakeProcess(9, gone=True)],
            [old],
        ],
    )
    at = tmp_path / PROFILE
    profiler = Profiler(at, root=1)
    profiler.start()
    profiler.stop()

    ran = [("ran", 7), ("ran", 8), ("ran", 4)]
    assert written(at) == [*ran, ("left", 7), ("left", 8), ("left", 4)]


class Running(FakeProcess):
    """A program that runs a line of its own choosing, which may change, or not be read."""

    def __init__(self, line: list[str] | None) -> None:
        super().__init__(7, began=NOW - 1)
        self.line = line

    def name(self) -> str:
        if self.line is None:
            raise psutil.AccessDenied(self.pid)
        return self.line[0] if self.line else "python"

    def cmdline(self) -> list[str]:
        if self.line is None:
            raise psutil.AccessDenied(self.pid)
        return self.line


@pytest.mark.parametrize(
    ("first", "later", "named"),
    [
        # Forked and not yet exec'd as it is first seen: named after what forked it, then
        # after the program it runs.
        (["python", "-c", "fork"], ["sleep", "60"], ("sleep", ("sleep", "60"))),
        # A line that reads empty since, as a zombie's does, or that cannot be read at all,
        # leaves the last one that was read.
        (["sleep", "60"], [], ("sleep", ("sleep", "60"))),
        (["sleep", "60"], None, ("sleep", ("sleep", "60"))),
    ],
)
def test_profiler_names_a_program_after_the_line_it_runs_last(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    first: list[str],
    later: list[str] | None,
    named: tuple[str, tuple[str, ...]],
) -> None:
    # The same program throughout: one pid, one start.
    fake_psutil(monkeypatch, [[], [Running(first)], [Running(later)]])
    at = tmp_path / PROFILE
    profiler = Profiler(at, every=0.01, root=1)
    profiler.start()
    # Seen once as it first was; stopping looks once more, as it is now.
    deadline = time.monotonic() + 30
    while not (at.exists() and at.read_text()) and time.monotonic() < deadline:
        time.sleep(0.01)
    profiler.stop()

    (held,) = read(at)
    assert (held.name, held.argv) == named
    assert (held.pid, held.seen) == (7, NOW)


def test_profiler_with_nothing_under_it_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Gone:
        def __init__(self, pid: int | None) -> None:
            raise psutil.NoSuchProcess(pid or 0)

    monkeypatch.setattr(
        profile, "psutil", types.SimpleNamespace(Process=Gone, Error=psutil.Error)
    )
    at = tmp_path / PROFILE
    profiler = Profiler(at, root=1)
    profiler.start()
    profiler.stop()
    profiler.stop()  # stopping twice is harmless
    assert not at.exists()
    assert read(at) == []


def _spinning(seconds: float) -> None:
    """Holds the processor, in a frame of its own, for a sampler to find."""
    until = time.perf_counter() + seconds
    while time.perf_counter() < until:
        pass


def test_sampler_writes_where_the_flow_was_and_for_how_long(tmp_path: Path) -> None:
    at = tmp_path / "epic" / FLOW_PROFILE
    sampler = Sampler(at, interval=0.0005)

    sampler.start()
    _spinning(0.05)
    sampler.stop()

    held = samples(at.parent)
    assert held
    assert all(one.dt > 0 and one.stack for one in held)
    assert [one.t for one in held] == sorted(one.t for one in held)
    # One line per stretch: the same stack twice running is one line, not two.
    assert all(a.stack != b.stack for a, b in itertools.pairwise(held))
    # Where sampling was started from is left off the top: the test's own frame is not.
    here = next(one for one in held if "_spinning" in one.stack[0])
    assert here.stack[0] == (
        f"_spinning {__file__}:{_spinning.__code__.co_firstlineno}"
    )


def test_sampler_that_cannot_stop_writes_nothing(tmp_path: Path) -> None:
    sampler = Sampler(tmp_path / FLOW_PROFILE)

    sampler.stop()  # never started, which pyinstrument refuses

    assert not (tmp_path / FLOW_PROFILE).exists()


def test_samples_skip_what_is_not_one(tmp_path: Path) -> None:
    path = jsonl(
        tmp_path / FLOW_PROFILE,
        [
            {"t": 2.0, "dt": 1.0, "stack": ["b x:1"]},
            {"t": 1.0, "dt": 1.0, "stack": ["a x:1"]},
            {"t": "never", "dt": 1.0, "stack": []},
            {"dt": 1.0},
        ],
    )

    assert samples(path) == [
        Sample(1.0, 1.0, ("a x:1",)),
        Sample(2.0, 1.0, ("b x:1",)),
    ]
    assert samples(tmp_path / "nowhere") == []


def test_frames_merge_what_stayed_and_nest_what_it_called() -> None:
    held = [
        Sample(0.0, 1.0, ("main", "load")),
        Sample(1.0, 1.0, ("main", "ask", "[await]")),
        Sample(2.0, 1.0, ("main", "ask", "parse")),
        Sample(3.0, 1.0, ("main", "load")),
        Sample(4.0, 1.0, ("other",)),
        # Nothing sampled between: the same frame again is another stretch of it.
        Sample(9.0, 1.0, ("other",)),
    ]

    assert frames(held) == [
        Frame("main", 0.0, 4.0, 0),
        Frame("load", 0.0, 1.0, 1),
        Frame("ask", 1.0, 3.0, 1),
        Frame("[await]", 1.0, 2.0, 2),
        Frame("parse", 2.0, 3.0, 2),
        Frame("load", 3.0, 4.0, 1),
        Frame("other", 4.0, 5.0, 0),
        Frame("other", 9.0, 10.0, 0),
    ]
