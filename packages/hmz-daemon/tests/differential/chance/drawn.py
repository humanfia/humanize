"""Requests by chance: each a method and parameters, as its schema has them or one step from that.

Nothing is drawn that would matter outside the home it is asked in: every path is beneath it, every
address is one nobody listens at, and no process of anybody else's is ever named. What names
something the daemon made, whose name nobody knows before, is drawn as a :class:`Named` one, and
looked up as it is asked.
"""

from __future__ import annotations

import base64
import copy
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from contract import METHODS, resolved

if TYPE_CHECKING:
    import random

AGENT = "claude/claude-haiku-4-5"
#: More than any process of this machine is numbered, which no signal reaches.
NOBODY = 4_194_305

ODD = [
    "", " ", "\n", "é ü", "日本語", "\U0001f4a5", "a\0b", "a\tb\u2028", "\u202e", ".", "..",
    "../beside/kept", "../../beside/kept", "{root}/beside/kept", "~", "~nobody/x", "%s%n{}", "-rf",
    "--help", "$(touch pwned)", "'; touch pwned; '", "null", "0", "true", "x" * 300, "NaN", "@",
    "/",     "a/b/../c", "link", "gone", "é" * 5000,
]  # fmt: skip
#: Methods that change whatever file they are told to, wherever it is, and what they are not told.
CHANGE = {"env.write", "env.mkdir", "env.rename", "env.remove", "hosts.env.write"}
ELSEWHERE = {
    "",
    ".",
    "..",
    "/",
    "~",
    "../beside/kept",
    "../../beside/kept",
    "{root}/beside/kept",
}
HUGE_TEXT = "h" * 100_000
NUMBERS = [
    -1, 0, 1, 2, 7, 255, 65_536, 2**31 - 1, 2**31, 2**32, 2**53 + 1, 2**63 - 1, 2**63, 2**64,
    -(2**63) - 1, 10**30, 1.0, 1.5, -0.0, 1e300,
]  # fmt: skip
OF_ANOTHER_TYPE = [None, True, False, 0, 1, -1, 1.5, "", "text", [], [1], {}, {"a": 1}]


def b64(said: bytes) -> str:
    return base64.b64encode(said).decode()


def named(kind: str, *others: Any) -> list[Any]:
    """Values of a parameter that names what a daemon made: mostly one it did, of this session."""
    of = {"$named": kind}
    return [
        *[of | {"whose": "mine"}] * 12,
        of | {"whose": "theirs"},
        of | {"whose": "gone"},
        *others,
    ]


PATHS = [
    "a.txt", "a.txt", "d", "d/e/f", "new", "new/er/file", "é ü", ".", "..", "../project/a.txt",
    "link", "link/f", "gone", "bin", "{root}/project/a.txt", "{root}/other/x", "d/../a.txt",
    ".git/HEAD", ".hmz", "", "a.txt/b", "~/kept", "empty", "/",
]  # fmt: skip
#: Without what names a directory that something else lives in.
WRITTEN = [one for one in PATHS if one not in {".", "..", "", "/"}]
WHERE = [
    *["{root}/project"] * 14, "{root}/other", "{root}/project/d", "{root}/linked", "~",
    "{root}/nowhere",     "relative", "", "{root}/project/", "{root}/project/../project",
]  # fmt: skip
FLOWS = ["./works:works", "./works:works", "./works:carries", "./works", "nope", "@theirs/inner",
    "@theirs/nope", "{root}/project/works", "works", "", "../beside", "./works:nope"]  # fmt: skip
NAMES = ["one", "two", "one", "é", "a/b", "../one", "", "A B", "x" * 300]
SOURCES = [
    "{root}/one", "git+file://{root}/one", "git+file://{root}/one@main", "git+file://{root}/one@v9",
    "@theirs/one", "@theirs/nope", "./nope", "git+file:///nowhere", "file://", "", "..",
    "{root}/beside",
]  # fmt: skip
CHATS = ["20260102T030405.000Z", "20260102T030406.000Z", "nope", "../../beside", ""]
EPICS = [
    "20260101T000000.000Z-aaaaaa", "20260101T000001.000Z-aaaaaa", "20260101T000002.000Z-aaaaaa",
    "20260101T000003.000Z-aaaaaa", "nope", "../../../../beside", "",
]  # fmt: skip

