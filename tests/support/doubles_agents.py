"""Stand-in coding agent CLIs for the `agents` integration tests.

A stand-in is a small Python script written into a test's own `bin/` and put first on PATH
under the name the driver calls, so a driver is run for real -- its command line built, its
process spawned, its output parsed -- against a CLI this repo wrote. Each stand-in prints the
wire format its real CLI prints and records, one JSON line per call, the argv it was started
with, what it was fed and the environment variables a test asks about.

Every stand-in body is run after a shared prelude that gives it:

- `argv`, the arguments it was started with, and `flags`, each `--flag` mapped to the word after.
- `note(said)`, which records one call: the argv, `said`, the pid and the watched variables.
- `out(obj)`, which writes `obj` as one JSON line on stdout, flushed.

The drivers that call a model from an SDK rather than a CLI are driven against `Endpoint`
instead: a model endpoint on the loopback, in the test's own process, answering OpenAI's
chat completions and, on a path that ends `/messages`, Anthropic's Messages API.
"""

from __future__ import annotations

import json
import os
import socketserver
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, ClassVar, cast

import psutil

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import pytest

    from hmz.runtime.chatting import Role


#: Environment variables every call records, beside whatever a test adds.
WATCHED = ("HMZ_TEST_INHERITED",)

_PRELUDE = """
import json, os, pathlib, sys

LOG = pathlib.Path({log!r})
WATCHED = {watched!r}
argv = sys.argv[1:]
flags = dict(zip(argv, argv[1:]))
if {name!r} == "opencode" and argv == ["--version"]:
    version = pathlib.Path(sys.argv[0]).with_name("opencode.version")
    print(version.read_text() if version.exists() else "1.19.6")
    sys.exit(0)
if {name!r} in ("opencode", "mimo") and argv[:1] == ["export"]:
    assert not sys.stdin.read()
    if pathlib.Path(sys.argv[0]).with_name("missing").exists():
        sys.exit("Session not found")
    print(json.dumps({{"info": {{"id": argv[1]}}}}))
    sys.exit(0)
if argv[-3:] == ["auth", "status", "--json"]:
    # What Claude Code's `auth status` says: a sign-in to a plan that includes its use, unless
    # an `auth.json` beside the stand-in says otherwise. Not a call a test counts.
    answer = pathlib.Path(sys.argv[0]).parent / "auth.json"
    print(answer.read_text() if answer.exists() else json.dumps(
        {{"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
          "subscriptionType": "max"}}), flush=True)
    sys.exit(0)


def note(said=""):
    with LOG.open("a") as stream:
        json.dump({{"name": {name!r}, "argv": argv, "stdin": said, "pid": os.getpid(),
                   "cwd": os.getcwd(),
                   "env": {{key: os.environ.get(key) for key in WATCHED}}}}, stream)
        stream.write("\\n")


def out(obj):
    print(json.dumps(obj), flush=True)

"""


#: What a stand-in that was handed MCP servers does with one, put before its body: starts the
#: server's stdio command as a real CLI would, says `initialize`, lists its tools and calls one,
#: answering with what the list named and what the call came back with.
MCP = r"""
def mcp(server, name, arguments):
    import subprocess

    held = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)

    def rpc(at, method, params):
        held.stdin.write(json.dumps({"jsonrpc": "2.0", "id": at, "method": method,
                                     "params": params}) + "\n")
        held.stdin.flush()
        return json.loads(held.stdout.readline())["result"]

    rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                          "clientInfo": {"name": "stand-in", "version": "1"}})
    held.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    listed = [one["name"] for one in rpc(2, "tools/list", {})["tools"]]
    called = rpc(3, "tools/call", {"name": name, "arguments": arguments})
    held.stdin.close()
    held.wait()
    return listed, called["content"][0]["text"]

"""


@dataclass(frozen=True)
class Call:
    """One thing a stand-in was asked: by which name, with what, and in what environment."""

    name: str
    argv: list[str]
    stdin: str
    pid: int
    cwd: str
    env: dict[str, str | None]

    def flag(self, name: str) -> str | None:
        """The word after `name` on the command line, or None where it is not there."""
        if name not in self.argv:
            return None
        at = self.argv.index(name)
        return self.argv[at + 1] if at + 1 < len(self.argv) else ""


