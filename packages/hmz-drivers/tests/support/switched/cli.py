"""The CLI of the `switched` harness: it does what its prompt says, a JSON list of steps.

`switched turn` reads one prompt from its standard input; `switched serve` one a line, and answers
each with lines of JSON; `switched models` says what it runs. A step is a list, its name first:

- `["print", text]`, `["big", characters]`, `["error", text]`, `["say", variable]`
- `["sleep", seconds]`, `["tool", seconds]`, which waits as a tool of the flow's holds it up
- `["leave", seconds]` starts a program that is not waited for, `["stubborn"]` ends for no TERM
- `["config"]` says its configuration, `["write", name, text]` a file of its home
- `["exit", status]`, `["kill", signal]`

`SWITCHED_EAGER` has a turn say so before it reads its prompt; `SWITCHED_WHERE` names a file
`switched models` writes the directory it was started in to, and what that directory held.
"""

# ruff: noqa: T201

import json
import os
import pathlib
import signal
import subprocess
import sys
import time
from typing import Any

HOME = pathlib.Path(
    os.environ.get("SWITCHED_HOME") or pathlib.Path.home() / ".switched"
)
#: What is there while a call of the flow's is not answered, which the stand-in owner looks for.
WAITING = pathlib.Path(os.environ.get("SWITCHED_WAITING", "waiting"))


def says(text: str) -> None:
    line = (
        text
        if sys.argv[1] == "turn"
        else json.dumps({"text": text}, ensure_ascii=False)
    )
    sys.stdout.buffer.write(line.encode() + b"\n")
    sys.stdout.buffer.flush()


def takes(step: list[Any]) -> None:
    match step:
        case ["print", text]:
            says(text)
        case ["big", size]:
            says("é" * size)
        case ["error", text]:
            print(text, file=sys.stderr, flush=True)
        case ["say", name]:
            says(f"{name}={os.environ.get(name)}")
        case ["sleep", seconds]:
            time.sleep(seconds)
        case ["tool", seconds]:
            WAITING.touch()
            time.sleep(seconds)
            WAITING.unlink()
        case ["leave", seconds]:
            nowhere = subprocess.DEVNULL
            left = subprocess.Popen(
                ["sleep", str(seconds)], stdin=nowhere, stdout=nowhere, stderr=nowhere
            )
            says(f"left {left.pid}")
        case ["stubborn"]:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        case ["config"]:
            says((HOME / "config.json").read_text())
        case ["write", name, text]:
            (HOME / name).parent.mkdir(parents=True, exist_ok=True)
            (HOME / name).write_text(text)
        case ["exit", status]:
            sys.exit(status)
        case ["kill", number]:
            os.kill(os.getpid(), number)
        case _:
            raise ValueError(f"no step {step}")


def main() -> None:
    match sys.argv[1]:
        case "models":
            if where := os.environ.get("SWITCHED_WHERE"):
                cwd = pathlib.Path.cwd()
                here = {
                    "cwd": str(cwd),
                    "held": sorted(one.name for one in cwd.iterdir()),
                }
                pathlib.Path(where).write_text(json.dumps(here))
            key = os.environ.get("SWITCHED_KEY")
            print(json.dumps(["small", "large", *([key] if key else [])]))
        case "turn":
            if os.environ.get("SWITCHED_EAGER"):
                says("eager")
            for step in json.loads(sys.stdin.read()):
                takes(step)
            says("done")
        case "serve":
            for line in sys.stdin:
                for step in json.loads(line):
                    takes(step)
                print(json.dumps({"result": "done"}), flush=True)
        case other:
            sys.exit(f"no command {other}")


main()
