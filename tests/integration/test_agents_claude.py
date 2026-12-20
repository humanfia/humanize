"""Claude Code, driven through `ClaudeCodeAgent` against a stand-in `claude` on PATH.

The stand-in speaks `--input-format stream-json --output-format stream-json`: it opens with a
`system/init` naming the session, reads one user message per line on stdin and answers each
with an `assistant` message and a `result`. What it does is chosen by the prompt, so each test
says the turn it wants by what it asks.
"""

from __future__ import annotations

import dataclasses
import json
import shlex
import subprocess
import threading
import time
from collections import Counter
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel

from hmz.coganchor import nous, prices
from hmz.coganchor.agents import (
    Budget,
    Event,
    Failed,
    Moment,
    Occasion,
    Unrecoverable,
    Unserved,
    Verdict,
)
from hmz.coganchor.agents.allowance import MILLION, Allowance, Ledger
from hmz.coganchor.fence import Fence
from hmz.harnessdrivers.builtin.claude.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
)
from hmz.model.budget import Billing, Counting
from hmz.model.chat import resolve
from tests.homes import setting
from tests.integration.doubles_agents import Standins, kinds, standins

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from hmz.coganchor.agents import Usage
    from hmz.harnessdrivers.builtin.claude.claude_agent import ClaudeCodeSession

CONFIG = ClaudeCodeAgentConfig(model="claude-stand-in", effort="high")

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


class _Bills:
    """What a session's attempts were charged, model by model over them all, and how exactly."""

    def __init__(self, session: ClaudeCodeSession) -> None:
        self._attempts: list[tuple[Mapping[str, Usage], bool]] = []
        session.bills(self._opened)

    def _opened(
        self, agent: object
    ) -> Callable[[Mapping[str, Usage], Counting, Billing], None]:
        del agent
        self._attempts.append(({}, True))
        at = len(self._attempts) - 1

        def bill(
            told: Mapping[str, Usage], counting: Counting, _billing: Billing
        ) -> None:
            self._attempts[at] = (told, counting is Counting.EXACT)

        return bill

    def __call__(self) -> dict[str, Counter[str]]:
        total: dict[str, Counter[str]] = {}
        for one, _ in self._attempts:
            for model, usage in one.items():
                hour = {"1h": usage.hour} if usage.hour else {}
                total.setdefault(model, Counter()).update(
                    {**usage, **usage.tiered, **hour}
                )
        return total

    @property
    def exact(self) -> bool:
        """Whether every attempt's charge was last told as exactly what it spent."""
        return all(exact for _, exact in self._attempts)


def _billing(session: ClaudeCodeSession) -> _Bills:
    """Has `session` billed, and answers what each model has been charged over its attempts."""
    return _Bills(session)


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Standins:
    held = standins(tmp_path, monkeypatch)
    held.install("claude", CLAUDE)
    return held


class Shape(BaseModel):
    value: str