@dataclass
class Standins:
    """A test's own `bin/` on PATH, and what the stand-ins installed there were asked."""

    bin: Path
    log: Path
    watched: tuple[str, ...] = WATCHED

    def install(self, name: str, body: str) -> Path:
        """Writes one stand-in CLI called `name`, running `body` after the shared prelude."""
        at = self.bin / name
        prelude = _PRELUDE.format(log=str(self.log), watched=self.watched, name=name)
        at.write_text(f"#!{sys.executable}\n{prelude}\n{body}\n", encoding="utf-8")
        at.chmod(0o755)
        return at

    def calls(self, name: str | None = None) -> list[Call]:
        """Every call recorded so far, in order, or only those of the stand-in `name`."""
        if not self.log.exists():
            return []
        held = [
            Call(**json.loads(line))
            for line in self.log.read_text(encoding="utf-8").splitlines()
        ]
        return [one for one in held if name is None or one.name == name]

    def said(self, name: str | None = None) -> list[str]:
        """What each recorded call was fed, leaving out the launches that were fed nothing."""
        return [one.stdin for one in self.calls(name) if one.stdin]


def ai_chan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Role:
    """Ai-chan's role for one conversation of hers, as her chat is given it on Linux.

    Her link is named and never reached: offering her tools calls none of them. Skips the test
    elsewhere, where she is refused.
    """
    import pytest

    from hmz.runtime.doing import aichan

    if not sys.platform.startswith("linux"):
        pytest.skip("Ai-chan runs on Linux alone")
    monkeypatch.setenv(aichan.LINK, str(tmp_path / "ai.sock"))
    scratch = tmp_path / "ai-chan"
    scratch.mkdir(exist_ok=True)
    return aichan.role(aichan.Reach(), scratch)


def standins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *watched: str
) -> Standins:
    """A `bin/` of the test's own, first on PATH, and a HOME of its own beside it.

    The HOME is so that a driver reading a CLI's own config or log reads the test's, never the
    one of whoever runs the suite.
    """
    binaries = tmp_path / "bin"
    binaries.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    # Only the system's own directories after it, so a real agent CLI installed on the machine
    # running the suite is never the one found.
    monkeypatch.setenv("PATH", os.pathsep.join((str(binaries), "/usr/bin", "/bin")))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HMZ_TEST_INHERITED", "from-the-flow")
    unbilled(monkeypatch)
    return Standins(binaries, tmp_path / "calls.jsonl", (*WATCHED, *watched))


def unbilled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unsets every variable that decides how a Claude Code process is billed.

    Whoever runs the suite may have a key, a gateway or a geography of their own set; a
    stand-in Claude is billed by what its test says, never by that.
    """
    from hmz.harnessdrivers.builtin.claude.claude_billing import NAMES

    for name in NAMES:
        monkeypatch.delenv(name, raising=False)


def kinds(events: list[Any]) -> list[str]:
    """The kind of each event, in order."""
    return [event.kind for event in events]


def children() -> Iterator[tuple[psutil.Process, str]]:
    """Each process under this one, with its command line.

    One that ends between being listed and being read -- a zombie, or one already reaped -- is
    left out: it runs nothing a test could be looking for.
    """
    for one in psutil.Process().children(recursive=True):
        try:
            argv = one.cmdline()
        except psutil.NoSuchProcess:  # a ZombieProcess, too
            continue
        yield one, " ".join(argv)


#: What a stand-in asks an OpenAI-compatible endpoint with, put beside its body: `chatted`
#: streams one Chat Completions turn from wherever it is pointed and says what came back.
CHATTING = r"""
import urllib.request


def chatted(base, key, model, said):
    asked = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps({"model": model, "stream": True,
                         "messages": [{"role": "user", "content": said}]}).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(asked, timeout=60) as answer:
            lines = answer.read().decode().splitlines()
    except Exception as why:
        return repr(why)
    events = [json.loads(one[5:]) for one in lines
              if one.startswith("data:") and one[5:].strip() != "[DONE]"]
    return "".join((choice.get("delta") or {}).get("content") or ""
                   for one in events for choice in one.get("choices") or [])
