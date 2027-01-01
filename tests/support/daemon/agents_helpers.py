"""Shared stand-in scripts and server doubles for daemon agent integration tests."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING, Any

from codex_driver.config import CodexAgentConfig
from mcode_driver.mcode_agent import (
    MiniMaxCodeAgentConfig,
)
from tests.support.coganchor.doubles_u4 import Process, Spawner
from tests.support.coganchor.doubles_u5 import Process as ScriptedProcess
from tests.support.coganchor.doubles_u5 import Script, line, option

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    import pytest

type CodexTurn = Callable[[Process, str, str], None]

CODEX_CONFIG = CodexAgentConfig(model="gpt-stand-in", effort="high")

MCODE_MODEL = "custom_provider:gateway/minimax-stand-in"
MCODE_CONFIG = MiniMaxCodeAgentConfig(model=MCODE_MODEL, effort="")

CLAUDE = r"""
import subprocess, time, uuid

note()
session = flags.get("--session-id") or flags.get("--resume") or "s-none"
model = flags.get("--model")
kept = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or
                    pathlib.Path.home() / ".claude") / "projects" / "here"
beside = pathlib.Path(sys.argv[0]).parent
if (beside / "serves").exists():
    model = (beside / "serves").read_text()  # the model that answers, whichever was asked for
if "--fork-session" in flags and not (beside / "forks back").exists():
    session = "fork-of-" + session  # a conversation of its own, as Claude names a fork
    # Which starts as a copy of its parent's, under the same uuids, as 2.1.345's does.
    if (kept / (flags["--resume"] + ".jsonl")).exists():
        (kept / (session + ".jsonl")).write_text(
            (kept / (flags["--resume"] + ".jsonl")).read_text())
if "--resume" in flags and (beside / "slow").exists():
    time.sleep(30)  # a resume that takes its time to come up
if "--resume" in flags and "--fork-session" not in flags and (beside / "strict").exists() and (
    (beside / "refuses").exists() or not (kept / (session + ".jsonl")).exists()
):
    # As 2.1.345 answers a `--resume` of a conversation it cannot find, before anything else.
    print("No conversation found with session ID: " + session, file=sys.stderr, flush=True)
    sys.exit(1)
# `mute` beside it: a try that is going to drop says nothing at all, not even this.
if not ((beside / "mute").exists() and (beside / "drops").exists()
        and int((beside / "drops").read_text())):
    out({"type": "system", "subtype": "init", "session_id": session, "model": model,
         "served_by_anthropic": True, "apiKeySource": "none",
         "permissionMode": flags.get("--permission-mode", "default"),
         "slash_commands": ["compact", "config", "clear", "tidy"], "skills": ["tidy"]})


def result(text, error=False, output=3):
    out({"type": "result", "subtype": "success", "is_error": error, "session_id": session,
         "result": text, "usage": {"input_tokens": 5, "output_tokens": output},
         "modelUsage": {model: {"inputTokens": 5, "outputTokens": output}}})


registered = []


def gated(tool, called):
    table = json.loads(flags["--settings"]).get("hooks", {}).get("PreToolUse", [])
    asked = json.dumps({"hook_event_name": "PreToolUse", "session_id": session,
                        "tool_name": tool, "tool_input": called})
    if registered:
        out({"type": "control_request", "request_id": "h1", "request": {
            "subtype": "hook_callback", "callback_id": registered[0],
            "input": json.loads(asked)}})
        return json.dumps(json.loads(sys.stdin.readline())["response"]["response"])
    if not table:
        return "ungated"
    command = table[0]["hooks"][0]["command"]
    ran = subprocess.run(command, shell=True, input=asked, capture_output=True, text=True)
    return ran.stdout.strip() or "{}"


