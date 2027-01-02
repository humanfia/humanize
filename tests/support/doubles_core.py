"""What the core integration tests share: a stand-in `claude` on PATH, and a project to run in.

The stand-in speaks what `claude --print --input-format stream-json` speaks -- one process
held open per session, a JSON line per thing said each way -- and keeps each conversation
where the real one does, under `$CLAUDE_CONFIG_DIR/projects/`, so that Humanize drives it as
it drives the real CLI. It answers a prompt as a model would be asked to:

- `fail: <words>` fails the turn saying the words;
- `/goal <words>` answers `goal met: <words>`;
- `silent` answers nothing;
- `looks` lists and reads everything below its working directory by itself, as a CLI's own file
  tools do, and answers it as JSON;
- a prompt beginning `cached: ` is answered as any other, but read 3 tokens from a cache as
  well, which it reports beside the rest;
- `tool: <name> <json>` starts the MCP server its `--mcp-config` names, lists its tools and
  calls `<name>` with the JSON, answering `tools: <names>; said: <what the tool said>`;
- `run: <json>` runs each argv of the JSON list from its own shell's PATH, answering a JSON list
  of `[status, stdout, stderr]`, one per argv -- asked bare, or as a side question's
  `<user_question>`;
- a turn asked for a JSON schema answers `{"done": true, "notes": "reviewed"}`;
- asked what it runs, before any session, it runs `claude-haiku-4-5` and `claude-opus-4-1`,
  which it says it was in `models-asked` beside it, and only once `models-held` there is gone,
  or ends without a word of them where `models-refused` is there;
- a prompt that says `slowly` is answered after three seconds;
- every prompt and every answer is logged to its transcript as Claude Code logs them, with when;
- anything else is answered `did: <prompt>`, after writing the prompt into `landed.txt` in the
  directory it was started in -- the work, wherever the workspace is -- unless its `Write` tool
  was withheld, as a side conversation's is.

Every turn reports 10 input and 7 output tokens. Each start is written as one JSON line to
`standin.log` in its home -- the user's own, which `$CLAUDE_CONFIG_DIR` names a virtual copy
of (the turn option `--home` of `coganchor`) -- its argv, its working directory and the
session it opened -- and each prompt to `heard.log` beside it, since that is where the fence
Humanize runs a CLI in lets it write.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any

from hmz.sdk._internal.places import machine
from tests.support import daemons

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

#: The model every line here runs the stand-in as.
MODEL = "claude-haiku-4-5"

#: What every line here names an agent as, after its role.
AGENT = f"claude/{MODEL}"

#: The output tokens every turn of the stand-in reports.
TOKENS = 7

#: What `priced` lists the stand-in's model at, in US dollars per million tokens.
RATES = {"input": 1.0, "output": 2.0}

CLAUDE = r"""
import datetime, fcntl, json, os, pathlib, re, sys, time, uuid

argv = sys.argv[1:]
flags = {}
at = 0
while at < len(argv):
    word = argv[at]
    if word.startswith("--") and at + 1 < len(argv) and not argv[at + 1].startswith("--"):
        flags[word] = argv[at + 1]
        at += 2
    else:
        flags[word] = True
        at += 1
if argv[-3:] == ["auth", "status", "--json"]:
    print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty",
                      "subscriptionType": "max"}), flush=True)
    sys.exit(0)
if "--version" in flags:
    print("2.1.0 (Claude Code)")
    sys.exit(0)

home = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or pathlib.Path.home() / ".claude")
projects = home / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", os.getcwd())
projects.mkdir(parents=True, exist_ok=True)
model = flags.get("--model", "m")
schema = flags.get("--json-schema")


def out(said):
    print(json.dumps(said), flush=True)