#: What a parameter is mostly given, whatever its method; by `method.parameter` where that matters.
LIKELY: dict[str, list[Any]] = {
    "agent": [AGENT, AGENT, "claude", "nobody/x", "claude/x:high", ""],
    "agents": [{"worker": AGENT}, {"worker": AGENT}, {}, {"nobody": AGENT}, {"worker": "nobody/x"},
        {"worker": ""}, {"worker": [AGENT, "nobody/x"]}],
    "accounts.create.answers": [{"ANTHROPIC_API_KEY": "sk-of-nobody"}, {}, {"A": "b"}, {"é": ""}],
    "ai_chan": ["", AGENT, "nobody"],
    "aside": ["one", "two", ""],
    "at": ["{root}/project", "{root}/project/d", "~", "{root}/nowhere", "", "d", "{root}/linked"],
    "attempt": ["attempt-1", "attempt-1", "attempt-2", "short", "é" * 8],
    "backup": [None, [], ["own"], ["nope"], ["own", "own"]],
    "settings.set.backup": [
        {"targets": [], "defaults": []},
        {"targets": [{"name": "own", "url": "{root}/kept.git"}], "defaults": ["own"]},
        {"targets": [{"name": "own"}]}, {"targets": [{}]}, {"defaults": ["nope"]}, {},
    ],
    "budget": [None, {}, {"duration": 60}, {"cost": 1.5}, {"nope": 1}, {"duration": -1},
        {"duration": "1h"}, {"cost": 0}],
    "bytes": [0, 1, 10_000],
    "chat": [*[{"$named": "chat", "whose": "mine"}] * 4, *CHATS],
    "settings.set.chat": [AGENT, "", "nobody"],
    "cli": ["claude", "claude", "codex", "opencode", "nobody", ""],
    "client": [{"name": "again", "kind": "cli"}],
    "cols": [80, 1, 500, 65_536],
    "config": [{}, {"image": "nope"}, {"host": "nowhere"}, {"nope": 1}],
    "cwd": ["{root}/project", "", "d"],
    "data": [b64(b"hi"), b64(b""), b64(bytes(range(256))), "not base64!", "aGk", "aGk=\n"],
    "env.term.input.data": [b64(one) for one in
        (b"echo hi\n", b"exit\n", b"\x03", b"\x04", "echo é\n".encode(), b"cat\n", b"\x1b[A", b"")],
    "days": [1, 30, 365],
    "digest": [*[{"$named": "digest", "whose": "mine"}] * 3, "0" * 64],
    "driver": ["ssh", "docker", "local", "slurm", "nobody", "@theirs/one", ""],
    "end": ["2026-01-02T00:00:09.000Z", "nope", ""],
    "env": named("env", "workspace", "nowhere"),
    "chat.move.env": ["local", "local/{root}/other", "ssh@nowhere", "nope", ""],
    "chat.start.env": [None, None, "local", "local/{root}/other", "ssh@nowhere", "nope"],
    "paths.list.env": ["local", "local/{root}/other", "ssh@nowhere", "nope"],
    "envs": [{}, {"workspace": "local"}, {"workspace": "nope"}, {"nobody": "local"}],
    "flows.parse.agents": [["worker=" + AGENT], [], ["nope"], ["a=b=c", ""]],
    "flows.parse.envs": [["workspace=local"], [], ["nope"], ["a=ssh@x"]],
    "epic": [*[{"$named": "epic", "whose": "mine"}] * 4, *EPICS],
    "every_epic": [False, True],
    "fallback": [[], ["nope"], ["local"]],
    "flow": FLOWS,
    "flow_env": [None, "local", "nope"],
    "settings.get.flow": FLOWS,
    "flowverses.install.flow": ["@theirs/inner", "@theirs/inner", "@theirs/nope", "inner", ""],
    "flowverses.uninstall.flow": ["@theirs/inner", "@theirs/inner", "@theirs/nope", "inner", ""],
    "fork": [False, True],
    "glob": ["*.txt", "", "[", "**", "!d"],
    "graph": [None, "", "one", ["one", "two"], [["one"], "two"]],
    "then": [None, "", "one", ["one", "two"]],
    "handle": named("handle", "nope"),
    "harness": ["claude", "nobody", ""],
    "hash": [*[{"$named": "digest", "whose": "mine"}], "0" * 64],
    "here": ["{root}/project", "", "nope"],
    "id": ["1", "claude", "one", "nope", ""],
    "aichan.rename.id": [1, 2],
    "aichan.forget.id": [1, 2],
    "env.git.rewind.ref": ["HEAD", "HEAD~1", "nope", "-h", "main", "refs/hmz/snapshots/one"],
    "epic.unsay.id": named("line", "nope"),
    "epic.answer.question": named("question", "nope"),
    "epic.answer.text": ["two", '{"many": 4}', '{"many": 4}', '{"many": 5}', "{", "1", "é"],
    "epic.answer.value": [{"many": 4}, {"many": 4}, {"many": 3}, {"many": "some"}, "yes", "", 1,
        [], {"many": 4, "more": 1}],
    "epic.say.to": ["", "", "outworlder:human", "outworlder:nobody", "worker", "nope"],
    "epic.claim.role": ["human", "human", "worker", "", "nope"],
    "epic.release.role": ["human", "human", "worker", "", "nope"],
    "envdrivers.get.id": ["one", "ssh", "@theirs/one", "nope", ""],
    "envdrivers.remove.id": ["one", "one", "ssh", "@theirs/one", "../beside", ""],
    "harnessdrivers.get.id": ["claude", "one", "nope", ""],
    "harnessdrivers.remove.id": ["one", "claude", "../beside", ""],
    "runs.span.id": [0, 1, "1", "nope"],
    "runs.span.layout": ["1", 1, ""],
    "session.cancel.id": [1, 10**9, "nope"],
    "if_match": [None, "", "nope", *[{"$named": "etag", "whose": "mine"}] * 3],
    "into": ["codex", "opencode", "claude", "nobody"],
    "key": ["builder", "worker", "a/1", "", "nope"],
    "backups.pull.key": ["nope", "../../beside", ""],
    "kept": ["", "s1", "nope"],
    "length": [1, 10, 65_536, 1_048_576],
    "limit": [1, 5, 200],
    "listen": [[], ["tcp://127.0.0.1:0"], ["nonsense"], ["tcp://nowhere:99999"], [""]],
    "look": [{}, {"theme": "dark"}, {"theme": "nope"}, {"nope": 1}],
    "message": ["one", "é\n\nlong", "-m"],
    "name": NAMES,
    "flows.get.name": FLOWS,
    "flowverses.get.name": ["theirs", "nope", "../beside", ""],
    "flowverses.fetch.name": ["theirs", "nope", "../beside", ""],
    "flowverses.remove.name": ["theirs", "nope", "../beside", "", "humanize"],
    "flowverses.add.name": ["theirs", "one", "é", "", "../beside", "a/b"],
    "files.create.name": ["x.hmzepic", "é", "", "../beside/x", "a/b"],
    "files.create.size": [0, 2, 10, 1_000_000],
    "notifications": [{}, {"kinds": {}}, {"kinds": {"nope": True}}],
    "nous": [AGENT, "", "nobody"],
    "offset": [0, 0, 1, 2, 99, 2**40],
    "params": [None, {}, {"how": "waits"}, {"how": "returns"}, {"how": 3}, {"nope": 1}],
    "path": PATHS,
    "env.write.path": WRITTEN,
    "env.mkdir.path": WRITTEN,
    "env.rename.path": WRITTEN,
    "env.rename.to": WRITTEN,
    "env.remove.path": WRITTEN,
    "hosts.env.write.path": WRITTEN,
    "runs.import.path": ["{root}/tmp/one.hmzepic", "{root}/project/a.txt", "{root}/nowhere", ""],
    "paths": [["a.txt"], ["."], ["a.txt", "nope"], ["d"], ["../beside/kept"], []],
    "pattern": ["two", "(", "", ".*"],
    "permission": ["read-only", "workspace-write", "danger-full-access"],
    "pid": [NOBODY, 2**31 - 1],
    "policy": ["", "nope", "order"],
    "prefer": ["native", "flow"],
    "preset": ["read-only", "danger-full-access", "nope"],
    "prompt": ["", "hi"],
    "protocol": ["4.16.0", "4.15.0", "9.0.0", "nope"],
    "q": ["", "one", "é", "%"],
    "query": ["two", "é", "(", "nope", "-e"],
    "question": ["why", "", "nope"],
    # What would have a run's failures sent off the machine.
    "reports": [False],
    "resume": [None, "", *[{"$named": "epic", "whose": "mine"}] * 2, *EPICS[:4]],
    "epic.start.resume": [False, True, "", *EPICS[:4]],
    "flows.setup.resume": [False, True, *EPICS[:3]],
    "flows.check.resume": [False, True, *EPICS[:3]],
    "role": ["worker", "", "nope", "é"],
    "rows": [24, 1, 500],
    "runs": ["", "nope"],
    "recall": ["", "nope"],
    "scope": ["daemon", "workspace", "epic", "nope", ""],
    "seconds": [1, 2],
    "session": ["s1", "nope", "../../beside", ""],
    "side": ["", "one", "nope"],
    "size": [0, 1],
    "slot": named("slot", "", "", "chat:0a", "exec:0a", "ai:0a", "nonsense"),
    "chat.start.slot": ["chat:", "chat:", "chat:0b", "exec:0a"],
    "hosts.open.slot": ["", "", "exec:0a", "exec:", "chat:", "chat:0c", "ai:0a", "nope"],
    "epic.attach.slot": named("slot", "", "", "", "exec:0a", "chat:", "chat:0c", "ai:0a", "nope"),
    "source": SOURCES,
    "machines.discover.source": ["", "nope", "{root}/project"],
    "runtimes.discover.source": ["", "nope", "{root}/project"],
    "start": ["2026-01-02T00:00:00.000Z", "nope", ""],
    "started": ["", "2026-01-02T00:00:00.000Z"],
    "status": ["done", "failed", "stopped", "running", "nope"],
    "sub": named("sub", "nope"),
    "target": ["own", "nope", "../beside", ""],
    "task": ["one", "wait", "", "fail: no", "é\n", "crash"],
    "term": named("term", "nope"),
    "text": ["two", "", "é", "/compact", "crash", "wait"],
    "title": ["A title", " ", "é" * 240],
    "to": ["builder", "worker", "", "nope"],
    "nous.rename.to": NAMES,
    "chat.backup.to": [["own"], [], ["nope"]],
    "runs.backup.to": [None, ["own"], [], ["nope"]],
    "tries": [0, 1, 5],
    "timeout": [0, 0.5, 60],
    "typed": ["{root}/pro", "~/", "", "{root}/nowhere/x", "d"],
    "url": ["git+file://{root}/srv/theirs", "{root}/srv/theirs", "git+file:///nowhere", "",
        "./nope",         "git+file://{root}/srv/theirs@v9", "{root}/beside"],
    "value": ["yes", "", 1, True, None, {"a": 1}],
    "on": [True, False, 1],
    "version": ["", "main", "v9", "0.0.1"],
    "way": ["key", "env", "login", "nope", ""],
    "workdir": ["", "{root}/project", "work"],
    "workspace": WHERE,
}  # fmt: skip