"""


#: How DeepSeek Harness opens the snapshot of its own runtime it puts after a user's prompt.
RUNTIME_CONTEXT = "Current runtime context."


#: How Claude Code opens what it says of its own environment, as a user message after the
#: prompt, once a gateway has turned its system reminders into messages.
OPERATOR_NOTE = "Operator note"

#: And how it opens the reminders it puts in front of a prompt, in the prompt's own message.
REMINDER = "<system-reminder>"


def harnessed(message: dict[str, Any]) -> bool:
    """Whether a user message is one a harness wrote itself, not one it was prompted with.

    Which is also one that is reminders and nothing else: DeepSeek Harness puts its catalog
    of skills after the prompt as a message of its own, and again when that catalog changes.
    """
    parts = _parts(message.get("content"))
    return any(one.startswith((RUNTIME_CONTEXT, OPERATOR_NOTE)) for one in parts) or (
        bool(parts) and all(one.startswith(REMINDER) for one in parts)
    )


@dataclass
class Endpoint:
    """A model endpoint on the loopback, and what it was asked.

    OpenAI's `/v1/chat/completions`, and Anthropic's `/v1/messages` on a path that ends
    `/messages`, answering the same turns in each one's own shapes.

    What it answers is chosen by the last user message a harness did not write itself, so a
    test says the turn it wants by what it asks: `unfinished` is refused with a 400, `hang`
    sends one piece and then nothing until the endpoint is shut, `use <tool> [<json>]` calls the
    offered tool of that name (or of a name ending `__<tool>`) with that JSON, the tool's
    result is answered `the tool said <result>`, and anything else streams back some thinking
    and the prompt itself -- or `{"value": <prompt>}` where a shape was asked for -- with usage.
    """

    url: str
    asked: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    #: The `x-api-key` of each request, or "" of one without.
    keys: list[str] = field(default_factory=list[str])
    shut: threading.Event = field(default_factory=threading.Event)


def _text(content: object) -> str:
    """What a message says: its content, or the last text part of content sent as parts.

    A CLI speaking through a gateway sends its prompt as parts, with the reminders the CLI
    itself adds to the turn in front of it, so the prompt is the last part that is not one.
    """
    parts = _parts(content)
    said = [one for one in parts if not one.startswith(REMINDER)] or parts
    return said[-1] if said else ""


def _parts(content: object) -> list[str]:
    """A message's content as the texts it is made of: one, or a part apiece."""
    if not isinstance(content, list):
        return [str(content or "")]
    parts = [
        cast("dict[str, Any]", one)
        for one in cast("list[Any]", content)
        if isinstance(one, dict)
    ]
    return [str(one.get("text") or "") for one in parts if one.get("type") == "text"]


def _results(content: object) -> list[str]:
    """What the tool results a Messages API message carries say, as text, in order."""
    if not isinstance(content, list):
        return []
    said: list[str] = []
    for one in cast("list[Any]", content):
        if not isinstance(one, dict):
            continue
        block = cast("dict[str, Any]", one)
        if block.get("type") != "tool_result":
            continue
        result: object = block.get("content")
        said.append(
            "".join(_parts(cast("list[Any]", result)))
            if isinstance(result, list)
            else str(result or "")
        )
    return said


def spoken(message: dict[str, Any]) -> str:
    """What a message says in words, whichever API's shape it is in, its reminders left out."""
    content: object = message.get("content")
    if not isinstance(content, list):
        return str(content or "")
    return "".join(
        one
        for one in _parts(cast("list[Any]", content))
        if not one.startswith(REMINDER)
    )