if "--session-id" not in flags and "--resume" not in flags:
    # Asked what it runs, as Claude Code is: a control request answered before any session.
    for line in sys.stdin:
        said = json.loads(line)
        asking = said.get("type") == "control_request"
        if asking and said["request"].get("subtype") == "list_models":
            # Held back for as long as a test keeps `models-held` beside this, and refused
            # while it keeps `models-refused`.
            asked = pathlib.Path(sys.argv[0]).resolve().parent / "models-asked"
            asked.touch()
            while asked.with_name("models-held").exists():
                time.sleep(0.02)
            if asked.with_name("models-refused").exists():
                sys.exit("claude is not answering")
            out({"type": "control_response", "response": {
                "subtype": "success", "request_id": said["request_id"],
                "response": {"models": [
                    {"value": "haiku", "resolvedModel": "claude-haiku-4-5",
                     "supportedEffortLevels": ["low", "medium", "high"]},
                    {"value": "opus", "resolvedModel": "claude-opus-4-1",
                     "supportedEffortLevels": ["low", "medium", "high", "max"]},
                ]}}})
    sys.exit(0)

if "--resume" in flags:
    was = flags["--resume"]
    if not (projects / f"{was}.jsonl").exists():
        out({"type": "result", "subtype": "error_during_execution", "is_error": True,
             "result": f"No conversation found with session ID: {was}"})
        sys.exit(1)
    session = str(uuid.uuid4()) if flags.get("--fork-session") else was
    if session != was:
        (projects / f"{session}.jsonl").write_text((projects / f"{was}.jsonl").read_text())
else:
    session = flags["--session-id"]
transcript = projects / f"{session}.jsonl"
# In the user's own home rather than the virtual one it is started in, which goes with it:
# where Claude Code keeps its sign-in, by the variable that keeps it there.
kept = os.environ.get("CLAUDE_SECURESTORAGE_CONFIG_DIR")
own = home if kept is None else pathlib.Path(kept or pathlib.Path.home() / ".claude")
own.mkdir(parents=True, exist_ok=True)
with (own / "standin.log").open("a") as log:
    log.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "session": session}) + "\n")
spent = {"in": 0, "out": 0}


def tool(said):
    import subprocess

    name, _, given = said.partition(" ")
    (server,) = json.loads(flags["--mcp-config"])["mcpServers"].values()
    bridge = subprocess.Popen([server["command"], *server["args"]], text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def ask(number, method, params):
        bridge.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method,
                                       "params": params}) + "\n")
        bridge.stdin.flush()
        return json.loads(bridge.stdout.readline())["result"]

    ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    listed = ask(2, "tools/list", {})["tools"]
    called = ask(3, "tools/call", {"name": name, "arguments": json.loads(given or "{}")})
    bridge.stdin.close()
    bridge.wait()
    names = ",".join(one["name"] for one in listed)
    return f"tools: {names}; said: {called['content'][0]['text']}"


def run(said):
    import subprocess

    ran = [subprocess.run(argv, capture_output=True, text=True, check=False)
           for argv in json.loads(said)]
    return json.dumps([[one.returncode, one.stdout, one.stderr] for one in ran])


def looks():
    read = {}
    for at, _, names in os.walk("."):
        for name in names:
            path = pathlib.Path(at, name)
            read[str(path)] = path.read_bytes().decode("latin-1")
    return json.dumps(read, sort_keys=True)


def answer(said):
    # A side question asks it as one would: inside the prompt that tells it what it is.
    asked = re.search(r"<user_question>\n(run: .*)\n</user_question>", said)
    if asked:
        said = asked.group(1)
    if said.startswith("fail: "):
        return None
    if said.startswith("tool: "):
        return tool(said[len("tool: "):])
    if said.startswith("run: "):
        return run(said[len("run: "):])
    if said.startswith("/goal "):
        return "goal met: " + said[len("/goal "):]
    if said == "silent":
        return ""
    if said == "looks":
        return looks()
    if schema:
        return json.dumps({"done": True, "notes": "reviewed"})
    if "Write" not in flags.get("--disallowedTools", "").split(","):
        # One at a time: two agents of a directory would lose a line of each other's, or
        # find the file to rename gone. The directory itself is locked, so that no file
        # of a lock is seen in it.
        there = os.open(".", os.O_RDONLY)
        fcntl.flock(there, fcntl.LOCK_EX)
        # Renamed into place whole: a test may read it as soon as it is there.
        landed = pathlib.Path("landed.txt")
        kept = landed.read_text() if landed.exists() else ""
        pathlib.Path("landed.txt.part").write_text(kept + said + "\n")
        pathlib.Path("landed.txt.part").replace(landed)
        os.close(there)
    return "did: " + said


