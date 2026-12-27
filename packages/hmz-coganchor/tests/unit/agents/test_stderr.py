"""What reads a session's process's standard error, and who is told each line of it."""

from __future__ import annotations

import io
import random

import pytest

from hmz.coganchor.agents import stderr


class _Told:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.more: list[int] = []
        self.went: list[str] = []

    def opens(self) -> None:
        self.went.append("opens")

    def reads(self, line: str, more: int) -> None:
        self.lines.append(line)
        self.more.append(more)

    def ends(self) -> None:
        self.went.append("ends")


class _Chunks(io.RawIOBase):
    """What was written, a chunk at a time."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    def readable(self) -> bool:
        return True

    def readinto(self, into: bytearray) -> int:  # pyright: ignore[reportIncompatibleMethodOverride]
        while self._chunks and not self._chunks[0]:
            self._chunks.pop(0)
        if not self._chunks:
            return 0
        held = self._chunks[0][: len(into)]
        self._chunks[0] = self._chunks[0][len(held) :]
        into[: len(held)] = held
        return len(held)


def _source(chunks: list[bytes]) -> io.TextIOWrapper:
    return io.TextIOWrapper(
        io.BufferedReader(_Chunks(chunks)), encoding="utf-8", errors="replace"
    )


@pytest.mark.parametrize(
    ("wrote", "lines"),
    [
        (b"", []),
        (b"one\ntwo\r\nthree", ["one", "two", "three"]),
        (b"\n\r\n", ["", ""]),
        (b"10%\r20%\r30%\ndone\r", ["10%\r20%\r30%", "done\r"]),
        (b"\r\r\n", ["\r"]),
        (b"a\xffb\n", ["a\ufffdb"]),
        ("a\u2028b\x0bc\x85d\n".encode(), ["a\u2028b\x0bc\x85d"]),
    ],
)
def test_a_line_ends_at_a_line_feed_alone(wrote: bytes, lines: list[str]) -> None:
    told = _Told()
    kept = list(stderr.read(_source([wrote]), told))
    assert told.lines == lines
    assert told.went == ["opens", "ends"]
    # Whoever keeps what it wrote keeps it as it did when nobody was told.
    assert kept == list(stderr.read(_source([wrote]), None))


def test_a_line_is_whole_however_it_came() -> None:
    drawn = random.Random(54)  # noqa: S311 - no secret
    for _ in range(300):
        parts = drawn.choices(
            ["a", "\u4e2d", "\r", "\n", "\r\n", "  ", "z" * 9000], k=12
        )
        wrote = "".join(parts)
        raw = wrote.encode()
        at = sorted(drawn.choices(range(len(raw) + 1), k=6))
        chunks = [raw[a:b] for a, b in zip([0, *at], [*at, len(raw)], strict=True)]
        told = _Told()
        kept = list(stderr.read(_source(chunks), told))
        *whole, last = wrote.split("\n")
        assert told.lines == [one.removesuffix("\r") for one in whole] + [last] * (
            last != ""
        )
        assert "".join(kept) == wrote.replace("\r\n", "\n").replace("\r", "\n")


def test_a_line_that_never_ends_is_not_kept_whole() -> None:
    """As that of a progress bar: what is left out of it is counted."""
    frame = b"." * 99 + b"\r"
    told = _Told()
    for _ in stderr.read(_source([frame] * 20000 + [b"done\nnext\n"]), told):
        pass
    kept = 1048600  # to the end of the frame it is reached in
    assert [len(one) for one in told.lines] == [kept, 4]
    assert told.more == [2000000 - kept + 4, 0]


def test_whoever_is_told_hears_of_the_end_of_one_closed_under_its_reader() -> None:
    told = _Told()
    source = _source([b"one\n", b"two\n"])
    reading = stderr.read(source, told)
    assert next(reading) == "one\n"
    source.close()
    with pytest.raises(ValueError, match="closed"):
        list(reading)
    assert told.went == ["opens", "ends"]