for line in sys.stdin:
    held = json.loads(line)
    if held.get("type") == "control_request":
        request = held["request"]
        note(json.dumps(request))
        if request["subtype"] == "initialize":
            for one in request.get("hooks", {}).get("PreToolUse", []):
                registered.extend(one["hookCallbackIds"])
        if request["subtype"] == "set_model":
            model = request["model"]
            out({"type": "control_response", "response": {
                "subtype": "success", "request_id": held["request_id"],
                "response": {"model": model}}})
        continue
    said = held["message"]["content"][0]["text"]
    note(said)
    if said.startswith("Your last reply was cut off"):
        # Told to carry on with the ask its conversation holds: the last one written down.
        said = [json.loads(one) for one in (kept / (session + ".jsonl")).read_text().splitlines()
                if json.loads(one)["type"] == "user"][-1]["message"]["content"][0]["text"]
    scripted = beside / "script.json"
    if scripted.exists() and said in json.loads(scripted.read_text()):
        # A scripted answer: each try of the prompt one list of steps -- a message, as an
        # assistant event or as the stream shows one starting and closing, with more usage
        # and a delta of its own where it says; the totals of a result; a result stating no
        # model's totals; totals written down; a connection lost.
        tried = beside / "tried.json"
        counts = json.loads(tried.read_text()) if tried.exists() else {}
        tries = json.loads(scripted.read_text())[said]
        steps = tries[min(counts.get(said, 0), len(tries) - 1)]
        counts[said] = counts.get(said, 0) + 1
        tried.write_text(json.dumps(counts))
        def kinds(given):
            inputs, output, cached, written, hour, searched = [*given, 0, 0, 0][:6]
            return {"inputTokens": inputs, "outputTokens": output,
                    "cacheReadInputTokens": cached, "cacheCreationInputTokens": written,
                    "cacheCreationEphemeral1hInputTokens": hour,
                    "webSearchRequests": searched}
        for step in steps:
            if "say" in step:
                named, name, inputs, output, cached, how, *more = step["say"]
                more = more[0] if more else {}
                usage = {"input_tokens": inputs, "output_tokens": output,
                         "cache_read_input_tokens": cached, **more.get("usage", {})}
                message = {"id": named, **({"model": name} if name else {})}
                if how == "assistant":
                    out({"type": "assistant", "message": {
                        **message, "content": [{"type": "text", "text": "w"}], "usage": usage}})
                    continue
                out({"type": "stream_event", "event": {"type": "message_start", "message": {
                    **message, "usage": {**usage, "output_tokens": min(1, output)}}}})
                if how == "closed":
                    out({"type": "stream_event", "event": {
                        "type": "message_delta",
                        "usage": more.get("delta", {"output_tokens": output})}})
            elif "spent" in step:
                inputs, output = step["spent"]
                out({"type": "result", "subtype": "success", "is_error": False,
                     "session_id": session, "result": "done",
                     "usage": {"input_tokens": inputs, "output_tokens": output}})
            elif "totals" in step:
                out({"type": "result", "subtype": "success", "is_error": False,
                     "session_id": session, "result": "done",
                     "modelUsage": {name: kinds(one) for name, one in step["totals"].items()}})
            elif "written" in step:
                kept.mkdir(parents=True, exist_ok=True)
                with (kept / (session + ".jsonl")).open("a") as held:
                    held.write(json.dumps({"type": "cost-state", "modelUsage": {
                        name: kinds(one) for name, one in step["written"].items()}}) + "\n")
            elif "exit" in step:
                print("API Error: Connection error. (ECONNRESET)", file=sys.stderr, flush=True)
                sys.exit(step["exit"])
        continue
    if said == "crash":
        print("claude: something broke", file=sys.stderr, flush=True)
        sys.exit(3)
    if said == "garbage":
        print("this is not json", flush=True)
        sys.exit(0)
    if said == "hang":
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": "a"}]}})
        time.sleep(600)
    if said == "drop names":
        # A connection lost after four answers: under a release whose total is under the
        # undated name, under an undated name two releases' totals could be, under a model the
        # totals Claude writes down as it ends leave out, and under none at all. Its next try
        # answers, fresh.
        drops = beside / "drops"
        if drops.exists() and int(drops.read_text()):
            drops.write_text("0")
            for named, name, inputs in (
                ("q1", "claude-q-20260101", 10), ("z1", "claude-z", 7),
                ("e1", "claude-elsewhere", 3), ("u1", "", 2),
            ):
                out({"type": "assistant", "message": {
                    "id": named, "content": [{"type": "text", "text": "halfway"}],
                    "usage": {"input_tokens": inputs, "output_tokens": 1},
                    **({"model": name} if name else {})}})
            kept.mkdir(parents=True, exist_ok=True)
            with (kept / (session + ".jsonl")).open("a") as held:
                held.write(json.dumps({"type": "cost-state", "modelUsage": {
                    "claude-q": {"inputTokens": 10, "outputTokens": 1},
                    "claude-z-20250101": {"inputTokens": 7, "outputTokens": 1},
                    "claude-z-20260101": {"inputTokens": 9, "outputTokens": 2}}}) + "\n")
            print("API Error: Connection error. (ECONNRESET)", file=sys.stderr, flush=True)
            sys.exit(1)
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "done", "modelUsage": {model: {"inputTokens": 1, "outputTokens": 1}}})
        continue
    if said.startswith("drop"):
        # Loses the connection as many times as `drops` beside this stand-in says, and
        # answers after that: `drop` once the model has answered, `drop silent` once it has
        # but before that answer is said on stdout, `drop early` before it has (Claude still
        # writes the failed request in, as a message of its own), `drop unkept` with nothing
        # written down, and `drop unwritten` with only Claude's own lines written. Each
        # message costs 10 in and 5 out, and a resumed conversation's totals go on from what
        # it had cost, as 2.1.345's do: from the `cost-state` a process ending writes down.
        drops = beside / "drops"
        left = int(drops.read_text()) if drops.exists() else 0
        written = kept / (session + ".jsonl")
        before = len(written.read_text().splitlines()) if written.exists() else 0
        lines = [{"type": "user", "message": {"content": [{"type": "text", "text": said}]}}]
        if said == "drop early":
            message = {"model": "<synthetic>", "content": [{"type": "text", "text": "API Error"}]}
            out({"type": "assistant", "error": "server_error", "message": message})
            lines.append({"type": "assistant", "message": message})
        else:
            message = {"id": "m%d" % before, "model": model, "content": [
                {"type": "text", "text": "halfway"}],
                "usage": {"input_tokens": 10, "output_tokens": 5}}
            if said != "drop silent" or not left:
                out({"type": "assistant", "message": message})
            lines.append({"type": "assistant", "message": message} if said != "drop unwritten"
                         else {"type": "api-request-route"})
        if said != "drop unkept":
            kept.mkdir(parents=True, exist_ok=True)
            with written.open("a") as held:
                for line in lines:
                    held.write(json.dumps({**line, "uuid": str(uuid.uuid4())}) + "\n")
        answered = sum(1 for one in written.read_text().splitlines()
                       if json.loads(one)["type"] == "assistant"
                       and json.loads(one)["message"]["model"] != "<synthetic>"
                       ) if written.exists() else 1
        if left:
            drops.write_text(str(left - 1))
            if (beside / "rejects").exists():
                # The API refusing the request the conversation makes, rather than the
                # connection failing: made again, in it, it would be refused again.
                print("API Error: 400 prompt is too long", file=sys.stderr, flush=True)
                sys.exit(1)
            if said != "drop unkept":
                with written.open("a") as held:
                    held.write(json.dumps({"type": "cost-state", "modelUsage": {model: {
                        "inputTokens": 10 * answered, "outputTokens": 5 * answered}}}) + "\n")
            print("API Error: Connection error. (ECONNRESET)", file=sys.stderr, flush=True)
            sys.exit(1)
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "done in " + session, "usage": {"input_tokens": 10, "output_tokens": 5},
             "modelUsage": {model: {"inputTokens": 10 * answered,
                                    "outputTokens": 5 * answered}}})
        continue
    if said == "spend":
        for at in range(3):
            out({"type": "assistant", "message": {"id": "m%d" % at, "content": [
                {"type": "text", "text": "part %d" % at}],
                "usage": {"input_tokens": 5, "output_tokens": 400}}})
        time.sleep(600)
    if said == "unfinished":
        result("it could not finish", error=True)
        sys.exit(1)
    if said == "partial":
        # A request said whole without its model, which its start named; then another begins
        # under a long context's mark, and the process dies before saying it whole.
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
            "id": "p0", "model": "claude-other"}}})
        out({"type": "assistant", "message": {"id": "p0", "content": [
            {"type": "text", "text": "halfway"}],
            "usage": {"input_tokens": 7, "output_tokens": 2}}})
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
            "id": "p1", "model": model + "[1m]",
            "usage": {"input_tokens": 123, "output_tokens": 1}}}})
        sys.exit(3)
    if said == "fleet":
        # A subagent writes on Haiku and this model writes the answer, each said as it lands;
        # the totals also name a model Claude ran for itself, which no message names.
        out({"type": "assistant", "parent_tool_use_id": "t1", "message": {
            "id": "s1", "model": "claude-haiku-4-5", "content": [
                {"type": "text", "text": "looking"}],
            "usage": {"input_tokens": 10, "output_tokens": 2}}})
        out({"type": "assistant", "message": {
            "id": "m1", "model": model, "content": [{"type": "text", "text": "found"}],
            "usage": {"input_tokens": 5, "output_tokens": 3}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "found", "usage": {"input_tokens": 5, "output_tokens": 3},
             "modelUsage": {model: {"inputTokens": 5, "outputTokens": 3},
                            "claude-haiku-4-5": {"inputTokens": 10, "outputTokens": 2},
                            "claude-sidekick": {"inputTokens": 7, "outputTokens": 1}}})
        continue
    if said == "refined":
        # A request started on the model's id, said again on its dated spelling and closed by
        # a delta; a subagent on one release of Haiku; and totals spelling the request dated
        # under a long context's mark, and naming a later release of Haiku Claude ran itself.
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
            "id": "r1", "model": model, "usage": {"input_tokens": 10, "output_tokens": 1}}}})
        out({"type": "assistant", "message": {
            "id": "r1", "model": model + "-20251001", "content": [
                {"type": "text", "text": "refined"}],
            "usage": {"input_tokens": 10, "output_tokens": 2}}})
        out({"type": "stream_event", "event": {"type": "message_delta",
             "usage": {"output_tokens": 5}}})
        out({"type": "assistant", "parent_tool_use_id": "t1", "message": {
            "id": "s1", "model": "claude-haiku-4-5-20251001", "content": [
                {"type": "text", "text": "looking"}],
            "usage": {"input_tokens": 4, "output_tokens": 2}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "refined", "usage": {"input_tokens": 10, "output_tokens": 5},
             "modelUsage": {
                 model + "-20251001[1m]": {"inputTokens": 10, "outputTokens": 5},
                 "claude-haiku-4-5-20251001": {"inputTokens": 4, "outputTokens": 2},
                 "claude-haiku-4-5-20260101": {"inputTokens": 7, "outputTokens": 1}}})
        continue
    if said == "guessed":
        # A request on this model, and one whose start names no model, said again naming
        # another and closed by a delta.
        out({"type": "assistant", "message": {
            "id": "g0", "model": model, "content": [{"type": "text", "text": "first"}],
            "usage": {"input_tokens": 5, "output_tokens": 3}}})
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
            "id": "g1", "usage": {"input_tokens": 10, "output_tokens": 1}}}})
        out({"type": "assistant", "message": {
            "id": "g1", "model": "claude-other", "content": [
                {"type": "text", "text": "guessed"}],
            "usage": {"input_tokens": 10, "output_tokens": 2}}})
        out({"type": "stream_event", "event": {"type": "message_delta",
             "usage": {"output_tokens": 5}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "guessed", "usage": {"input_tokens": 15, "output_tokens": 8},
             "modelUsage": {model: {"inputTokens": 5, "outputTokens": 3},
                            "claude-other": {"inputTokens": 10, "outputTokens": 5}}})
        continue
    if said == "unnamed":
        # A request no report of names its model, which the totals say was another's.
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
            "id": "n1", "usage": {"input_tokens": 4, "output_tokens": 5}}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "unnamed", "usage": {"input_tokens": 4, "output_tokens": 5},
             "modelUsage": {"claude-other": {"inputTokens": 4, "outputTokens": 5}}})
        continue
    if said in ("dated", "mixed"):
        # A request past a long-context line under a release's id, totalled under the id --
        # beside, for mixed, a short one under the id itself.
        out({"type": "assistant", "message": {
            "id": "d1", "model": "claude-other-20260101", "content": [
                {"type": "text", "text": "long"}],
            "usage": {"input_tokens": 240, "output_tokens": 2}}})
        short = 5 if said == "mixed" else 0
        if short:
            out({"type": "assistant", "message": {
                "id": "s1", "model": "claude-other", "content": [
                    {"type": "text", "text": "short"}],
                "usage": {"input_tokens": short, "output_tokens": 1}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "long", "usage": {"input_tokens": 240 + short, "output_tokens": 2},
             "modelUsage": {"claude-other": {"inputTokens": 240 + short,
                                             "outputTokens": 2 + (1 if short else 0)}}})
        continue
    if said == "releases":
        # A short request on the older release, under its id, and a long one naming no
        # release, each totalled under its release.
        for named, model, inputs, output in (
            ("r1", "claude-other-20250101", 10, 1), ("r2", "claude-other", 240, 2)
        ):
            out({"type": "assistant", "message": {
                "id": named, "model": model, "content": [{"type": "text", "text": "long"}],
                "usage": {"input_tokens": inputs, "output_tokens": output}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "long", "usage": {"input_tokens": 250, "output_tokens": 3},
             "modelUsage": {"claude-other-20250101": {"inputTokens": 10, "outputTokens": 1},
                            "claude-other-20260101": {"inputTokens": 240, "outputTokens": 2}}})
        continue
    if said in ("together", "either", "baseline", "partly", "crowded"):
        # Requests naming the undated model, each totalled under a release (or, for baseline
        # and partly, under the undated name itself, which partly adds to only in part):
        # together, a short one and a long one with cache reads, each on its own release;
        # either, a long one that either release could hold, the other's request unheard.
        heard, totals = {
            "together": (
                [("t1", 160, 8, 0), ("t2", 140, 2, 100)],
                {"claude-other-20250101": (160, 8, 0), "claude-other-20260101": (140, 2, 100)},
            ),
            "either": (
                [("e1", 240, 2, 0)],
                {"claude-other-20250101": (240, 2, 0), "claude-other-20260101": (240, 2, 0)},
            ),
            "baseline": ([("b1", 30, 5, 0)], {"claude-other": (30, 5, 0)}),
            "crowded": (
                [("c1", 6, 1, 0), ("c2", 5, 1, 0), ("c3", 4, 1, 0)],
                {"claude-other-20250101": (9, 2, 0), "claude-other-20260101": (6, 1, 0)},
            ),
            "partly": (
                [("p1", 5, 1, 0), ("p2", 10, 7, 0)],
                {"claude-other": (35, 6, 0), "claude-other-20260101": (10, 7, 0)},
            ),
        }[said]
        for named, inputs, output, cached in heard:
            out({"type": "assistant", "message": {
                "id": named, "model": "claude-other", "content": [{"type": "text", "text": "long"}],
                "usage": {"input_tokens": inputs, "output_tokens": output,
                          "cache_read_input_tokens": cached}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "long",
             "modelUsage": {model: {"inputTokens": inputs, "outputTokens": output,
                                    "cacheReadInputTokens": cached}
                            for model, (inputs, output, cached) in totals.items()}})
        continue
    if said == "tiered":
        # A request past a long-context line whose start names no model, then named.
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
            "id": "t1", "usage": {"input_tokens": 240, "output_tokens": 1}}}})
        out({"type": "assistant", "message": {
            "id": "t1", "model": "claude-other", "content": [
                {"type": "text", "text": "long"}],
            "usage": {"input_tokens": 240, "output_tokens": 2}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "long", "usage": {"input_tokens": 240, "output_tokens": 2},
             "modelUsage": {"claude-other": {"inputTokens": 240, "outputTokens": 2}}})
        continue
    if said == "spellings":
        # Requests on one model under its id and dated, and on another under its id only,
        # which totals spell as two releases of it.
        for named, written, output in (("a1", "claude-x", 5),
                                       ("a2", "claude-x-20250101", 4),
                                       ("u1", "claude-y", 5)):
            out({"type": "assistant", "message": {
                "id": named, "model": written, "content": [{"type": "text", "text": "s"}],
                "usage": {"output_tokens": output}}})
        out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
             "result": "spelled", "usage": {"output_tokens": 21},
             "modelUsage": {"claude-x-20250101": {"outputTokens": 9},
                            "claude-y-20250101": {"outputTokens": 5},
                            "claude-y-20260101": {"outputTokens": 7}}})
        continue
    if said == "ceiling":
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": "halfway"}]}})
        result("API Error: Claude's response exceeded the 128000 output token maximum.",
               error=True)
        continue
    if said == "refused":
        print("claude: not today", file=sys.stderr, flush=True)
        result("it would not", error=True)
        continue
    if said == "ask":
        out({"type": "control_request", "request_id": "r1", "request": {
            "subtype": "can_use_tool", "tool_name": "Write",
            "input": {"file_path": "notes.txt"}}})
        answer = json.loads(sys.stdin.readline())["response"]["response"]
        result(answer["behavior"] + ":" + answer.get("message", ""))
        continue
    if said == "gate":
        result(gated("Bash", {"command": "rm -rf /"}))
        continue
    if said == "long":
        out({"type": "assistant", "message": {"content": [{"type": "text", "text": "busy"}]}})
        word = json.loads(sys.stdin.readline())
        note(word["message"]["content"][0]["text"])
        out({"type": "command_lifecycle", "state": "started",
             "command_uuid": word["uuid"]})
        result("heard " + word["message"]["content"][0]["text"])
        continue
    if "--json-schema" in argv:
        result(json.dumps({"value": said}))
        continue
    out({"type": "assistant", "message": {"content": [
        {"type": "thinking", "thinking": "thinking about " + said},
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "echo " + said}},
        {"type": "text", "text": "saying " + said}]}})
    result(said)