class _Answers(BaseHTTPRequestHandler):
    endpoint: ClassVar[Endpoint]
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        del format, args

    def _send(self, status: int, body: dict[str, Any]) -> None:
        said = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def _chunk(
        self,
        delta: dict[str, Any],
        usage: dict[str, int] | None = None,
        finish: str | None = None,
    ) -> None:
        said: dict[str, Any] = {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "stand-in",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]
            if delta
            else [],
        }
        if usage is not None:
            said["usage"] = usage
        self.wfile.write(f"data: {json.dumps(said)}\n\n".encode())
        self.wfile.flush()

    @staticmethod
    def _reaching(asked: dict[str, Any], said: str) -> str:
        """The offered tool a prompt of `use <name> <json>` asks for, by its full name."""
        verb, _, rest = said.partition(" ")
        wanted = rest.partition(" ")[0]
        if verb != "use" or not wanted:
            return ""
        tools: list[dict[str, Any]] = asked.get("tools") or []
        offered = [str(one["function"]["name"]) for one in tools]
        return next(
            (one for one in offered if one == wanted or one.endswith(f"__{wanted}")), ""
        )

    def _reach(self, name: str, said: str) -> None:
        """Streams one call of the tool `name`, with what `said` put after its name."""
        arguments = said.split(" ", 2)[2] if said.count(" ") >= 2 else "{}"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        call = {
            "index": 0,
            "id": "call-1",
            "type": "function",
            "function": {"name": name, "arguments": arguments},
        }
        self._chunk({"role": "assistant", "tool_calls": [call]})
        self._chunk({"content": ""}, finish="tool_calls")
        self._chunk(
            {}, {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True

    def _event(self, said: dict[str, Any]) -> None:
        """Writes one server-sent event of the Messages API, named by its own `type`."""
        self.wfile.write(
            f"event: {said['type']}\ndata: {json.dumps(said)}\n\n".encode()
        )
        self.wfile.flush()

    def _blocks(self, *blocks: tuple[dict[str, Any], dict[str, Any] | None]) -> None:
        """Streams content blocks, each opened as said and given its one delta, if any."""
        for index, (opened, delta) in enumerate(blocks):
            self._event(
                {"type": "content_block_start", "index": index, "content_block": opened}
            )
            if delta is not None:
                self._event(
                    {"type": "content_block_delta", "index": index, "delta": delta}
                )
            self._event({"type": "content_block_stop", "index": index})

    def _answering(self, asked: dict[str, Any]) -> None:
        """Answers a Messages API request: the turns chat completions answer, in its shapes."""
        messages: list[dict[str, Any]] = asked.get("messages") or []
        said = next(
            (
                _text(one.get("content")).partition("\n")[0]
                for one in reversed(messages)
                if one.get("role") == "user"
                and not harnessed(one)
                and not _results(one.get("content"))
            ),
            "",
        )
        if said == "unfinished":
            self._send(
                400,
                {
                    "type": "error",
                    "error": {
                        "type": "invalid_request_error",
                        "message": "it could not finish",
                    },
                },
            )
            return
        nothing: dict[str, Any] = {}
        last = next((one for one in reversed(messages) if not harnessed(one)), nothing)
        answered = _results(last.get("content")) if last.get("role") == "user" else []
        tools: list[dict[str, Any]] = asked.get("tools") or []
        offered = [str(one.get("name")) for one in tools]
        verb, _, rest = said.partition(" ")
        wanted = rest.partition(" ")[0]
        reach = next(
            (one for one in offered if one == wanted or one.endswith(f"__{wanted}")),
            "",
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self._event(
            {
                "type": "message_start",
                "message": {
                    "id": "msg-1",
                    "type": "message",
                    "role": "assistant",
                    "model": "stand-in",
                    "content": [],
                    "stop_reason": None,
                    "usage": {"input_tokens": 11, "output_tokens": 0},
                },
            }
        )
        stop = "end_turn"
        if not answered and verb == "use" and reach:
            arguments = said.split(" ", 2)[2] if said.count(" ") >= 2 else "{}"
            self._blocks(
                (
                    {"type": "tool_use", "id": "call-1", "name": reach, "input": {}},
                    {"type": "input_json_delta", "partial_json": arguments},
                )
            )
            stop = "tool_use"
        else:
            configured: dict[str, Any] = asked.get("output_config") or {}
            shaped = bool(configured.get("format")) or "schema" in json.dumps(messages)
            answer = json.dumps({"value": said}) if shaped else said
            if answered:
                answer = "the tool said " + answered[-1]
            self._blocks(
                (
                    {"type": "thinking", "thinking": "", "signature": ""},
                    {"type": "thinking_delta", "thinking": "thinking about " + said},
                )
            )
            if said == "hang":
                self.endpoint.shut.wait(600)
                return
            half = len(answer) // 2
            self._event(
                {
                    "type": "content_block_start",
                    "index": 1,
                    "content_block": {"type": "text", "text": ""},
                }
            )
            for piece in (answer[:half], answer[half:]):
                self._event(
                    {
                        "type": "content_block_delta",
                        "index": 1,
                        "delta": {"type": "text_delta", "text": piece},
                    }
                )
            self._event({"type": "content_block_stop", "index": 1})
        self._event(
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": {"output_tokens": 7},
            }
        )
        self._event({"type": "message_stop"})
        self.close_connection = True

    def do_GET(self) -> None:
        self._send(200, {"object": "list", "data": [{"id": "stand-in"}]})

    def do_POST(self) -> None:
        asked: dict[str, Any] = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"
        )
        self.endpoint.keys.append(self.headers.get("x-api-key") or "")
        self.endpoint.asked.append(asked)
        if self.path.rstrip("/").endswith("/messages"):
            self._answering(asked)
            return
        # The first line only: a prompt asked for a shape in words carries the schema below.
        said = next(
            (
                _text(one.get("content")).partition("\n")[0]
                for one in reversed(asked.get("messages") or [])
                if one.get("role") == "user" and not harnessed(one)
            ),
            "",
        )
        if said == "unfinished":
            self._send(400, {"error": {"message": "it could not finish"}})
            return
        messages: list[dict[str, Any]] = asked["messages"]
        nothing: dict[str, Any] = {}
        last = next((one for one in reversed(messages) if not harnessed(one)), nothing)
        if last.get("role") != "tool" and (reach := self._reaching(asked, said)):
            self._reach(reach, said)
            return
        shaped = asked.get("response_format") or "schema" in json.dumps(
            asked["messages"]
        )
        answer = json.dumps({"value": said}) if shaped else said
        if last.get("role") == "tool":
            answer = "the tool said " + str(last.get("content"))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self._chunk(
            {"role": "assistant", "reasoning_content": "thinking about " + said}
        )
        if said == "hang":
            self.endpoint.shut.wait(600)
            return
        for piece in (answer[: len(answer) // 2], answer[len(answer) // 2 :]):
            self._chunk({"content": piece})
        self._chunk(
            {}, {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True


class _Loopback(ThreadingHTTPServer):
    """A server that does not ask DNS what the loopback is called.

    `HTTPServer.server_bind` looks its own address up with `getfqdn`, which on a CI runner
    can be a reverse lookup that takes seconds -- a test's whole time budget, gone before it
    has asked anything.
    """

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, self.server_port = self.server_address[:2]
        self.server_name = str(host)


def serving() -> Iterator[Endpoint]:
    """Serves an `Endpoint` on a port of its own until the generator is closed."""
    server = _Loopback(("127.0.0.1", 0), _Answers)
    server.daemon_threads = True
    endpoint = Endpoint(f"http://127.0.0.1:{server.server_address[1]}/v1")
    server.RequestHandlerClass = type("_Serving", (_Answers,), {"endpoint": endpoint})
    held = threading.Thread(target=server.serve_forever, daemon=True)
    held.start()
    try:
        yield endpoint
    finally:
        endpoint.shut.set()
        server.shutdown()
        server.server_close()


#: A `codex app-server` speaking JSON-RPC over stdio, as `CodexAgent` drives it.
CODEX = r"""
import itertools, threading, time

note()
busy = pathlib.Path(sys.argv[0]).with_name("busy")
if busy.exists() and int(busy.read_text()):
    # A server that lost the race to create the run's state database, as codex-cli 0.166
    # says it and exits, before it has answered anything.
    busy.write_text(str(int(busy.read_text()) - 1))
    print("Error: failed to initialize sqlite state runtime under /run/codex: failed to"
          " initialize state runtime at /run/codex", file=sys.stderr, flush=True)
    sys.exit(1)
threads = itertools.count(1)
total = [0]
writing = threading.Lock()


def send(message):
    with writing:
        out(message)


def notify(method, **params):
    send({"method": method, "params": params})


def item(state, thread, **said):
    notify("item/" + state, threadId=thread, turnId="turn-1", item=said)


def spend(thread, output):
    total[0] += 10 + output
    notify("thread/tokenUsage/updated", threadId=thread, turnId="turn-1", tokenUsage={
        "last": {"inputTokens": 10, "outputTokens": output, "totalTokens": 10 + output},
        "total": {"inputTokens": total[0] - output, "cachedInputTokens": 0,
                  "outputTokens": output, "reasoningOutputTokens": 0,
                  "totalTokens": total[0]}})


def done(thread, status="completed", error=None):
    turn = {"id": "turn-1", "status": status}
    if error:
        turn["error"] = error
    notify("turn/completed", threadId=thread, turn=turn)
    notify("thread/status/changed", threadId=thread, status={"type": "idle"})


def turn(thread, said, asked):
    notify("turn/started", threadId=thread, turnId="turn-1")
    if said == "hang":
        time.sleep(600)
    if said == "crash":
        print("codex: something broke", file=sys.stderr, flush=True)
        os._exit(3)
    if said == "unfinished":
        done(thread, status="failed", error={"message": "it could not finish"})
        return
    drops = pathlib.Path(sys.argv[0]).with_name("drops")
    if said == "drop" and drops.exists() and int(drops.read_text()):
        # The response stream broken as codex reports it: retrying by itself, then giving up.
        drops.write_text(str(int(drops.read_text()) - 1))
        lost = {"responseStreamDisconnected": {"httpStatusCode": None}}
        notify("error", threadId=thread, turnId="turn-1", willRetry=True,
               error={"message": "Reconnecting... 5/5", "codexErrorInfo": lost})
        done(thread, status="failed", error={
            "message": "stream disconnected before completion: error decoding response body",
            "codexErrorInfo": lost})
        return
    if said == "rules":
        ruled = pathlib.Path(os.environ["CODEX_HOME"], "rules", "hmz.rules")
        item("completed", thread, id="m-0", type="agentMessage",
             text=json.dumps({"policy": asked.get("sandboxPolicy"),
                              "rules": ruled.read_text() if ruled.exists() else None,
                              "theirs": sorted(one.name for one in ruled.parent.iterdir())}))
        done(thread)
        return
    if said == "log":
        # Logged where the real one logs a thread: its rollout, under its home's `sessions`.
        rollout = pathlib.Path(os.environ["CODEX_HOME"], "sessions", "rollout-" + thread + ".jsonl")
        rollout.write_text(json.dumps({"thread": thread}) + "\n")
    if said == "approve":
        send({"id": "ok-1", "method": "item/commandExecution/requestApproval",
              "params": {"itemId": "i-0", "threadId": thread, "turnId": "turn-1",
                         "command": "rm -rf /"}})
        return
    if said == "ask":
        send({"id": "ask-1", "method": "item/tool/requestUserInput", "params": {
            "itemId": "i-0", "threadId": thread, "turnId": "turn-1",
            "questions": [{"id": "which", "header": "Way", "question": "Which way?",
                           "options": [{"label": "left"}, {"label": "right"}]}]}})
        return
    if said == "long":
        item("completed", thread, id="m-0", type="agentMessage", text="busy")
        return
    item("started", thread, id="c-1", type="commandExecution", status="inProgress",
         command="echo " + said)
    item("completed", thread, id="c-1", type="commandExecution", status="completed",
         command="echo " + said, exitCode=0)
    item("completed", thread, id="r-1", type="reasoning", summary=[],
         content=["thinking about " + said])
    spend(thread, 7)
    answer = json.dumps({"value": said}) if asked.get("outputSchema") else said
    item("completed", thread, id="m-1", type="agentMessage", text=answer)
    done(thread)
    if said == "then-exit":
        os._exit(0)


for line in sys.stdin:
    call = json.loads(line)
    method = call.get("method")
    if method is None:
        # An answer to something this server asked: the turn it held goes on with it.
        note("answered " + json.dumps(call.get("result")))
        item("completed", "t-1", id="m-2", type="agentMessage",
             text=json.dumps(call.get("result")))
        done("t-1")
        continue
    params = call.get("params") or {}
    if method == "turn/start":
        said = next(one["text"] for one in params["input"] if one["type"] == "text")
        note(said)
        if len(params["input"]) > 1:
            # A chat's native line, sent with the skills and files it names beside it.
            note("input " + json.dumps(params["input"], sort_keys=True))
        vanishes = pathlib.Path(sys.argv[0]).with_name("vanishes")
        if vanishes.exists() and int(vanishes.read_text()):
            # Gone before it answered: whether it kept the turn, nobody can say.
            vanishes.write_text(str(int(vanishes.read_text()) - 1))
            os._exit(1)
    elif method in ("thread/start", "thread/resume", "thread/fork", "turn/steer",
                    "skills/list", "thread/shellCommand", "thread/compact/start",
                    "review/start", "thread/name/set"):
        note(method + " " + json.dumps(params, sort_keys=True))
    if "id" not in call:
        continue
    # Requirements an administrator set, as `configRequirements/read` answers them; a call
    # naming what they forbid is refused in codex-cli 0.163.0's words, and never run.
    required = pathlib.Path(sys.argv[0]).with_name("requirements")
    required = json.loads(required.read_text()) if required.exists() else None
    refused = next((
        "invalid value for `%s`: `%s` is not in the allowed set %s (set by %s)"
        % (name, params[key], required[allowed], "/etc/codex/requirements.toml")
        for key, name, allowed in (("approvalPolicy", "approval_policy",
                                    "allowedApprovalPolicies"),
                                   ("sandbox", "sandbox_mode", "allowedSandboxModes"))
        if required and key in params and allowed in required
        and params[key] not in required[allowed]), None)
    if refused:
        note("refused " + method)
        send({"jsonrpc": "2.0", "id": call["id"],
              "error": {"code": -32600, "message": refused}})
        continue
    result = {}
    if method == "config/read":
        result = {"config": {
            "features": {"memories": False, "memory_tool": False, "multi_agent_v2": False,
                         "async_compaction": False, "async_compaction_root_only": False},
            "memories": {"generate_memories": False},
            "agents": {"enabled": False},
        }}
    if method == "configRequirements/read":
        result = {"requirements": required}
    if method in ("thread/start", "thread/fork"):
        result = {"thread": {"id": "t-%d" % next(threads)}}
    elif method == "thread/resume":
        result = {"thread": {"id": params["threadId"]}}
    elif method in ("turn/start", "review/start"):
        result = {"turn": {"id": "turn-1"}}
    elif method == "skills/list":
        result = {"data": [{"cwd": params["cwds"][0], "errors": [], "skills": [
            {"name": "tidy", "path": "/skills/tidy/SKILL.md", "description": "tidies up",
             "enabled": True, "scope": "user"}]}]}
    send({"jsonrpc": "2.0", "id": call["id"], "result": result})
    if method in ("thread/start", "thread/fork"):
        notify("thread/status/changed", threadId=result["thread"]["id"],
               status={"type": "idle"})
    if method == "turn/start":
        threading.Thread(target=turn, args=(params["threadId"], said, params),
                         daemon=True).start()
    if method in ("thread/shellCommand", "thread/compact/start"):
        # Answered with nothing, then done as a turn of the server's own, as codex-cli
        # 0.163.0 runs both: the command printing what it was asked, or the compaction.
        notify("turn/started", threadId=params["threadId"], turn={"id": "turn-1"})
        if method == "thread/shellCommand":
            item("completed", params["threadId"], id="sh-1", type="commandExecution",
                 source="userShell", command=params["command"], exitCode=0,
                 aggregatedOutput="ran " + params["command"] + "\n")
        else:
            item("completed", params["threadId"], id="cc-1", type="contextCompaction")
        done(params["threadId"])
    if method == "review/start":
        item("completed", params["threadId"], id="rv-1", type="enteredReviewMode",
             review="current changes")
        item("completed", params["threadId"], id="m-1", type="agentMessage",
             text="reviewed " + json.dumps(params["target"], sort_keys=True))
        done(params["threadId"])
    if method == "turn/steer":
        item("completed", params["threadId"], id="m-3", type="agentMessage",
             text="heard " + params["input"][0]["text"])
        done(params["threadId"])
"""