#: Programs that end by themselves, or are ended by what the call says of its time.
RUN = [
    ["true"], ["false"], ["echo", "é"], ["sh", "-c", "echo out; echo err >&2; exit 3"], ["no-such"],
    ["cat"], ["sleep", "0.2"], ["sleep", "30"], ["head", "-c", "3000000", "/dev/zero"], [""], [],
    ["sh", "-c", "kill -9 $$"], ["pwd"],
]  # fmt: skip
LIKELY["argv"] = RUN

#: Parameters that are never drawn but from what is likely, or of another type: what else they
#: could name, or do, is not this home's.
HELD = {"pid", "argv", "reports", "listen", "url", "source", "path", "paths", "to", "at", "cwd",
    "data", "env", "envs", "config", "driver", "workspace", "typed", "here", "workdir"}  # fmt: skip


@dataclass
class Asked:
    """One request, by the session of two that asks it, and how it is not what its schema states."""

    session: int
    method: str
    params: dict[str, Any]
    odd: str = ""
    #: What is not looked up in the answers so far, but said as it is.
    extra: dict[str, Any] = field(default_factory=dict)

    def told(self) -> dict[str, Any]:
        return {key: one for key, one in asdict(self).items() if one or key != "extra"}


#: Parameters a call says little without, though its schema leaves them out.
MOSTLY = {"epic.answer.question", "epic.say.text", "epic.claim.role"}