"""

OPENCODE = r"""
import time

said = sys.stdin.read()
note(said)
session = flags.get("--session", "ses_stand_in")


def part(kind, **rest):
    out({"type": kind, "sessionID": session, "part": rest})


if said == "quiet":
    sys.exit(0)
if said == "crash":
    print("opencode: something broke", file=sys.stderr, flush=True)
    sys.exit(3)
if said == "hang":
    time.sleep(600)
if said == "unfinished":
    out({"type": "error", "sessionID": session, "error": {"name": "UnknownError",
         "data": {"message": "it could not finish"}}})
    sys.exit(0)
part("step_start", id="p0", type="step-start")
part("tool_use", id="p1", type="tool", tool="bash",
     state={"status": "completed", "input": {"command": "echo " + said},
            "title": "echo " + said})
part("reasoning", id="p2", type="reasoning", text="thinking about " + said)
part("step_finish", id="p3", type="step-finish", reason="tool-calls",
     tokens={"total": 9, "input": 5, "output": 2, "reasoning": 1,
             "cache": {"read": 1, "write": 0}})
part("text", id="p4", type="text", text=said)
part("step_finish", id="p5", type="step-finish", reason="stop",
     tokens={"total": 3, "input": 2, "output": 1, "reasoning": 0,
             "cache": {"read": 0, "write": 0}})