for line in sys.stdin:
    said = json.loads(line)
    if said.get("type") != "user":
        continue
    text = said["message"]["content"][0]["text"]
    with (own / "heard.log").open("a") as log:
        log.write(json.dumps({"session": session, "model": model, "said": text}) + "\n")
    out({"type": "system", "subtype": "init", "served_by_anthropic": True, "apiKeySource": "none",
         "session_id": session, "model": model, "slash_commands": ["compact"]})
    asked_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with transcript.open("a") as kept:
        kept.write(json.dumps({"type": "user", "sessionId": session, "cwd": os.getcwd(),
                               "timestamp": asked_at, "promptId": str(uuid.uuid4()),
                               "message": {"role": "user", "content": text}}) + "\n")
    if "slowly" in text:
        time.sleep(3)
    answered = answer(text)
    if answered is None:
        out({"type": "result", "subtype": "error_during_execution", "is_error": True,
             "session_id": session, "result": text[len("fail: "):]})
        sys.exit(1)
    spent["in"] += 10
    spent["out"] += TOKENS
    cached = 3 if text.startswith("cached: ") else 0
    spent["cached"] = spent.get("cached", 0) + cached
    usage = {"input_tokens": 10, "output_tokens": TOKENS}
    if cached:
        usage["cache_read_input_tokens"] = cached
    # And what it answered, as Claude Code logs an answer: what a trace reads a turn out of.
    with transcript.open("a") as kept:
        kept.write(json.dumps({
            "type": "assistant", "sessionId": session, "cwd": os.getcwd(),
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "requestId": str(uuid.uuid4()),
            "message": {"id": str(uuid.uuid4()), "model": model, "role": "assistant",
                        "content": [{"type": "text", "text": answered or " "}],
                        "usage": {"input_tokens": 10, "output_tokens": TOKENS}}}) + "\n")
    # One request, said as Claude Code streams it where asked to: opened, written, and closed
    # with what it came to, which is what says its spending exactly.
    request = str(uuid.uuid4())
    streams = "--include-partial-messages" in flags
    if streams:
        out({"type": "stream_event", "event": {"type": "message_start", "message": {
             "id": request, "model": model,
             "usage": {"input_tokens": 10, "output_tokens": 1}}}})
    out({"type": "assistant", "message": {"id": request, "model": model,
         "content": [{"type": "text", "text": answered or " "}], "usage": usage}})
    if streams:
        out({"type": "stream_event", "event": {"type": "message_delta",
             "usage": {"output_tokens": TOKENS}}})
    out({"type": "result", "subtype": "success", "is_error": False, "session_id": session,
         "result": answered, "modelUsage": {model: {
             "inputTokens": spent["in"], "outputTokens": spent["out"],
             **({"cacheReadInputTokens": spent["cached"]} if spent["cached"] else {})}}})
