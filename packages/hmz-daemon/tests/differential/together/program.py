"""What runs in a terminal of `screens.py`: it prints what it is told to, and notes what it hears.

Every byte it prints is told by its place: after a first line, which says its pid, come numbered
lines of characters of one to four bytes, from a number the pid tells. It writes them in pieces that
end anywhere. What it is told is a line each, in the raw mode of a terminal:

    <id> print <bytes> | size | child | deaf | exit <status> | kill <signal> | says <text>
"""

from __future__ import annotations

import fcntl
import json
import os
import random
import signal
import struct
import sys
import termios
import time
import tty
from pathlib import Path

LINE = 20


def first(pid: int) -> bytes:
    return b"@%d\r\n" % pid


def lines(pid: int, start: int, end: int) -> bytes:
    """What stands from one byte to another after the first line."""
    base = pid * 7919 % 1_000_000
    one, last = start // LINE, -(-end // LINE)
    text = "".join(f"{base + n:08d} \xe9\u6f22\U0001f600\r\n" for n in range(one, last))
    return text.encode()[start - one * LINE : end - one * LINE]


def main(kept: Path) -> None:
    pid = os.getpid()
    tty.setraw(0)
    log = os.open(kept / str(pid), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)

    def notes(**said: object) -> None:
        os.write(log, json.dumps(said).encode() + b"\n")

    def writes(data: bytes) -> None:
        while data:
            data = data[os.write(1, data) :]

    pieces = random.Random(pid)  # noqa: S311 -- any lengths do
    printed = 0
    writes(first(pid))
    notes(ready=pid)
    held = b""
    while True:
        try:
            came = os.read(0, 1 << 16)
        except OSError:
            came = b""
        if not came:
            return
        *whole, held = (held + came).split(b"\n")
        for line in whole:
            ident, does, *more = line.decode().split(" ", 2)
            if does == "print":
                end = printed + int(more[0])
                while printed < end:
                    size = min(pieces.choice((1, 3, 7, 100, 4095, 9001)), end - printed)
                    writes(lines(pid, printed, printed + size))
                    printed += size
                notes(id=ident)
            elif does == "size":
                said = fcntl.ioctl(0, termios.TIOCGWINSZ, bytes(8))
                rows, cols, *_ = struct.unpack("4H", said)
                notes(id=ident, size=[cols, rows])
            elif does == "deaf":
                for one in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
                    signal.signal(one, signal.SIG_IGN)
                notes(id=ident)
            elif does == "child":
                # As a job `nohup` puts in the background, which holds the terminal.
                was = signal.signal(signal.SIGHUP, signal.SIG_IGN)
                if not (child := os.fork()):
                    os.setpgid(0, 0)
                    time.sleep(300)
                    os._exit(0)
                signal.signal(signal.SIGHUP, was)
                notes(id=ident, child=child)
            elif does == "exit":
                notes(id=ident)
                os._exit(int(more[0]))
            elif does == "kill":
                notes(id=ident)
                if (by := int(more[0])) != signal.SIGKILL:
                    signal.signal(by, signal.SIG_DFL)
                os.kill(pid, by)
                time.sleep(300)
            else:
                notes(id=ident, text=more[0])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