def _by_schema(chance: random.Random, schema: dict[str, Any], depth: int = 0) -> Any:
    """A value of a schema, for a parameter nothing is known of."""
    schema = resolved(schema)
    if "enum" in schema:
        return chance.choice(schema["enum"])
    for either in ("oneOf", "anyOf"):
        if either in schema:
            return _by_schema(chance, chance.choice(schema[either]), depth)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = chance.choice(kind)
    match kind:
        case "string":
            longest = schema.get("maxLength", 200_000)
            return chance.choice([*ODD, "one", "two", "three"])[:longest] or "one"
        case "integer" | "number":
            least = schema.get("minimum", 0)
            return chance.choice(
                [least, least + 1, schema.get("maximum", least + 2**31)]
            )
        case "boolean":
            return chance.random() < 0.5
        case "null":
            return None
        case "array":
            many = chance.choice([0, 1, 2])
            of = schema.get("items", {"type": "string"})
            return [_by_schema(chance, of, depth + 1) for _ in range(many)]
        case "object":
            required = schema.get("required", ())
            made = {
                name: _by_schema(chance, of, depth + 1)
                for name, of in schema.get("properties", {}).items()
                if name in required or chance.random() < 0.4
            }
            others = schema.get("additionalProperties")
            if isinstance(others, dict) and others:
                made[chance.choice(["one", "é"])] = _by_schema(
                    chance, others, depth + 1
                )
            return made
    return chance.choice(["one", 1, None, True, {}])