""".replace("TOKENS", str(TOKENS))


def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Makes the stand-in the only `claude` on PATH, gives it a home, and moves into a project.

    Args:
      tmp_path: The test's own directory, which everything goes under.
      monkeypatch: What sets PATH, the CLI's home and the working directory back afterwards.

    Returns:
      The project, which is the working directory now.
    """
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake = binaries / "claude"
    fake.write_text(f"#!{sys.executable}\n{CLAUDE}")
    fake.chmod(0o755)
    # Only the system's own directories besides: a real coding agent installed for whoever
    # runs the suite is never on it, so nothing here can start one by mistake.
    monkeypatch.setenv("PATH", daemons.path(binaries, "/usr/bin", "/bin"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    unbilled(monkeypatch)
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    return project


_CLAUDE_BILLING_ENV = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_CUSTOM_HEADERS",
    "ANTHROPIC_FOUNDRY_API_KEY",
    "ANTHROPIC_FOUNDRY_BASE_URL",
    "ANTHROPIC_FOUNDRY_RESOURCE",
    "AWS_BEARER_TOKEN_BEDROCK",
    "CLAUDE_CODE_API_KEY_HELPER_TTL_MS",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_USE_VERTEX",
    "CLOUD_ML_REGION",
)


def unbilled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unsets every variable that decides how a Claude Code process is billed.

    Whoever runs the suite may have a key, a gateway or a geography of their own set; a
    stand-in Claude is billed by what its test says, never by that.
    """
    for name in _CLAUDE_BILLING_ENV:
        monkeypatch.delenv(name, raising=False)


def priced(*models: str) -> None:
    """Prices models on the price list kept on this machine, as a fetch keeps it, at `RATES`.

    So that what a run of them spends is known: a model nobody lists spends what is not
    known, which no cost cap holds, nor a line of epics carries.

    Args:
      models: The models, the stand-in's own where none is named.
    """
    kept = machine() / "prices.json"
    listed = {"provider": "anthropic", "name": "", "per_million": RATES}
    kept.write_text(
        json.dumps(
            {
                "source": "",
                "etag": "",
                "fetched": 0,
                "date": "2026-12-01",
                "models": dict.fromkeys(models or (MODEL,), listed),
            }
        )
    )


def started(tmp_path: Path) -> list[dict[str, Any]]:
    """Every start of the stand-in `claude` under `tmp_path`, oldest first."""
    log = tmp_path / "claude" / "standin.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


def heard(tmp_path: Path) -> list[dict[str, Any]]:
    """Every prompt the stand-in was given, oldest first: `said`, in which `session`, by `model`."""
    log = tmp_path / "claude" / "heard.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


def write_flow(under: Path, name: str, source: str) -> str:
    """Writes one flow out as a directory and answers with the path a line names it by.

    Its entry point is `main` where it has one alone (:func:`declare`).
    """
    at = under / name
    at.mkdir(parents=True)
    (at / "__init__.py").write_text(source)
    declare(at, source)
    return str(at)


def declare(at: Path, source: str, name: str = "") -> None:
    """Writes the `hmz.toml` of a flow whose `__init__.py` is `source`.

    One entry point per function `source` decorates with `@flow`, keyed by the name `@flow`
    gives it and described by the first line of its docstring; where there is one alone, it
    is keyed `main`, which a path names without a key. The flow is shown as its directory's
    name unless one is given.
    """
    import ast

    keys: list[tuple[str, str]] = []
    lines: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        for decorator in node.decorator_list:
            called = decorator.func if isinstance(decorator, ast.Call) else decorator
            if not (isinstance(called, ast.Name) and called.id == "flow"):
                continue
            named = [
                one.value.value
                for one in getattr(decorator, "keywords", [])
                if one.arg == "name" and isinstance(one.value, ast.Constant)
            ]
            keys.append((str(named[0]) if named else node.name, node.name))
            doc = (ast.get_docstring(node) or "").strip().splitlines()
            lines.append(doc[0].strip() if doc else "")
    if len(keys) == 1:
        keys = [("main", keys[0][1])]
    said = f'format = "0"\ntype = "flow"\nname = "{name or at.name}"\n'
    said += "".join(
        f'\n[entries."{key}"]\nfunction = "__init__:{attr}"\n'
        + (f"description = {json.dumps(line)}\n" if line else "")
        for (key, attr), line in zip(keys, lines, strict=True)
    )
    (at / "hmz.toml").write_text(said)


def hmz_run(*argv: str) -> subprocess.CompletedProcess[str]:
    """Runs `hmz run` as a program, in the working directory, and answers with how it went."""
    return subprocess.run(
        [sys.executable, "-m", "hmz", "run", *argv],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )
