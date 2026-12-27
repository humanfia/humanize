"""Runs a flow by `hmz run` on one side, and says all that came of it."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import time
from typing import TYPE_CHECKING, Any

from cases.chat import standin
from settling import settled
from sides import ORACLE, PATIENCE, PYTHON, Side

if TYPE_CHECKING:
    from pathlib import Path

    from .written import Written

AGENT = "claude/claude-haiku-4-5"

#: What the stand-in answers with where a schema is asked for: a value of that schema, each field
#: the least it may be, so that a flow's loop over a verdict comes to an end.
_SCHEMED = """
def made(of, whole):
    if "$ref" in of:
        return made(whole["$defs"][of["$ref"].rpartition("/")[2]], whole)
    if "const" in of:
        return of["const"]
    if "enum" in of:
        return of["enum"][0]
    for some in ("anyOf", "oneOf", "allOf"):
        if some in of:
            return made(of[some][0], whole)
    kind = of.get("type")
    if kind == "object" or "properties" in of:
        return {one: made(what, whole) for one, what in of.get("properties", {}).items()}
    if kind == "array":
        return [made(of.get("items", {}), whole)] * max(1, of.get("minItems", 1))
    if kind == "boolean":
        return True
    if kind in ("integer", "number"):
        least = of.get("minimum", of.get("exclusiveMinimum", 0) + 1)
        return min(least, of.get("maximum", least))
    return None if kind == "null" else "reviewed"[: of.get("maxLength", 99)]


"""
_ANSWERS = 'return json.dumps({"done": True, "notes": "reviewed"})'
_FAILS = '    if said.startswith("fail: "):\n'
_ASKS = '    if said.startswith("asks: "):\n        return asks(said[6:])\n'

#: Programs of machines a flow may ask for, none of which is here.
ELSEWHERE = ("docker", "ssh", "sbatch", "srun", "squeue", "container", "gh")

#: What the stand-in does in the middle of a turn where told `asks: [[kind, name, given], ...]`:
#: asks before a tool as its hook table does, asks to be permitted one, puts a question, or
#: has an agent of its own; and answers with what it was told.
_ASKED = """
def asks(said):
    told = []
    for number, (kind, name, given) in enumerate(json.loads(said)):
        one = f"asked-{number}"
        if kind == "agent":
            use = {"type": "tool_use", "id": one, "name": "Task", "input": given}
            out({"type": "assistant", "message": {"id": one, "model": model, "content": [use]}})
            back = {"type": "tool_result", "tool_use_id": one, "content": name}
            out({"type": "user", "message": {"role": "user", "content": [back]}})
            continue
        what = {"subtype": "can_use_tool", "tool_name": name, "input": given}
        if kind == "gate":
            what = {"subtype": "hook_callback", "callback_id": "hmz-gate", "input": {
                "hook_event_name": "PreToolUse", "tool_name": name, "tool_input": given}}
        out({"type": "control_request", "request_id": one, "request": what})
        while True:
            heard = json.loads(sys.stdin.readline() or '{"type": "gone"}')
            if heard["type"] == "gone":
                sys.exit(0)
            if heard["type"] == "control_response":
                told.append(heard["response"].get("response"))
                break
            told.append(heard)
    return "told: " + json.dumps(told, sort_keys=True)


"""


def claude() -> str:
    """The stand-in of the integration tests', which answers any schema it is asked."""
    said = standin()
    for old, new in (
        (_ANSWERS, "return json.dumps(made(json.loads(schema), json.loads(schema)))"),
        ("def answer(said):", f"{_SCHEMED}{_ASKED}def answer(said):"),
        (_FAILS, _ASKS + _FAILS),
    ):
        assert old in said
        said = said.replace(old, new, 1)
    return said


def sampled(schema: dict[str, Any]) -> str:
    """A value for a param that has none, as `-p` takes it."""
    kind = schema.get("type")
    if "enum" in schema:
        return str(schema["enum"][0])
    if kind in {"integer", "number"}:
        return str(schema.get("minimum", 1))
    if kind == "boolean":
        return "true"
    return {"array": "[]", "object": "{}"}.get(str(kind), "thing")


def lines(said: dict[str, Any], duration: int) -> tuple[str, ...]:
    """What a flow of these roles and params is given on its line."""
    given = []
    for one in said["agents"]:
        if one["auto"] or not one["required"]:
            continue
        clis = one["clis"]
        spec = AGENT if not clis or "claude" in clis else f"{clis[0]}/some-model"
        given += ["-a", f"{one['name']}={spec}"]
    for one in said["envs"]:
        if one["required"] and not one["auto"]:
            given += ["-e", f"{one['name']}=local/{{root}}/elsewhere"]
    params = said["params"]
    for name in params.get("required", []):
        given += ["-p", f"{name}={sampled(params['properties'][name])}"]
    # Whatever goes on without end comes to one by what it writes, which is no matter of time.
    return (*given, "-p", f"budget.duration={duration},budget.output_tokens=100")


def lays(on: Side, flow: Written) -> None:
    """Puts the flow in the project, a repository of one commit, and its agents on PATH."""
    on.program("claude", claude())
    for one in ELSEWHERE:
        on.program(one, "raise SystemExit('nothing of the kind here')\n")
    (on.root / "elsewhere").mkdir()
    for path, text in flow.files.items():
        at = on.project / path
        assert at.is_relative_to(on.project)
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text)
    (on.project / "README.md").write_text("# shop\n")
    env = {
        **on.env,
        **{
            f"GIT_{who}_{what}": said
            for who in ("AUTHOR", "COMMITTER")
            for what, said in (
                ("NAME", "alex"),
                ("EMAIL", "alex@example.com"),
                ("DATE", "2026-01-01T00:00:00Z"),
            )
        },
    }
    for argv in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "one"]):
        subprocess.run(["git", *argv], cwd=on.project, env=env, check=True)


def program(on: Side) -> list[str]:
    beside = ORACLE / ".venv/bin" if on.side == "python" else PYTHON.parent
    return [str(beside / "hmz")]


def run(on: Side, *argv: str, within: int) -> dict[str, Any]:
    """`hmz` with these words in the project, to its end by itself or by a budget of so long."""
    said = [one.replace("{root}", str(on.root)) for one in argv]
    ran = subprocess.Popen(
        [*program(on), *said], cwd=on.project, env={**on.env, "COLUMNS": "200"},
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    )  # fmt: skip
    try:
        out, err = ran.communicate(timeout=within + 2 * PATIENCE)
        status: object = ran.returncode
    except subprocess.TimeoutExpired:
        os.killpg(ran.pid, signal.SIGKILL)
        out, err = ran.communicate()
        status = "never ended"
    except BaseException:
        # Left alone it would start a daemon anew, once its home is gone, where others look.
        os.killpg(ran.pid, signal.SIGKILL)
        ran.wait()
        raise
    return {
        "status": status,
        "stdout": out.decode(errors="replace"),
        "stderr": err.decode(errors="replace"),
    }


def dies(on: Side, *argv: str, after: float | None = None) -> bool:
    """The same, ended with everything of this home once the flow says it holds.

    With `after`, it is ended that many seconds after it began instead, wherever it is then.
    Whether it had not ended by itself before.
    """
    said = [one.replace("{root}", str(on.root)) for one in argv]
    ran = subprocess.Popen(
        [*program(on), *said], cwd=on.project, env=on.env, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )  # fmt: skip
    until = time.monotonic() + (2 * PATIENCE if after is None else after)
    while after is not None or not (on.project / "held").exists():
        if ran.poll() is not None or time.monotonic() > until:
            break
        time.sleep(0.01)
    cut = ran.poll() is None
    on.crashes()
    ran.wait(PATIENCE)
    return cut


def closes(on: Side) -> None:
    """Ends whatever of its flows still runs, so that what they do as they exit is done."""
    client = on.session("closing")
    for one in client.call("hosts.list")["held"]:
        client.call("hosts.stop", workspace=one["workspace"], slot=one["slot"])
    until = time.monotonic() + PATIENCE
    while client.call("hosts.list")["held"] and time.monotonic() < until:
        time.sleep(0.02)