"""

MCODE = r"""
import subprocess

prompt = sys.stdin.read()
note(prompt)


def called(name):
    data = os.environ.get("MINIMAX_DATA_DIR") or os.path.join(os.environ["HOME"], ".minimax")
    found = pathlib.Path(data, "mcp.json")
    servers = json.loads(found.read_text())["mcpServers"] if found.is_file() else {}
    for server in servers.values():
        if "command" not in server:
            continue
        spoken = subprocess.Popen([server["command"], *server.get("args", [])],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        asked = [{"method": "initialize", "params": {}},
                 {"method": "tools/list"},
                 {"method": "tools/call", "params": {"name": name, "arguments": {}}}]
        answers = []
        for index, one in enumerate(asked):
            spoken.stdin.write(json.dumps({"jsonrpc": "2.0", "id": index, **one}) + "\n")
            spoken.stdin.flush()
            answers.append(json.loads(spoken.stdout.readline())["result"])
        spoken.stdin.close()
        spoken.wait()
        if any(tool["name"] == name for tool in answers[1]["tools"]):
            return answers[2]["content"][0]["text"]
    return "no tool " + name


answer = called(prompt.removeprefix("call ")) if prompt.startswith("call ") else prompt
session = flags.get("--session", "mvs_stand_in")

# As 0.7.9 and later refuse: a runtime state reached through a link, and a session written
# along a path with one on it.
import base64

data = pathlib.Path(
    os.environ.get("MINIMAX_DATA_DIR") or os.path.join(os.environ["HOME"], ".minimax")
)
state = data / "v2"
if state.is_symlink():
    print(f"mcode exec failed: Unsafe migration lock symlink path: {state}", file=sys.stderr)
    raise SystemExit(4)
folder = "session_" + base64.urlsafe_b64encode(session.encode()).decode().rstrip("=")
day = state / "sessions" / "2026" / "12" / "10"
named = [one for one in day.glob(f"*-{folder}")] if day.is_dir() else []
kept = named[0] if named else day / f"00-00-00-000-{folder}"
for at in (state, state / "sessions", kept.parent.parent.parent, kept.parent.parent,
           kept.parent, kept):
    if at.is_symlink():
        print(f"mcode exec failed: Unsafe v2 session artifact directory symlink: {at}",
              file=sys.stderr)
        raise SystemExit(4)
if (kept / "messages.jsonl").is_symlink():
    print(f"mcode exec failed: Unsafe v2 session artifact symlink target: {kept}",
          file=sys.stderr)
    raise SystemExit(4)
kept.mkdir(parents=True, exist_ok=True)
with (kept / "messages.jsonl").open("a") as log:
    log.write(prompt + "\n")
turn = "turn_1"
at = [0]


def say(kind, **rest):
    at[0] += 1
    out({"schemaVersion": 1, "sequence": at[0], "timestampMs": 1, "runId": "exec_" + turn,
         "sessionId": session, "turnId": turn, "type": kind, **rest})


def tool(call, name, status, **rest):
    return {"id": call, "type": "tool_call",
            "toolCall": {"id": call, "name": name, "status": status, **rest}}


model = {"providerId": "custom_provider:gateway", "modelId": "minimax-stand-in"}
say("exec.started")
say("session.resumed" if "--session" in flags else "session.started")
say("turn.started")
say("item.started", item=tool("call_1", "bash", 4))
say("item.completed", item=tool("call_1", "bash", 2, input={"command": "ls src"},
                                 output={"content": [{"type": "text", "text": "x.py"}]}))
if prompt == "fleet":
    ask = {"description": "read the tests", "prompt": "read them", "subagent_type": "explore"}
    say("item.started", item=tool("call_2", "task", 4))
    say("item.updated", item=tool("call_2", "task", 1, input=ask))
    say("item.completed", item=tool("call_2", "task", 2, input=ask,
                                     output={"content": [{"type": "text", "text": "done"}]}))
say("item.completed", item={"id": "m1:reasoning", "type": "reasoning", "content": "hmm"})
say("item.completed", item={"id": "m1:message", "type": "agent_message", "content": answer})
if prompt == "unfinished":
    error = {"category": "runtime", "message": "it could not finish", "retryable": False}
    say("turn.failed", status="failed", error=error, durationMs=12)
    say("exec.completed", result={"type": "exec.result", "sessionId": session,
                                  "turnId": turn, "status": "failed", "error": error})
    print("mcode exec failed: it could not finish.", file=sys.stderr)
    raise SystemExit(4)
usage = {"inputTokens": 130, "outputTokens": 12, "cacheReadTokens": 90, "totalTokens": 142}
say("turn.completed", model=model, usage=usage, usageIncomplete=False, durationMs=7)
say("exec.completed", result={"type": "exec.result", "sessionId": session, "turnId": turn,
                              "status": "succeeded", "model": model, "usage": usage,
                              "output": answer})
"""


def _part(**event: Any) -> str:
    return line({"type": "message_update", "assistantMessageEvent": event})


def _ended(*content: dict[str, Any], **more: Any) -> str:
    return line(
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": list(content),
                "usage": {"input": 5, "output": 2, "cacheRead": 1},
                **more,
            },
        }
    )


_SETTLED = line({"type": "agent_settled"})

_SAID = (
    line({"type": "response", "command": "prompt", "success": True}),
    _part(type="thinking_end", content="hmm"),
    _part(type="toolcall_start", contentIndex=1, id="c1", toolName="bash"),
    _part(type="toolcall_delta", contentIndex=1, delta='{"command": "ls -la"'),
    _part(
        type="toolcall_end",
        contentIndex=1,
        toolCall={"id": "c1", "name": "bash", "arguments": {"command": "ls -la"}},
    ),
    _part(type="text_end", content="done"),
    "plain words pi printed\n",
    _ended({"type": "text", "text": "done"}),
    _SETTLED,
)


def thinking_rpc(
    monkeypatch: pytest.MonkeyPatch,
    *,
    answer: tuple[str, ...] = _SAID,
    default: str = "medium",
    refuse: str = "",
    on_set: Callable[[], str | None] | None = None,
) -> tuple[list[ScriptedProcess], list[str]]:
    """Pi and omp restore the session's level even when the model has changed."""
    saved: dict[str, str] = {}
    spawned: list[ScriptedProcess] = []
    prompts: list[str] = []

    def launch(argv: list[str], **kwargs: Any) -> ScriptedProcess:
        sid = (
            option(argv, "--session-id")
            or option(argv, "--resume")
            or f"s-{len(spawned) + 1}"
        )
        source = option(argv, "--fork") or sid
        baseline = "low" if option(argv, "--model") == "anthropic/other" else default
        level = option(argv, "--thinking") or saved.get(source, baseline)
        assert level != "inherit"  # RPC only

        def answers(told: str) -> Iterable[str] | None:
            nonlocal level
            cmd = json.loads(told)
            kind = cmd["type"]
            reply = {"type": "response", "command": kind, "id": cmd.get("id")}
            if ("lookup" if "--no-session" in argv else kind) == refuse:
                return (
                    line(reply | {"success": False, "error": "no model by that name"}),
                )
            if kind == "prompt":
                if level:
                    saved[sid] = level
                prompts.append(level)
                return answer
            if kind == "get_state":
                state = {"sessionId": sid}
                if level:
                    state["thinkingLevel"] = "low" if level == "auto" else level
                    state["configuredThinkingLevel"] = level
                reply["data"] = state
            if kind == "set_thinking_level":
                # Omp can replay the last saved level after a live "inherit".
                level = baseline if cmd["level"] == "inherit" else cmd["level"]
                if level:
                    saved[sid] = level
                if on_set:
                    error = on_set()
                    if error is None:
                        return None  # crashed after persistence
                    if error:
                        return (line(reply | {"success": False, "error": error}),)
            return (line(reply | {"success": True}),)

        proc = ScriptedProcess(argv, Script(answers), **kwargs)
        spawned.append(proc)
        return proc

    monkeypatch.setattr(subprocess, "Popen", launch)
    return spawned, prompts


def _item(method: str, thread: str, turn: str, **item: Any) -> dict[str, Any]:
    return {
        "method": f"item/{method}",
        "params": {"threadId": thread, "turnId": turn, "item": item},
    }


def _says(
    *items: dict[str, Any],
    total: tuple[int, int] = (0, 0),
    cached: int = 0,
    written: int = 0,
) -> CodexTurn:
    """A turn that says these items, spends `total` on the thread, and falls idle.

    `cached` is how much of that input the server says was read from the cache, and `written`
    how much was written to it.
    """

    def turn(proc: Process, thread: str, turn: str) -> None:
        proc.say(
            {
                "method": "turn/started",
                "params": {"threadId": thread, "turn": {"id": turn}},
            }
        )
        for one in items:
            kind = "completed" if one.pop("done", True) else "started"
            proc.say(_item(kind, thread, turn, **one))
        if any(total):
            proc.say(
                {
                    "method": "thread/tokenUsage/updated",
                    "params": {
                        "threadId": thread,
                        "tokenUsage": {
                            "total": {
                                "inputTokens": total[0],
                                "cachedInputTokens": cached,
                                "cacheWriteInputTokens": written,
                                "outputTokens": total[1],
                            },
                            "last": {
                                "inputTokens": total[0],
                                "cachedInputTokens": cached,
                                "cacheWriteInputTokens": written,
                                "outputTokens": total[1],
                            },
                        },
                    },
                }
            )
        proc.say(
            {
                "method": "turn/completed",
                "params": {
                    "threadId": thread,
                    "turn": {"id": turn, "status": "completed"},
                },
            },
            {
                "method": "thread/status/changed",
                "params": {"threadId": thread, "status": {"type": "idle"}},
            },
        )

    return turn


def _configured(
    layer: str = "sessionFlags",
    *,
    on: tuple[str, ...] = (),
    drawn: bool = False,
    agents: bool | None = None,
    **name: str,
) -> dict[str, Any]:
    """What `config/read` says of Codex's memory and its own agents, as 0.177.4 shapes it.

    The features `on` -- of its memory's two names and `multi_agent_v2` --,
    the features compacting in the background, `memories.generate_memories` at `drawn` and
    `agents.enabled` at `agents` (None unsaid), each said by `layer`.
    """
    origin = {"name": {"type": layer, **name}, "version": "sha256:0"}
    features = {
        one: one in on
        for one in (
            "memories",
            "memory_tool",
            "multi_agent_v2",
            "async_compaction",
            "async_compaction_root_only",
        )
    }
    return {
        "config": {
            "features": features,
            "memories": {"generate_memories": drawn},
            "agents": {"enabled": agents},
        },
        "origins": dict.fromkeys(
            (
                "features.memories",
                "features.memory_tool",
                "memories.generate_memories",
                "features.multi_agent_v2.enabled",
                "features.async_compaction",
                "features.async_compaction_root_only",
                "agents.enabled",
            ),
            origin,
        ),
    }


class CodexServer:
    """What the scripted `codex app-server` answers, and every call it was made."""

    def __init__(self, spawner: Spawner) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.turns: list[CodexTurn] = []
        self.refusing: dict[str, dict[str, Any]] = {}
        #: The calls this Codex has not got, refused every time they are made.
        self.lacking: set[str] = set()
        self.replies: list[dict[str, Any]] = []
        #: What to do once the driver has answered something the server asked, by its id.
        self.after: dict[int, Callable[[], None]] = {}
        #: What `skills/list` lists, and what a shell command prints and exits on.
        self.skills: list[dict[str, Any]] = []
        self.output: tuple[str, int] = ("", 0)
        #: Whether an operation's turn is preceded by a stray completion of another turn.
        self.stray = False
        #: What the server says before it answers the next start of a turn.
        self.early: list[dict[str, Any]] = []
        #: What `configRequirements/read` answers with, as codex-cli 0.163.0 shapes it.
        self.requirements: dict[str, Any] | None = None
        #: What `config/read` answers with: here, what its command line says of memory.
        self.configured: dict[str, Any] = _configured()
        self.configured_effort: str | None = None
        self.thread_effort: dict[tuple[Process, str], str | None] = {}
        self.ran: list[tuple[str, str | None]] = []
        self._threads = 0
        self._turned = 0
        spawner.replying(self._heard)

    def _heard(self, proc: Process, said: Any) -> None:
        method, ident = said.get("method"), said.get("id")
        if method is None:
            self.replies.append(said)  # an answer to something the server asked
            if (then := self.after.pop(int(ident or 0), None)) is not None:
                then()
            return
        params: dict[str, Any] = said.get("params") or {}
        self.calls.append((method, params))
        if ident is None:
            return
        if (refused := self.refusing.pop(method, None)) is not None:
            proc.say({"id": ident, "error": refused})
            return
        if method in self.lacking:
            proc.say(
                {"id": ident, "error": {"code": -32601, "message": "unknown method"}}
            )
            return
        if method in ("thread/start", "thread/fork"):
            self._threads += 1
            tid = f"th-{self._threads}"
            self.thread_effort[(proc, tid)] = self.configured_effort
            opened = {
                "thread": {"id": tid},
                "reasoningEffort": self.configured_effort,
            }
            proc.say({"id": ident, "result": opened})
        elif method == "thread/resume":
            tid = str(params.get("threadId") or "")
            level = self.thread_effort.setdefault((proc, tid), self.configured_effort)
            proc.say({"id": ident, "result": {"reasoningEffort": level}})
        elif method in ("turn/start", "review/start"):
            tid = str(params["threadId"])
            level = self.thread_effort.get((proc, tid), self.configured_effort)
            if "effort" in params:
                level = params["effort"]
            elif mode := params.get("collaborationMode"):
                chosen = mode.get("settings", {}).get("reasoning_effort")
                level = self.configured_effort if chosen is None else chosen
            self.thread_effort[(proc, tid)] = level
            self.ran.append((str(params.get("model") or ""), level))
            self._turned += 1
            turn = f"tu-{self._turned}"
            early, self.early = self.early, []
            proc.say(*early, {"id": ident, "result": {"turn": {"id": turn}}})
            answer = self.turns.pop(0) if self.turns else _says(_message("done"))
            answer(proc, tid, turn)
        elif method == "configRequirements/read":
            proc.say({"id": ident, "result": {"requirements": self.requirements}})
        elif method == "config/read":
            proc.say({"id": ident, "result": self.configured})
        elif method == "skills/list":
            listed = {"cwd": params["cwds"][0], "skills": self.skills, "errors": []}
            proc.say({"id": ident, "result": {"data": [listed]}})
        elif method in ("thread/shellCommand", "thread/compact/start"):
            # Answered with nothing, and done as a turn of the server's own that no answer
            # names, as codex-cli 0.163.0 does both.
            proc.say({"id": ident, "result": {}})
            if self.stray:
                # Said late of a turn already over, before the operation's own turn begins.
                proc.say(
                    {
                        "method": "turn/completed",
                        "params": {
                            "threadId": params["threadId"],
                            "turn": {"id": "tu-old", "status": "completed"},
                        },
                    }
                )
            self._turned += 1
            item = (
                {
                    "type": "commandExecution",
                    "id": "sh",
                    "command": f"/bin/zsh -lc {params['command']!r}",
                    "source": "userShell",
                    "aggregatedOutput": self.output[0],
                    "exitCode": self.output[1],
                }
                if method == "thread/shellCommand"
                else {"type": "contextCompaction", "id": "cc"}
            )
            _says(item)(proc, str(params["threadId"]), f"tu-{self._turned}")
        else:
            proc.say({"id": ident, "result": {}})

    def called(self, method: str) -> list[dict[str, Any]]:
        return [params for named, params in self.calls if named == method]


def _message(text: str, ident: str = "m1") -> dict[str, Any]:
    return {"type": "agentMessage", "id": ident, "text": text}


def _servers(spawner: Spawner) -> list[Process]:
    return [one for one in spawner.started if one.args[1:2] == ["app-server"]]


# Public aliases for consumers
codex_item = _item
codex_says = _says
codex_configured = _configured
codex_message = _message
codex_servers = _servers
pi_part = _part
pi_ended = _ended
PI_SAID = _SAID

#: A Claude that spends on the model it was started at: at the one a turn starts at it writes
#: six output tokens and crashes; at the one the turn falls back to it writes four, reported
#: as its message lands and again in the result it ends on.
CLAUDE_SPENDING = r"""
note()
session = flags.get("--session-id") or flags.get("--resume") or "s-none"
model = flags["--model"]
out({"type": "system", "subtype": "init", "session_id": session, "model": model,
     "served_by_anthropic": True, "apiKeySource": "none"})
for line in sys.stdin:
    held = json.loads(line)
    if held.get("type") == "control_request":
        continue
    note(held["message"]["content"][0]["text"])
    spent = {"model-cheap": 6, "model-dear": 4}[model]
    out({"type": "assistant", "message": {"id": "m-" + model, "model": model,
         "content": [{"type": "text", "text": "working"}],
         "usage": {"output_tokens": spent}}})
    if model == "model-cheap":
        print("claude: something broke", file=sys.stderr, flush=True)
        sys.exit(3)
    out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
         "result": "done", "usage": {"output_tokens": spent},
         "modelUsage": {model: {"outputTokens": spent}}})
"""
