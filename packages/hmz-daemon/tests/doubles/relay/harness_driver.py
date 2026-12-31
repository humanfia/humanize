"""A format 1 harness driver that has its owner start its CLIs, and is played by a test.

It answers its hello, what `info.json` beside it says it is. Everything else its owner
says goes to whoever connects to the socket `at` beside it, whose lines go to its owner as its own.
Its number is in `pid`.
"""

import json
import os
import socket
import sys
import threading
from pathlib import Path

HERE = Path(__file__).parent
WRITES = threading.Lock()


def writes(line: bytes) -> None:
    with WRITES:
        sys.stdout.buffer.write(line)
        sys.stdout.buffer.flush()


def plays(player: socket.socket) -> None:
    for line in player.makefile("rb"):
        writes(line)


def main() -> None:
    os.chdir(HERE)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind("at")
    listener.listen()
    Path("pid").write_text(str(os.getpid()))
    player = None
    for line in sys.stdin.buffer:
        said = json.loads(line)
        match said.get("method"):
            case "driver.hello":
                answer = {"protocol": "1", "starts": "owner"}
            case "driver.info":
                answer = json.loads(Path("info.json").read_text())
            case _:
                player.sendall(line)
                continue
        reply = {"jsonrpc": "2.0", "id": said["id"], "result": answer}
        writes(json.dumps(reply).encode() + b"\n")
        if said["method"] == "driver.hello":
            player, _ = listener.accept()
            threading.Thread(target=plays, args=(player,), daemon=True).start()


main()