def test_a_turn_says_what_it_did_and_what_it_spent(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    said = list(session.stream("hello"))

    assert kinds(said) == ["reasoning", "tool", "text", "result"]
    assert said[1].text == "Bash echo hello"
    assert said[-1].text == "hello"
    assert dict(said[-1].tokens) == {"claude-stand-in": 8}
    assert said[-1].spent.output == 3
    assert session.spent().output == 3
    (launch,) = (one for one in claude.calls() if not one.stdin)
    assert launch.flag("--model") == "claude-stand-in"
    assert launch.flag("--effort") == "high"
    assert launch.flag("--output-format") == "stream-json"
    assert launch.env["HMZ_TEST_INHERITED"] == "from-the-flow"


def test_every_model_a_turn_ran_is_charged_what_it_spent(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    told: list[Mapping[str, Usage]] = []
    session.bills(lambda _: lambda charged, _counting, _billing: told.append(charged))

    assert session("fleet") == "found"

    # Each at the model that spent it, the one only the totals name too, and none twice --
    # nor ever, on the way, the totals' own at a model they do not name it of.
    assert {model: Counter(usage) for model, usage in told[-1].items()} == {
        "claude-haiku-4-5": Counter(input=10, output=2),
        "claude-stand-in": Counter(input=5, output=3),
        "claude-sidekick": Counter(input=7, output=1),
    }
    assert all(
        one["claude-stand-in"].input <= 5 for one in told if "claude-stand-in" in one
    )


def test_one_model_spelled_two_ways_is_counted_once_and_two_releases_are_two(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    assert session("refined") == "refined"

    # Each model at the name its total gives it, once, however the messages spelled it; and
    # each release of Haiku at its own.
    assert charged() == {
        "claude-stand-in-20251001": Counter(input=10, output=5),
        "claude-haiku-4-5-20251001": Counter(input=4, output=2),
        "claude-haiku-4-5-20260101": Counter(input=7, output=1),
    }


def test_a_request_whose_start_names_no_model_is_charged_once_at_the_one_it_names_later(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    assert session("guessed") == "guessed"

    # Not at the model it was guessed to be, which the totals say spent only its own request.
    assert charged() == {
        "claude-stand-in": Counter(input=5, output=3),
        "claude-other": Counter(input=10, output=5),
    }


def test_what_the_totals_say_a_model_spent_is_charged_at_it_whatever_was_guessed(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    assert session("unnamed") == "unnamed"

    assert charged() == {"claude-other": Counter(input=4, output=5)}


def test_a_request_moved_to_the_model_it_names_is_read_against_that_models_line(
    claude: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = {"claude-stand-in": 100, "claude-other": 200}

    def tiered(
        request: Mapping[str, float], model: str, **_: float
    ) -> dict[str, float]:
        line = lines.get(model)
        past = request.get("input", 0.0)
        return {f"input>{line}": past} if line is not None and past > line else {}

    monkeypatch.setattr(prices, "tiered", tiered)
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    assert session("tiered") == "long"

    # Past the line of the model that served it, and not past the one it was guessed to be.
    other = charged()["claude-other"]
    assert other.get("input>200") == 240
    assert "input>100" not in other


#: The models of the scripts below: a model's undated name and two releases of it.
_U, _A, _B = "claude-y", "claude-y-20250101", "claude-y-20260101"


def _lines(
    request: Mapping[str, float], model: str, *, tier: str = "", **_: float
) -> dict[str, float]:
    """Long-context lines: 300 for the undated name, 200 and 300 for the newer release.

    On every kind of a request whose prompt is past a line of its model, at the furthest; and
    of a request served at a dearer tier, at the tier, past a line at both.
    """
    prompt = sum(
        request.get(kind, 0.0) for kind in ("input", "cache_read", "cache_write")
    )
    lines = {_U: (300,), _B: (200, 300)}.get(model, ())
    line = max((one for one in lines if prompt > one), default=0)
    mark = ">".join(str(one) for one in (tier, line) if one)
    if not mark:
        return {}
    return {f"{kind}>{mark}": n for kind, n in request.items() if n and ">" not in kind}


def _say(
    named: str,
    model: str,
    inputs: int,
    output: int,
    cached: int = 0,
    how: str = "closed",
    **more: dict[str, object],
) -> dict[str, object]:
    """One message of a script: as the stream shows it closing, opening only, or as an event.

    `usage` adds to what its start says it cost, and `delta` is what its delta says in place
    of its output.
    """
    return {"say": [named, model, inputs, output, cached, how, more]}


#: Scripts of answers whose cost can be said exactly, or cannot: the prompts, each a list of
#: tries of steps; the model the agent runs on; what each model is charged over every attempt,
#: by kind with its surcharges; and whether every attempt was charged exactly.
_SCRIPTS: dict[
    str,
    tuple[
        dict[str, list[list[dict[str, object]]]], str, dict[str, dict[str, int]], bool
    ],
] = {
    # Each request whose model is the one its name can be, its final usage known: exact.
    "named": (
        {"p": [[_say("m1", _B, 10, 3), {"totals": {_B: [10, 3, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 10, "output": 3}},
        True,
    ),
    # Requests whose name either release could be: the totals charged, and not exact.
    "two releases": (
        {
            "p": [
                [
                    _say("m1", _U, 160, 8),
                    _say("m2", _U, 140, 2, 100),
                    {"totals": {_A: [160, 8, 0], _B: [140, 2, 100]}},
                ]
            ]
        },
        "claude-stand-in",
        {
            _A: {"input": 160, "output": 8},
            _B: {"input": 140, "output": 2, "cache_read": 100},
        },
        False,
    ),
    "crowded": (
        {
            "p": [
                [
                    _say("m1", _U, 6, 1),
                    _say("m2", _U, 5, 1),
                    _say("m3", _U, 4, 1),
                    {"totals": {_U: [9, 2, 0], _B: [6, 1, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_U: {"input": 9, "output": 2}, _B: {"input": 6, "output": 1}},
        False,
    ),
    "long either": (
        {
            "p": [
                [
                    _say("m1", _U, 190, 60),
                    _say("m2", _U, 30, 1),
                    _say("m3", _U, 210, 1),
                    _say("m4", _U, 10, 60),
                    {"totals": {_A: [220, 61, 0], _B: [220, 61, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_A: {"input": 220, "output": 61}, _B: {"input": 220, "output": 61}},
        False,
    ),
    # One release its name can be, past that release's line rather than its own: exact, at
    # the release's line.
    "its release's line": (
        {"p": [[_say("m1", _U, 240, 2), {"totals": {_B: [240, 2, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 240, "output": 2, "input>200": 240, "output>200": 2}},
        True,
    ),
    # Its final usage never said: what the total holds beyond its start may be another
    # request's, whose output no surcharge is due on.
    "final unsaid": (
        {
            "p": [
                [
                    _say("m1", _B, 240, 1, how="assistant"),
                    {"totals": {_B: [240, 10, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 240, "output": 10, "input>200": 240, "output>200": 1}},
        False,
    ),
    # A delta that says nothing of what its message came to does not close it.
    "delta unsaid": (
        {"p": [[_say("m1", _B, 240, 10, delta={}), {"totals": {_B: [240, 10, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 240, "output": 10, "input>200": 240, "output>200": 1}},
        False,
    ),
    # Neither, nor a request no id tells apart, where the total happens to match it.
    "final unsaid, matched": (
        {
            "p": [
                [
                    _say("m1", _B, 240, 10, how="assistant"),
                    {"totals": {_B: [240, 10, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 240, "output": 10, "input>200": 240, "output>200": 10}},
        False,
    ),
    "delta unsaid, matched": (
        {"p": [[_say("m1", _B, 240, 1, delta={}), {"totals": {_B: [240, 1, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 240, "output": 1, "input>200": 240, "output>200": 1}},
        False,
    ),
    "unidentified, matched": (
        {"p": [[_say("", _B, 10, 3), {"totals": {_B: [10, 3, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 10, "output": 3}},
        False,
    ),
    # A request the stream never showed, under every line there is: not exact all the same.
    "unheard": (
        {"p": [[_say("m1", _B, 10, 1), {"totals": {_B: [150, 3, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 150, "output": 3}},
        False,
    ),
    # A kind the total holds that its one request never said.
    "kind unsaid": (
        {"p": [[_say("m1", _B, 190, 10), {"totals": {_B: [190, 10, 20]}}]]},
        "claude-stand-in",
        {_B: {"input": 190, "output": 10, "cache_read": 20}},
        False,
    ),
    # A request settled once and said again in a later answer is no request of that one.
    "replayed": (
        {
            "first": [[_say("m1", _B, 10, 1), {"totals": {_B: [10, 1, 0]}}]],
            "then": [[_say("m1", _B, 10, 1), {"totals": {_B: [220, 4, 0]}}]],
        },
        "claude-stand-in",
        {_B: {"input": 220, "output": 4}},
        False,
    ),
    # Two requests no id tells apart.
    "unidentified": (
        {
            "p": [
                [
                    _say("", _B, 120, 1),
                    _say("", _B, 0, 1, 120),
                    {"totals": {_B: [120, 2, 120]}},
                ]
            ]
        },
        "claude-stand-in",
        {
            _B: {
                "input": 120,
                "output": 2,
                "cache_read": 120,
                "input>200": 120,
                "output>200": 1,
                "cache_read>200": 120,
            }
        },
        False,
    ),
    # The hour its writes went to, said by the request and not by the total: exact, at it.
    "hour unstated": (
        {
            "p": [
                [
                    _say(
                        "m1",
                        _B,
                        6,
                        500,
                        usage={
                            "cache_creation_input_tokens": 100,
                            "cache_creation": {"ephemeral_1h_input_tokens": 100},
                        },
                    ),
                    {"totals": {_B: [6, 500, 0, 100]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 6, "output": 500, "cache_write": 100, "1h": 100}},
        True,
    ),
    # Said by the total and by no request: whose writes went to the hour is not known.
    "hour unplaced": (
        {
            "p": [
                [
                    _say("m1", _B, 201, 1, usage={"cache_creation_input_tokens": 40}),
                    _say("m2", _B, 1, 1, usage={"cache_creation_input_tokens": 40}),
                    {"totals": {_B: [202, 2, 0, 80, 40]}},
                ]
            ]
        },
        "claude-stand-in",
        {
            _B: {
                "input": 202,
                "output": 2,
                "cache_write": 80,
                "1h": 40,
                "input>200": 201,
                "output>200": 1,
                "cache_write>200": 40,
            }
        },
        False,
    ),
    # A request whose delta takes it past a further line than its start: the nearer line's
    # surcharge was charged as it went.
    "further line": (
        {
            "p": [
                [
                    _say(
                        "m1",
                        _B,
                        240,
                        2,
                        delta={"output_tokens": 2, "cache_read_input_tokens": 100},
                    ),
                    {"totals": {_B: [240, 2, 100]}},
                ]
            ]
        },
        "claude-stand-in",
        {
            _B: {
                "input": 240,
                "output": 2,
                "cache_read": 100,
                "input>300": 240,
                "output>300": 2,
                "cache_read>300": 100,
            }
        },
        False,
    ),
    # A result saying it spent, and no model's totals.
    "spent untotalled": ({"p": [[{"spent": [40, 3]}]]}, "claude-stand-in", {}, False),
    # A gateway's name for the model it is bound to is that model, whichever name the totals
    # give it.
    "gateway": (
        {
            "p": [
                [
                    _say("m1", "deepseek-v4-pro", 10, 3),
                    _say("m2", "deepseek-v4-pro", 5, 1),
                    {
                        "totals": {
                            "hosting/deepseek-v4-pro": [10, 3, 0],
                            "deepseek-v4-pro": [5, 1, 0],
                        }
                    },
                ]
            ]
        },
        "hosting/deepseek-v4-pro",
        {"hosting/deepseek-v4-pro": {"input": 15, "output": 4}},
        True,
    ),
    # Lost after what the conversation wrote down: its totals charged as a result's are -- a
    # gateway's name read as its model -- and the next try fresh.
    "gateway lost": (
        {
            "p": [
                [
                    _say("m1", "deepseek-v4-pro", 10, 3),
                    {"written": {"hosting/deepseek-v4-pro": [10, 3, 0]}},
                    {"exit": 1},
                ],
                [
                    _say("m2", "deepseek-v4-pro", 1, 1),
                    {"totals": {"hosting/deepseek-v4-pro": [1, 1, 0]}},
                ],
            ]
        },
        "hosting/deepseek-v4-pro",
        {"hosting/deepseek-v4-pro": {"input": 11, "output": 4}},
        True,
    ),
    # Lost, its requests' names either release written down could be.
    "lost between releases": (
        {
            "p": [
                [
                    _say("m1", _U, 6, 1),
                    _say("m2", _U, 5, 1),
                    {"written": {_A: [6, 1, 0], _B: [5, 1, 0]}},
                    {"exit": 1},
                ],
                [_say("m3", _B, 1, 1), {"totals": {_B: [1, 1, 0]}}],
            ]
        },
        "claude-stand-in",
        {_A: {"input": 6, "output": 1}, _B: {"input": 6, "output": 2}},
        False,
    ),
    # Lost, a request under a model the totals written down leave out: kept as it was heard,
    # since they may be older than it, and not exact.
    "lost elsewhere": (
        {
            "p": [
                [
                    _say("m1", "claude-elsewhere", 3, 1),
                    {"written": {_B: [0, 0, 0]}},
                    {"exit": 1},
                ],
                [_say("m2", _B, 1, 1), {"totals": {_B: [1, 1, 0]}}],
            ]
        },
        "claude-stand-in",
        {"claude-elsewhere": {"input": 3, "output": 1}, _B: {"input": 1, "output": 1}},
        False,
    ),
    # Lost after a request said whole that what was written down, older, does not hold.
    "older checkpoint": (
        {
            "p": [
                [
                    _say("m1", _B, 10, 4),
                    {"written": {_B: [10, 3, 0]}},
                    {"exit": 1},
                ],
                [_say("m2", _B, 1, 1), {"totals": {_B: [1, 1, 0]}}],
            ]
        },
        "claude-stand-in",
        {_B: {"input": 11, "output": 4}},
        False,
    ),
    # Lost while a request was still being written: whether what was written down holds it
    # is not known, so only that is charged, and not exactly.
    "lost while writing": (
        {
            "p": [
                [
                    _say("m1", _B, 10, 3, how="open"),
                    {"written": {_B: [10, 3, 0]}},
                    {"exit": 1},
                ],
                [_say("m2", _B, 1, 1), {"totals": {_B: [1, 1, 0]}}],
            ]
        },
        "claude-stand-in",
        {_B: {"input": 11, "output": 4}},
        False,
    ),
    # A request naming no model, charged meanwhile at the agent's own: settled at the one
    # total that rose to hold it, and not exact.
    "naming none": (
        {"p": [[_say("m1", "", 10, 3), {"totals": {_B: [10, 3, 0]}}]]},
        _A,
        {_B: {"input": 10, "output": 3}},
        False,
    ),
    # Nor where the agent's own model is the one that rose: no model is guessed.
    "naming none, own model": (
        {"p": [[_say("m1", "", 10, 3), {"totals": {_B: [10, 3, 0]}}]]},
        _B,
        {_B: {"input": 10, "output": 3}},
        False,
    ),
    # A request under a model no total gives, the rest held exactly: what it spent is not
    # in what is charged.
    "named elsewhere": (
        {
            "p": [
                [
                    _say("m1", _B, 5, 1),
                    _say("m2", "claude-elsewhere", 10, 3),
                    {"totals": {_B: [5, 1, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 5, "output": 1}},
        False,
    ),
    # Totals below what was settled: a counter gone back, from where nothing knows.
    "gone back": (
        {
            "first": [[_say("m1", _B, 10, 3), {"totals": {_B: [10, 3, 0]}}]],
            "then": [[{"totals": {_B: [8, 3, 0]}}]],
        },
        "claude-stand-in",
        {_B: {"input": 10, "output": 3}},
        False,
    ),
    # Lost with nothing written down: what it spent beyond what was heard is not known.
    "lost unwritten": (
        {
            "p": [
                [_say("m1", _B, 6, 1), {"exit": 1}],
                [_say("m2", _B, 1, 1), {"totals": {_B: [1, 1, 0]}}],
            ]
        },
        "claude-stand-in",
        {_B: {"input": 7, "output": 2}},
        False,
    ),
    # A request its start says was served fast, and its delta says nothing of: settled by
    # the totals at the fast tier, as it was charged as it came.
    "fast": (
        {
            "p": [
                [
                    _say("m1", _B, 10, 3, usage={"speed": "fast"}),
                    {"totals": {_B: [10, 3, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 10, "output": 3, "input>fast": 10, "output>fast": 3}},
        True,
    ),
    # A request said to be served at the standard speed and then on the priority tier,
    # which are apart: at that tier, and exact.
    "priority": (
        {
            "p": [
                [
                    _say("m1", _B, 10, 3, usage={"speed": "standard"}),
                    _say(
                        "m1",
                        _B,
                        10,
                        3,
                        0,
                        "assistant",
                        usage={"service_tier": "priority"},
                    ),
                    {"totals": {_B: [10, 3, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 10, "output": 3, "input>priority": 10, "output>priority": 3}},
        True,
    ),
    # One-hour writes its request said, and totals saying no writes: none charged.
    "unwritten": (
        {
            "p": [
                [
                    _say(
                        "m1",
                        _B,
                        10,
                        3,
                        usage={
                            "cache_creation_input_tokens": 100,
                            "cache_creation": {"ephemeral_1h_input_tokens": 100},
                        },
                    ),
                    {"totals": {_B: [10, 3, 0]}},
                ]
            ]
        },
        "claude-stand-in",
        {_B: {"input": 10, "output": 3}},
        False,
    ),
    # Totals holding less of a kind than its request said: not exact, and no surcharge on
    # what they dropped.
    "dropped": (
        {"p": [[_say("m1", _B, 300, 10), {"totals": {_B: [300, 4, 0]}}]]},
        "claude-stand-in",
        {_B: {"input": 300, "output": 4, "input>200": 300, "output>200": 4}},
        False,
    ),
    # Totals saying the model searched the web, which no price prices: not exact, and no
    # search is a token.
    "searched": (
        {"p": [[_say("m1", _B, 10, 3), {"totals": {_B: [10, 3, 0, 0, 0, 2]}}]]},
        "claude-stand-in",
        {_B: {"input": 10, "output": 3}},
        False,
    ),
}


@pytest.mark.parametrize("case", list(_SCRIPTS))
def test_an_answer_is_charged_exactly_or_said_not_to_be(
    claude: Standins, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    script, model, bill, exact = _SCRIPTS[case]
    (claude.bin / "script.json").write_text(json.dumps(script))
    monkeypatch.setattr(prices, "tiered", _lines)
    session = ClaudeCodeAgent(ClaudeCodeAgentConfig(model=model, effort="high")).new()
    charged = _billing(session)

    for prompt in script:
        assert session(prompt) == "done"

    assert charged() == {name: Counter(kinds) for name, kinds in bill.items()}
    assert charged.exact is exact


@pytest.mark.parametrize(
    ("said", "exact"), [({"speed": "standard"}, True), ({}, False)]
)
def test_a_request_asked_to_be_fast_is_exact_only_where_it_says_how_fast_it_was(
    claude: Standins,
    monkeypatch: pytest.MonkeyPatch,
    said: dict[str, object],
    exact: bool,
) -> None:
    script = {"p": [[_say("m1", _B, 10, 3, usage=said), {"totals": {_B: [10, 3, 0]}}]]}
    (claude.bin / "script.json").write_text(json.dumps(script))
    monkeypatch.setattr(prices, "tiered", _lines)
    config = ClaudeCodeAgentConfig(model="claude-stand-in", effort="high")
    session = ClaudeCodeAgent(dataclasses.replace(config, service_tier="fast")).new()
    charged = _billing(session)

    assert session("p") == "done"

    # Served at the standard tier where it says so, as a fast request may fall back to it;
    # where nothing says, as a gateway may never, not known to have been.
    assert charged() == {_B: Counter(input=10, output=3)}
    assert charged.exact is exact


def test_totals_resumed_from_go_on_from_what_was_restored(claude: Standins) -> None:
    # A hundred charged; the conversation written down at sixty; resumed, its totals at 110.
    (claude.bin / "script.json").write_text(
        json.dumps(
            {
                "first": [
                    [
                        _say("m1", _B, 100, 0),
                        {"totals": {_B: [100, 0, 0]}},
                        {"written": {_B: [60, 0, 0]}},
                    ]
                ],
                "second": [[_say("m2", _B, 50, 0), {"totals": {_B: [110, 0, 0]}}]],
            }
        )
    )
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)
    assert session("first") == "done"
    session.effort = (
        "low"  # another process, resuming the conversation from what it restores
    )

    assert session("second") == "done"

    # Fifty, from the sixty restored: never ten, from the hundred charged.
    assert charged() == {_B: Counter(input=150)}
    assert charged.exact


def test_totals_restored_from_a_file_that_will_not_be_read_are_not_known(
    claude: Standins,
) -> None:
    (claude.bin / "script.json").write_text(
        json.dumps(
            {
                "first": [
                    [
                        _say("m1", _B, 100, 10),
                        {"totals": {_B: [100, 10, 0]}},
                        {"written": {_B: [100, 10, 0]}},
                    ]
                ],
                "second": [[_say("m2", _B, 10, 1), {"totals": {_B: [110, 11, 0]}}]],
            }
        )
    )
    agent = ClaudeCodeAgent(CONFIG)
    session = agent.new()
    charged = _billing(session)
    assert session("first") == "done"
    kept = agent.kept()
    assert kept is not None
    (written,) = kept.glob("projects/*/*.jsonl")
    written.chmod(0)
    session.effort = "low"  # another process, which resumes the conversation

    assert session("second") == "done"

    # Gone on from the last totals, the likeliest start and not a known one.
    assert charged() == {_B: Counter(input=110, output=11)}
    assert not charged.exact


def test_totals_said_again_add_nothing(claude: Standins) -> None:
    (claude.bin / "script.json").write_text(
        json.dumps(
            {
                "first": [[_say("m1", _B, 10, 3), {"totals": {_B: [10, 3, 0]}}]],
                "again": [[{"totals": {_B: [10, 3, 0]}}]],
            }
        )
    )
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)
    assert session("first") == "done"

    assert session("again") == "done"

    assert charged() == {_B: Counter(input=10, output=3)}
    assert charged.exact


def test_a_request_said_again_after_its_totals_is_not_charged_again(
    claude: Standins,
) -> None:
    (claude.bin / "script.json").write_text(
        json.dumps(
            {
                "first": [[_say("m1", _B, 10, 3), {"totals": {_B: [10, 3, 0]}}]],
                "next": [
                    [
                        _say("m1", _B, 10, 3, how="assistant"),
                        _say("m2", _B, 5, 1),
                        {"totals": {_B: [15, 4, 0]}},
                    ]
                ],
            }
        )
    )
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)
    assert session("first") == "done"

    assert session("next") == "done"

    # The first request said again in the next answer adds nothing to what the totals say.
    assert charged() == {_B: Counter(input=15, output=4)}


def test_a_fresh_conversation_counts_from_nothing(claude: Standins) -> None:
    # The first try loses its connection with nothing written down; the next opens a
    # conversation of its own, whose totals start from nothing.
    (claude.bin / "script.json").write_text(
        json.dumps(
            {
                "p": [
                    [_say("m1", _B, 6, 1), {"exit": 1}],
                    [_say("m2", _B, 5, 1), {"totals": {_B: [5, 1, 0]}}],
                ],
            }
        )
    )
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    assert session("p") == "done"

    # The lost try's six as heard, not exact; the fresh conversation's five, exactly.
    assert charged() == {_B: Counter(input=11, output=2)}
    assert not charged.exact


def test_spellings_no_total_gives_are_counted_once_and_releases_kept_apart(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    assert session("spellings") == "spelled"

    # Twenty-one tokens, each counted once and at the release its total names: the totals
    # are what each model spent, however its messages spelled it.
    assert charged() == {
        "claude-x-20250101": Counter(output=9),
        "claude-y-20250101": Counter(output=5),
        "claude-y-20260101": Counter(output=7),
    }


def test_a_request_is_charged_from_its_start_at_the_model_it_was_started_on(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    with pytest.raises(Failed):
        session("partial")

    # The message naming no model at its start's, and the request that never closed at what
    # its start said, under the model its long-context mark is on.
    assert charged() == {
        "claude-other": Counter(input=7, output=2),
        "claude-stand-in": Counter(input=123, output=1),
    }


def test_a_chat_s_native_input_is_served_as_claude_s_own_prompt_would(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    session = agent.new()

    assert session("one") == "one"
    natives = {(one.sigil, one.name): one.how for one in session.natives()}
    assert natives[("/", "compact")] == "pass"
    assert natives[("/", "tidy")] == "pass"
    assert natives[("/", "config")] == "refuse"
    assert natives[("/", "model")] == "call"
    assert ("/", "clear") not in natives
    said = list(session.stream("/model claude-other", native=True))
    assert kinds(said) == ["result"]
    assert said[-1].text == "Set model to claude-other"
    assert agent.config.model == "claude-other"
    compacted = list(session.stream("/compact", native=True))
    assert compacted[-1].text == "/compact"
    assert session("two") == "two"

    launches = {one.pid for one in claude.calls()}
    assert len(launches) == 1  # the model moved without the process being started again
    told = [one.stdin for one in claude.calls() if one.stdin]
    assert told == [
        "one",
        json.dumps({"subtype": "set_model", "model": "claude-other"}),
        "/compact",
        "two",
    ]


@pytest.mark.parametrize(
    ("line", "said"),
    [("/model claude-other", "Set model to claude-other"), ("/effort low", None)],
)
def test_a_model_or_effort_typed_as_a_chat_s_first_line_is_called(
    claude: Standins, line: str, said: str | None
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    session = agent.new()

    # What a chat does with a line: reads it against the catalogue, here before any turn.
    read = resolve(
        line,
        catalog=session.natives(),
        flows=frozenset(),
        prefer="native",
        listed=False,
    )
    assert read.kind == "native"
    assert read.entry is not None
    assert read.entry.how == "call"
    answered = list(session.stream(line, native=read.kind == "native"))

    assert kinds(answered) == ["result"]
    assert said is None or answered[-1].text == said
    assert (
        agent.config != CONFIG
    )  # the agent the chat records is the one it was moved to
    assert not [
        one.stdin for one in claude.calls() if one.stdin
    ]  # nothing was said to it
    # A `/` line naming no entry is still text before the first turn (`daemon/agents.md` 17.10.4).
    unknown = resolve(
        "/compact",
        catalog=session.natives(),
        flows=frozenset(),
        prefer="native",
        listed=False,
    )
    assert unknown.kind == "prose"


def test_one_process_holds_the_session_across_turns(claude: Standins) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    session = agent.new()

    assert session("one") == "one"
    assert session("two") == "two"

    calls = claude.calls()
    assert len({one.pid for one in calls}) == 1
    assert claude.said() == ["one", "two"]
    assert calls[0].flag("--session-id") == session.id
    assert agent.opened == [session.id]


def test_a_session_restarted_for_another_shape_is_resumed_by_the_new_process(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    assert session("plain") == "plain"
    assert session("shaped", schema=Shape) == Shape(value="shaped")

    first, second = (one for one in claude.calls() if not one.stdin)
    assert first.pid != second.pid
    assert first.flag("--session-id") == session.id
    assert second.flag("--resume") == session.id
    assert second.flag("--session-id") is None


def test_two_sessions_are_two_conversations(claude: Standins) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    first, second = agent.new(), agent.new()

    first("a")
    second("b")

    assert first.id != second.id
    assert set(agent.opened) == {first.id, second.id}


def test_a_turn_held_to_a_shape_answers_with_the_object(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    answered = session("shaped", schema=Shape)

    assert answered == Shape(value="shaped")
    launch = claude.calls()[0]
    assert json.loads(launch.flag("--json-schema") or "")["title"] == "Shape"


def test_a_result_marked_as_an_error_is_a_failed_turn(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    with pytest.raises(subprocess.CalledProcessError, match="it could not finish"):
        session("unfinished")
    assert session("unfinished", suppress=True) == ""


def test_a_turn_at_the_models_output_token_maximum_lands_cut_short(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    assert session("ceiling") == "halfway"
    assert session("onwards") == "onwards"
    assert len({one.pid for one in claude.calls()}) == 1
    assert [one.stdin for one in claude.calls() if one.stdin] == ["ceiling", "onwards"]


def test_a_failure_from_a_claude_still_up_is_said_without_waiting_on_it(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    began = time.monotonic()
    with pytest.raises(Failed, match="it would not") as failed:
        session("refused")

    assert time.monotonic() - began < 4
    assert "not today" in str(failed.value.stderr)


def test_a_claude_that_exits_mid_turn_fails_it_with_what_it_said(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()

    with pytest.raises(Failed) as failed:
        session("crash")

    assert failed.value.returncode == 3
    assert "something broke" in str(failed.value.stderr)
    with pytest.raises(RuntimeError):
        _ = session.id


def test_output_that_is_not_the_protocol_is_skipped_and_the_exit_fails_the_turn(
    claude: Standins,
) -> None:
    with pytest.raises(Failed):
        ClaudeCodeAgent(CONFIG).new()("garbage")


def test_a_turn_that_has_gone_silent_is_ended_by_the_watchdog(
    claude: Standins, monkeypatch: pytest.MonkeyPatch
) -> None:
    setting("watchdog", value=1)

    with pytest.raises(Failed):
        ClaudeCodeAgent(CONFIG).new()("hang")


def _tries(claude: Standins) -> list[tuple[str | None, str | None]]:
    """What each process of `claude` was started holding: `--session-id` and `--resume`."""
    started = {one.pid: one for one in claude.calls("claude")}.values()
    return [(one.flag("--session-id"), one.flag("--resume")) for one in started]


def _dropping(claude: Standins, times: int) -> None:
    """Has the stand-in lose its connection `times` times, and hold resumes to what it kept."""
    (claude.bin / "drops").write_text(str(times))
    (claude.bin / "strict").write_text("")


def test_an_opening_turn_the_model_had_worked_on_is_tried_again_in_its_conversation(
    claude: Standins,
) -> None:
    _dropping(claude, 1)
    session = ClaudeCodeAgent(CONFIG).new()

    answer = session("drop")

    (opened, _), again = _tries(claude)
    assert again == (None, opened)
    assert answer == f"done in {opened}"
    assert session.id == opened
    # Two messages of 10 in and 5 out: Claude's totals on resuming carry the first, which
    # was counted as it came.
    assert (session.spent().input, session.spent().output) == (20, 10)
    # Told to carry on rather than asked again, which the conversation holds already.
    heard = claude.said()
    assert heard.count("drop") == 1
    assert any(one.startswith("Your last reply was cut off") for one in heard)


def test_an_opening_turn_the_api_refused_is_tried_again_in_a_conversation_of_its_own(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    nous.retrying(agent.spec, 1, "constant", 0)
    _dropping(claude, 1)
    (claude.bin / "rejects").write_text("")
    session = agent.new()

    session("drop")

    (first, resumed), (second, resumed_again) = _tries(claude)
    assert (resumed, resumed_again) == (None, None)
    assert first != second


@pytest.mark.parametrize("said", ["drop early", "drop unkept", "drop unwritten"])
def test_an_opening_turn_with_nothing_kept_to_go_on_with_starts_again(
    claude: Standins, said: str
) -> None:
    _dropping(claude, 1)
    session = ClaudeCodeAgent(CONFIG).new()

    session(said)

    (first, resumed), (second, resumed_again) = _tries(claude)
    assert (resumed, resumed_again) == (None, None)
    assert None not in (first, second)
    assert first != second
    assert session.id == second
    assert claude.said().count(said) == 2


def test_a_conversation_claude_will_not_resume_is_started_over(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    nous.retrying(agent.spec, 2, "constant", 0)
    _dropping(claude, 1)
    (claude.bin / "refuses").write_text("")
    session = agent.new()

    session("drop")

    (opened, _), again, fresh = _tries(claude)
    assert again == (None, opened)
    assert fresh[1] is None
    assert fresh[0] not in (None, opened)


@pytest.mark.parametrize("mute", [False, True], ids=["silent", "mute"])
def test_an_answer_claude_wrote_down_but_never_said_is_gone_on_with(
    claude: Standins, mute: bool
) -> None:
    _dropping(claude, 1)
    if mute:
        (claude.bin / "mute").write_text("")
    session = ClaudeCodeAgent(CONFIG).new()

    session("drop silent")

    (opened, _), again = _tries(claude)
    assert again == (None, opened)
    assert session.id == opened
    # What the first message cost was written down but never said: counted once all the same.
    assert (session.spent().input, session.spent().output) == (20, 10)


def test_what_failed_tries_saved_is_counted_in_their_own_turn(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    nous.retrying(agent.spec, 1, "constant", 0)
    session = agent.new()
    session("drop")
    _dropping(claude, 2)
    with pytest.raises(Failed):
        session("drop silent")  # both tries save what they cost and say none of it

    assert (session.spent().input, session.spent().output) == (30, 15)
    session.budget = Budget(output=6, when="immediately", then="fail")
    session("drop")  # its own 5, and nothing of the turn before
    assert (session.spent().input, session.spent().output) == (40, 20)


@pytest.mark.parametrize("said", ["drop", "drop silent"])
def test_what_a_lost_try_saved_is_charged_at_the_model_that_spent_it(
    claude: Standins, said: str
) -> None:
    (claude.bin / "serves").write_text("claude-other")
    _dropping(claude, 1)
    session = ClaudeCodeAgent(CONFIG).new()
    charged = _billing(session)

    session(said)

    # Each try's message of 10 in and 5 out at the model that wrote it, none of it twice: the
    # lost try's as Claude wrote its totals down, whether it was heard as it landed or not.
    assert charged() == {"claude-other": Counter(input=20, output=10)}


def test_a_claude_turn_that_runs_the_run_over_its_allowance_stops_it(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    agent.allowance = Ledger(Allowance(tokens=3 / MILLION), [agent])
    agent.new()("drop")  # 5 output tokens
    assert agent.stopped


def test_an_opening_turn_cut_off_as_its_retry_comes_up_lands_in_its_conversation(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    nous.retrying(agent.spec, 1, "constant", 0)
    _dropping(claude, 1)
    (claude.bin / "slow").write_text("")
    session = agent.new()
    # The turn's first try must end, and the resume start, within it: the time that takes is a
    # loaded host's to decide, so it is far more than they need (a resume that takes its
    # time is held for 30 s, and the budget is what ends the wait for it).
    session.budget = Budget(seconds=10, when="immediately")

    session("drop")

    (opened, _), again = _tries(claude)
    assert again == (None, opened)
    assert session.id == opened


def test_a_fork_whose_opening_turn_failed_goes_on_in_the_fork(
    claude: Standins,
) -> None:
    parent = ClaudeCodeAgent(CONFIG).new()
    parent("one")
    child = parent.fork()
    _dropping(claude, 1)

    child("drop")

    *_, (_, forking), (_, again) = _tries(claude)
    assert forking == parent.id
    assert again == child.id == f"fork-of-{parent.id}"


def test_a_fork_the_model_never_answered_is_forked_again(claude: Standins) -> None:
    parent = ClaudeCodeAgent(CONFIG).new()
    parent("drop")  # an answer of the model's, which the fork starts with a copy of
    child = parent.fork()
    _dropping(claude, 1)

    child("drop early")

    forked = [one for one in claude.calls("claude") if one.flag("--resume") is not None]
    assert {one.flag("--resume") for one in forked} == {parent.id}
    assert len({one.pid for one in forked}) == 2


def test_a_fork_claude_answered_under_its_parent_is_never_gone_on_with_there(
    claude: Standins,
) -> None:
    parent = ClaudeCodeAgent(CONFIG).new()
    parent("one")
    child = parent.fork()
    _dropping(claude, 1)
    (claude.bin / "forks back").write_text("")

    with pytest.raises(RuntimeError, match="landed back"):
        child("drop")

    forked = [
        one for one in claude.calls("claude") if one.flag("--fork-session") is not None
    ]
    assert len({one.pid for one in forked}) == 2


def test_a_turn_after_an_opening_turn_that_failed_starts_a_conversation_of_its_own(
    claude: Standins,
) -> None:
    _dropping(claude, 2)
    session = ClaudeCodeAgent(CONFIG).new()
    with pytest.raises(Failed):
        session("drop")

    session("drop")

    (opened, _), again, fresh = _tries(claude)
    assert again == (None, opened)
    assert fresh == (session.id, None)
    assert session.id != opened


def test_a_turn_over_its_time_budget_fails_when_told_to(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    session.budget = Budget(seconds=1, when="immediately", then="fail")

    with pytest.raises(Unrecoverable):
        session("hang")


def test_a_turn_over_its_time_budget_ends_with_what_it_said(claude: Standins) -> None:
    agent = ClaudeCodeAgent(
        ClaudeCodeAgentConfig(
            model="claude-stand-in",
            effort="high",
            budget=Budget(seconds=1, when="immediately"),
        )
    )

    said = list(agent.new().stream("hang"))

    assert said[-1].kind == "result"


@pytest.mark.timeout(60)
def test_a_turn_over_its_output_budget_is_cut_off_at_the_next_response(
    claude: Standins,
) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    session.budget = Budget(output=500)

    said = list(session.stream("spend"))

    assert said[-1].kind == "result"
    assert [event.text for event in said if event.kind == "text"][:2] == [
        "part 0",
        "part 1",
    ]


def test_hooks_watch_the_prompt_and_a_refused_stop_sends_the_agent_on(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    prompts: list[str] = []
    agent.hooks.on(
        Moment.USER_PROMPT_SUBMIT, lambda occasion: prompts.append(occasion.prompt)
    )

    def again(occasion: Occasion) -> Verdict | None:
        if occasion.again == 0:
            return Verdict(refused=True, because="once more")
        return None

    agent.hooks.on(Moment.STOP, again)

    assert agent.new()("first") == "once more"
    assert prompts == ["first"]
    assert claude.said() == ["first", "once more"]


@pytest.fixture
def fenced(monkeypatch: pytest.MonkeyPatch) -> ClaudeCodeAgentConfig:
    """The stand-in's config with a fence that writes somewhere, the wall itself not put up.

    A fence is what makes the driver route requests over the stream at all, and what is
    checked here is how they are answered, not what the wall refuses -- which would also keep
    the stand-in from writing down its calls.
    """

    def enforceable(*, net: bool) -> bool:
        del net
        return True

    def inside(argv: list[str], fence: Fence, *, sandbox: str = "") -> list[str]:
        del fence, sandbox
        return argv

    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    return dataclasses.replace(CONFIG, fence=Fence(write=("/w",), online=True))


def test_a_permission_request_is_put_to_the_hook_and_refused(
    claude: Standins, fenced: ClaudeCodeAgentConfig
) -> None:
    agent = ClaudeCodeAgent(fenced)
    seen: list[Occasion] = []

    def gate(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="not that file")

    agent.hooks.on(Moment.PERMISSION_REQUEST, gate)

    assert agent.new()("ask") == "deny:not that file"
    assert [(one.tool, one.input) for one in seen] == [
        ("Write", {"file_path": "notes.txt"})
    ]
    assert claude.calls()[0].flag("--permission-prompt-tool") == "stdio"


def test_a_permission_nobody_refused_is_allowed(
    claude: Standins, fenced: ClaudeCodeAgentConfig
) -> None:
    agent = ClaudeCodeAgent(fenced)

    assert agent.new()("ask") == "allow:"


def test_a_pre_tool_use_hook_is_served_to_claude_s_own_hook_table(
    claude: Standins,
) -> None:
    agent = ClaudeCodeAgent(CONFIG)
    seen: list[str] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion.about)
        return Verdict(refused=True, because="never that")

    agent.hooks.on(Moment.PRE_TOOL_USE, refuse, tool="Bash")

    answered = json.loads(agent.new()("gate"))

    decided = answered["hookSpecificOutput"]
    assert decided["permissionDecision"] == "deny"
    assert decided["permissionDecisionReason"] == "never that"
    assert seen == ["rm -rf /"]
    settings = json.loads(claude.calls()[0].flag("--settings") or "{}")
    assert shlex.split(settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]) == [
        "coganchor",
        "internal",
        "hook",
    ]


@pytest.fixture
def managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This machine's `managed-settings.json`, in a folder of the test's."""
    folder = tmp_path / "managed"
    folder.mkdir()
    monkeypatch.setattr(
        "hmz.harnessdrivers.builtin.claude.claude_settings.MANAGED", (folder,)
    )
    return folder / "managed-settings.json"


def test_bypass_the_managed_settings_forbid_is_never_launched(
    claude: Standins, fenced: ClaudeCodeAgentConfig, managed: Path
) -> None:
    managed.write_text(
        json.dumps({"permissions": {"disableBypassPermissionsMode": "disable"}})
    )
    agent = ClaudeCodeAgent(fenced)

    events = list(agent.new().stream("first"))
    agent.new()("second")

    notices = [one.text for one in events if one.kind == "notice"]
    assert len(notices) == 1
    assert str(managed) in notices[0]
    launched = claude.calls("claude")
    assert {one.flag("--permission-mode") for one in launched} == {"acceptEdits"}
    assert not any("set_permission_mode" in one for one in claude.said("claude"))


def test_a_pre_tool_use_hook_the_managed_settings_keep_off_a_table_still_refuses(
    claude: Standins, managed: Path
) -> None:
    managed.write_text(json.dumps({"allowManagedHooksOnly": True}))
    agent = ClaudeCodeAgent(CONFIG)
    seen: list[str] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion.about)
        return Verdict(refused=True, because="never that")

    agent.hooks.on(Moment.PRE_TOOL_USE, refuse, tool="Bash")

    answered = json.loads(agent.new()("gate"))

    assert answered["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert seen == ["rm -rf /"]
    settings = json.loads(claude.calls()[0].flag("--settings") or "{}")
    assert "hooks" not in settings


def test_allow_rules_the_managed_settings_drop_are_refused_before_claude_starts(
    claude: Standins, managed: Path
) -> None:
    managed.write_text(json.dumps({"allowManagedPermissionRulesOnly": True}))
    agent = ClaudeCodeAgent(dataclasses.replace(CONFIG, allowed_tools=("Read",)))

    with pytest.raises(Unserved, match="allowManagedPermissionRulesOnly"):
        agent.new()("hello")

    assert claude.calls("claude") == []


def test_a_word_put_in_mid_turn_reaches_the_running_turn(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    said: list[Event] = []

    for event in session.stream("long"):
        if event.kind == "text":
            session.interject("also this")
        said.append(event)

    assert kinds(said) == ["text", "took", "result"]
    assert said[-1].text == "heard also this"
    assert claude.said() == ["long", "also this"]


def test_a_session_closed_mid_turn_cuts_the_turn_off(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    said: list[Event] = []
    ended: list[BaseException] = []
    spoke = threading.Event()

    def runs() -> None:
        try:
            for event in session.stream("hang"):
                said.append(event)
                if event.kind == "text":
                    spoke.set()
        except BaseException as failed:  # noqa: BLE001 -- whatever ended it is the answer
            ended.append(failed)

    turn = threading.Thread(target=runs, daemon=True)
    turn.start()
    assert spoke.wait(30)
    session.close()
    turn.join(30)

    assert not turn.is_alive()
    assert ended == []
    assert said[-1].kind == "result"
    assert said[-1].text == "a"
    # Ended where it was, and not taken again in a process of its own.
    assert len({one.pid for one in claude.calls("claude")}) == 1


def test_a_turn_cut_off_from_another_thread_ends(claude: Standins) -> None:
    session = ClaudeCodeAgent(CONFIG).new()
    ended: list[BaseException | None] = []

    def runs() -> None:
        try:
            session("hang")
        except BaseException as failed:  # noqa: BLE001 -- whatever ended it is the answer
            ended.append(failed)
        else:
            ended.append(None)

    turn = threading.Thread(target=runs)
    turn.start()
    while not claude.said():
        turn.join(0.05)
    session.cut(why="the flow moved on")
    turn.join(30)

    assert not turn.is_alive()
    assert ended