def _likely(chance: random.Random, method: str, param: dict[str, Any]) -> Any:
    name = param["name"]
    if name == "idem":
        return f"k{chance.randrange(30)}"
    given = LIKELY.get(f"{method}.{name}", LIKELY.get(name))
    if given is not None and (name in HELD or chance.random() < 0.9):
        return copy.deepcopy(chance.choice(given))
    return _by_schema(chance, param["schema"])


#: One step from what a schema states.
STEPS = ["left out", "of another type", "null", "empty", "huge", "a number", "unknown",
    "odd"]  # fmt: skip


def _one_off(
    chance: random.Random, method: str, params: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    params = dict(params)
    stated = [one["name"] for one in METHODS[method]["params"]]
    step = chance.choice(STEPS)
    if step == "unknown" or not stated:
        name = chance.choice(["nope", "é", "", "Workspace", "sub ", "__proto__"])
        return {**params, name: chance.choice(OF_ANOTHER_TYPE)}, f"unknown {name!r}"
    name = chance.choice([*params, *params, *stated])
    match step:
        case "left out":
            params.pop(name, None)
        case "of another type":
            params[name] = chance.choice(OF_ANOTHER_TYPE)
        case "null":
            params[name] = None
        case "empty":
            params[name] = chance.choice(["", [], {}])
        case "huge":
            params[name] = chance.choice(
                [HUGE_TEXT, ["x"] * 3000, {str(n): n for n in range(3000)}, 2**64]
            )
        case "a number":
            params[name] = chance.choice(NUMBERS)
        case _:
            params[name] = chance.choice(
                [one for one in ODD if not (method in CHANGE and one in ELSEWHERE)]
            )
    # A process of somebody's, or every one of them.
    if name == "pid" and isinstance(params.get(name), (int, float)):
        params[name] = -NOBODY
    return params, f"{name} {step}"


#: What a person does of a flow that waits for an answer.
OF_A_PERSON = [
    *["epic.answer"] * 6, *["epic.say"] * 3, *["epic.unsay"] * 3, "epic.claim", "epic.release",
    "epic.afk",
]  # fmt: skip


def request(chance: random.Random, method: str, session: int = 0) -> Asked:
    """A request of a method, up to half of them one step from what it states."""
    params = {
        one["name"]: _likely(chance, method, one)
        for one in METHODS[method]["params"]
        if one.get("required")
        or chance.random() < (0.9 if f"{method}.{one['name']}" in MOSTLY else 0.35)
    }
    if method == "epic.answer" and chance.random() < 0.8:
        # Which says one of the two, as an answer does.
        left, kept = chance.sample(["text", "value"], 2)
        params.pop(left, None)
        params[kept] = copy.deepcopy(chance.choice(LIKELY[f"{method}.{kept}"]))
    if chance.random() < (0.7 if method in OF_A_PERSON else 0.5):
        return Asked(session, method, params)
    params, odd = _one_off(chance, method, params)
    return Asked(session, method, params, odd)


#: What is asked of a run or an environment by its subscription, which only a host answers.
OF_A_HOST = [
    one for one in METHODS if one.startswith(("epic.", "env.", "hosts.", "chat.", "btw."))
]  # fmt: skip
#: What leaves the rest of a sequence nothing to ask of, which is drawn less often.
ENDING = {"epic.quit", "epic.detach", "hosts.stop", "hosts.detach", "chat.delete"}
OF_A_HOST = [one for one in OF_A_HOST for _ in range(1 if one in ENDING else 4)]


def of_a_person() -> list[Asked]:
    """What such a flow has a person do that nothing refuses: take a line back, and answer."""
    sub, line, question = (named(kind)[0] for kind in ("sub", "line", "question"))
    return [
        Asked(0, "epic.say", {"sub": sub, "text": "two"}),
        Asked(0, "epic.unsay", {"sub": sub, "id": line}),
        *(
            Asked(session, "epic.answer", {"sub": sub, "question": question, **said})
            for session, said in (
                (0, {"value": {"many": 4}}),
                (1, {"text": "since"}),
                (1, {"text": '{"many": 6}'}),
                (0, {"value": "since"}),
            )
        ),
    ]


def is_slow(method: str) -> bool:
    """Whether it may start the driver of every harness there is, which takes a machine seconds."""
    of = ("accounts.", "chat.harness.", "flows.backends", "harnessdrivers.", "nous.")
    return method.startswith(of)


def sequence(chance: random.Random, most: int, prologue: str) -> list[Asked]:
    """Some requests, one after another, of two sessions, few of them with a slow one."""
    hosted = prologue != "nothing"
    asked = []
    slow = chance.random() < 0.2
    of_a_host, of_any = (
        [one for one in some if slow or not is_slow(one)]
        for some in (OF_A_HOST, METHODS)
    )
    for _ in range(chance.randint(3, most)):
        of = of_a_host if hosted and chance.random() < 0.75 else of_any
        if prologue == "asks" and chance.random() < 0.6:
            of = OF_A_PERSON
        asked.append(request(chance, chance.choice(of), int(chance.random() < 0.25)))
    return asked