def _tree(on: Side, above: Path) -> dict[str, Any]:
    """Every file under a directory, but what git keeps of its own."""
    found: dict[str, Any] = {}
    for at in sorted(above.rglob("*")):
        inside = at.relative_to(above)
        if {".git", "__pycache__"} & set(inside.parts):
            continue
        if at.is_file() or at.is_symlink():
            found[f"{above.name}/{inside}"] = on.reads(at)
    return found


def _records(files: dict[str, Any]) -> list[Any]:
    """The lines of the epics' records, for the names that were made up."""
    found = []
    for at, held in files.items():
        if at.endswith("/epic.jsonl"):
            for line in held["text"].splitlines():
                with contextlib.suppress(ValueError):
                    found.append(json.loads(line))
    return found


def played(
    flow: Written,
    side: str,
    given: tuple[str, ...] | None,
    after: float | None = None,
) -> dict[str, Any]:
    """What came of a flow on one side: what it says it takes, its run, and every file left.

    One that holds is killed there, or `after` that many seconds, and resumed; one is not killed
    at all where that is no time.
    """
    with Side(side) as on:
        lays(on, flow)
        client = on.start()
        told: dict[str, Any] = {}
        there = {"workspace": str(on.project), "name": flow.flow}
        if given is None:
            described = client.call("flows.get", **there)
            told["described"] = described
            untold = ("-p", f"budget.duration={flow.duration}")
            refused = "error" in described
            given = untold if refused else lines(described, flow.duration)
        line = ("run", "-f", flow.flow, *given)
        began = time.monotonic()
        if after is not None:
            (on.project / "go").touch()
        if flow.holds and after != 0:
            told["cut"] = dies(on, *line, flow.task, after=after)
            on.start()
            (on.project / "go").touch()
            again = (*line, "--resume", flow.task)
            told["resumed"] = run(on, *again, within=flow.duration)
        else:
            told["ran"] = run(on, *line, flow.task, within=flow.duration)
        took = time.monotonic() - began
        closes(on)
        at = on.root / "state/hmz/daemon.log"
        log = at.read_text(errors="replace") if at.exists() else ""
        left = {
            **on.told()["files"],
            **_tree(on, on.project),
            **_tree(on, on.root / "elsewhere"),
            **_tree(on, on.root / "claude"),
        }
        began_as = [one for one in _records(left) if one.get("event") == "began"]
        on.named += [
            one["name"]
            for said in began_as
            for one in said.get("agents", [])
            if one.get("name")
        ]
        # What the settling looks for the made-up names of attempts in.
        attempts = [{"result": {"attempt": one.get("attempt")}} for one in began_as]
        said = settled({"calls": [told, *attempts], "told": [], "files": left}, on)
    return {
        "told": said["calls"][0],
        "files": said["files"],
        "given": given,
        "broken": _broken(left, log),
        "took": took,
    }


def _broken(files: dict[str, Any], log: str) -> str:
    """What no run may leave behind though it was killed and resumed; empty where it did not."""
    for at, held in files.items():
        if not re.search(r"/epics/.*/epic[^/]*\.jsonl$", at):
            continue
        for line in held["text"].splitlines():
            try:
                json.loads(line)
            except ValueError:
                return f"{at} holds what is no line: {line[:300]!r}"
    return f"the daemon panicked: {log[-2000:]}" if "panicked" in log else ""


def outcome(said: dict[str, Any]) -> str:
    """How a run went, in a word."""
    (ran,) = [one for key, one in said["told"].items() if key in {"ran", "resumed"}]
    records = [
        held["text"]
        for at, held in sorted(said["files"].items())
        if re.search(r"/epics/.*/epic\.jsonl$", at)
    ]
    if records:
        # Of one killed and resumed the record it went on in, however the names of both are sorted.
        held = max(records, key=lambda one: '"picked_up": "' in one)
        found = re.findall(r'"event": "ended".*?"how": "(\w+)"', held)
        return f"{found[-1] if found else 'cut off'} {ran['status']}"
    return f"refused {ran['status']}"
