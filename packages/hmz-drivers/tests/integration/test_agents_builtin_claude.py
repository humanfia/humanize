"""Claude Code: one `claude --print` held open, spoken to in stream-json a line at a time.

The process is a scripted one that answers each user message the driver writes with the lines
a test hands it -- so what is checked is the command it was started as, what was written to
it, and the turn read back out of what it wrote.
"""

from __future__ import annotations

import errno
import json
import plistlib
import re
import subprocess
import types
from dataclasses import replace
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import pytest
from pydantic import BaseModel

from claude_driver import (
    claude_accounting,
    claude_launch,
)
from claude_driver import claude_settings as settings
from claude_driver.claude_agent import (
    ClaudeCodeAgent,
    ClaudeCodeAgentConfig,
    ClaudeCodeSession,
)
from hmz.coganchor import models, prices
from hmz.coganchor.agents import (
    Event,
    Failed,
    Moment,
    Question,
    Unserved,
    Verdict,
)
from hmz.coganchor.agents.base import KEEPING, AgentBase
from hmz.coganchor.agents.hooks import UNTABLED, WAITING
from hmz.coganchor.fence import Fence
from hmz.coganchor.owned import Refused
from hmz.drivers._internal.model.budget import Billing, Counting, Strictness
from tests.support import standing
from tests.support.coganchor.doubles_u4 import Process, Spawner, offering
from tests.support.doubles_agents import unbilled
from tests.support.homes import setting

from ..support import client
from ..support.owner_scripted import Scripted

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from hmz.coganchor.agents import Occasion, Usage
    from hmz.coganchor.launch import Launch


@pytest.fixture(autouse=True)
def _alone(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Driven against stand-in processes alone, as a unit test is (`tests.standing`).

    Named to come before this module's other autouse fixtures, which pytest runs in the
    order of their names: they set up on top of it, as they did under the unit conftest.
    """
    client.offline(standing.coganchor_stand_in(tmp_path_factory), monkeypatch)


#: What every agent here is made with unless a test says otherwise.
_DEFAULTS: dict[str, Any] = {"model": "claude-x", "effort": ""}


class _Permit(NamedTuple):
    """What the owner of a session says that it is held to."""

    rules: tuple[tuple[str, str], ...] | None
    online: bool = True


#: A permission that writes nothing, and one that writes somewhere: the two grants a driver
#: reads off it, each with the network open so that the web tools stay out of it.
_READS = _Permit((("/", "read"),))
_WRITES = _Permit((("/", "read"), ("/w", "write")))
#: One that holds it to nothing.
_FREE = _Permit(None)


def _flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def _text(said: Any) -> str:
    """The words of a user message written to Claude."""
    return str(said["message"]["content"][0]["text"])


class _Claude:
    """What the scripted `claude` says: an answer per message, from a queue of answers."""

    def __init__(self, spawner: Spawner) -> None:
        self.answers: list[Callable[[Process, str], None]] = []
        self.model = "claude-x"
        self.mode = ""
        #: What its `system/init` lists as slash commands and as skills.
        self.commands: list[str] = []
        self.skills: list[str] = []
        #: The models `set_model` takes, by what each resolves to.
        self.models = {"claude-y": "claude-y", "sonnet": "claude-sonnet-9"}
        #: What its `auth status` says: a sign-in to a plan that includes its use.
        self.auth: dict[str, Any] = {
            "loggedIn": True,
            "authMethod": "claude.ai",
            "apiProvider": "firstParty",
            "subscriptionType": "max",
        }
        #: Each `auth status` asked, kept apart from the processes a session runs.
        self.authed: list[Process] = []
        #: Whether each answer opens with a `system/init`, as Claude's does.
        self.inits = True
        #: A process to end as the next `auth status` is asked: one going away mid-probe.
        self.ends: Process | None = None
        #: What it says before it answers the next control request: a turn of its own ending.
        self.drains: list[dict[str, Any]] = []
        #: Whether it goes away instead of answering the next control request, signed in to
        #: something else by then.
        self.leaves: dict[str, Any] | None = None
        self._spawner = spawner
        spawner.replying(self._heard)
        spawner.script = self._started

    def _started(self, proc: Process) -> None:
        """Answers `auth status` at once, as Claude's does; any other process stays up."""
        if proc.args[-3:] == ["auth", "status", "--json"]:
            self._spawner.started.remove(proc)
            self.authed.append(proc)
            if self.ends is not None:
                self.ends.exit(0)
                self.ends.wait()  # gone, and reaped: what a process that exited polls as
                self.ends = None
            proc.say(self.auth)
            proc.exit(0)

    def _heard(self, proc: Process, said: Any) -> None:
        request: dict[str, Any] = said.get("request") or {}
        if (
            said.get("type") == "control_request"
            and request.get("subtype") == "set_model"
        ):
            proc.say(*self.drains)
            self.drains = []
            if self.leaves is not None:
                self.auth.update(self.leaves)
                self.leaves = None
                proc.exit(1)
                return
            asked = str(request.get("model"))
            answer: dict[str, Any] = (
                {"subtype": "success", "response": {"model": self.models[asked]}}
                if asked in self.models
                else {"subtype": "error", "error": f"Model '{asked}' not found"}
            )
            proc.say(
                {
                    "type": "control_response",
                    "response": {"request_id": said["request_id"], **answer},
                }
            )
            return
        if said.get("type") != "user" or _text(said) == "also this":
            return
        session = (
            _flag(proc.args, "--session-id")
            if "--session-id" in proc.args
            else _flag(proc.args, "--resume")
        )
        if "--fork-session" in proc.args:
            session = f"{session}-forked"
        if self.inits:
            proc.say(
                {
                    "type": "system",
                    "subtype": "init",
                    "served_by_anthropic": True,
                    "apiKeySource": "none",
                    "session_id": session,
                    "model": self.model,
                    "permissionMode": self.mode or "default",
                    "slash_commands": self.commands,
                    "skills": self.skills,
                }
            )
        answering = self.answers.pop(0) if self.answers else _says("done")
        answering(proc, session)


def _result(text: str = "done", **more: Any) -> dict[str, Any]:
    return {"type": "result", "subtype": "success", "result": text} | more


def _says(*lines: dict[str, Any] | str) -> Callable[[Process, str], None]:
    """An answer: these lines, and a result carrying the last string among them."""

    def answer(proc: Process, session: str) -> None:
        del session
        text = "done"
        for one in lines:
            if isinstance(one, str):
                text = one
                proc.say(_assistant({"type": "text", "text": one}))
            else:
                proc.say(one)
        if not any(
            isinstance(one, dict) and one.get("type") == "result" for one in lines
        ):
            proc.say(_result(text))

    return answer


def _assistant(
    *parts: dict[str, Any], message: str = "m1", **usage: int
) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {"id": message, "content": list(parts), "usage": usage},
    }


@pytest.fixture
def spawner(monkeypatch: pytest.MonkeyPatch) -> Spawner:
    """Every process a turn asks for, scripted rather than started."""
    return Spawner(monkeypatch)


@pytest.fixture(autouse=True)
def managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This machine's managed settings, kept in a folder of the test's and empty until said."""
    folder = tmp_path / "managed"
    (folder / "managed-settings.d").mkdir(parents=True)
    monkeypatch.setattr(settings, "MANAGED", (tmp_path / "device.plist", folder))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "home"))
    unbilled(monkeypatch)
    return folder


@pytest.fixture
def claude(spawner: Spawner, monkeypatch: pytest.MonkeyPatch) -> _Claude:
    """The scripted CLI, on an account whose catalogue lists nothing."""
    monkeypatch.setattr(models, "offered", offering())
    return _Claude(spawner)


def _agent(**given: Any) -> ClaudeCodeAgent:
    return ClaudeCodeAgent(ClaudeCodeAgentConfig(**_DEFAULTS | given))


def _held(at: Path, fence: _Permit | None, **given: Any) -> ClaudeCodeAgent:
    """An agent whose owner starts its Claude, in `at`, held to that; or, for None, by hand.

    Its account's own home is `home` in `at`, as :func:`managed` has it.
    """
    agent = _agent(**given)
    if fence is not None:
        owner = Scripted(at, at / "home")
        agent.owned = owner.session(at, fence.rules, online=fence.online)
    return agent


@pytest.mark.parametrize(
    "rules",
    [
        ("b", "a"),
        ("a", "a"),
        ("",),
        ("a,b",),
        tuple(f"r{n:02}" for n in range(33)),
    ],
)
def test_allowed_tools_must_be_unique_sorted_rules(rules: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="allowed_tools"):
        ClaudeCodeAgentConfig(model="m", effort="", allowed_tools=rules)


def test_a_session_is_one_process_started_as_print_over_stream_json(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    assert isinstance(session, ClaudeCodeSession)
    assert session("first") == "done"
    assert session("second") == "done"
    (proc,) = spawner.started
    argv = proc.args
    assert argv[:7] == [
        "claude",
        "--print",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    assert "--include-partial-messages" in argv
    assert _flag(argv, "--model") == "claude-x"
    assert json.loads(_flag(argv, "--settings")) == {}
    for absent in (
        "--effort",
        "--permission-mode",
        "--disallowedTools",
        "--allowedTools",
    ):
        assert absent not in argv
    assert proc.cwd == str(tmp_path)
    assert proc.environ["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert proc.stdin is not None
    assert [one["message"]["content"][0]["text"] for one in proc.stdin.said] == [
        "first",
        "second",
    ]
    assert session.id == _flag(argv, "--session-id")


def test_a_turn_never_lets_claude_fall_back_to_another_model(
    spawner: Spawner,
    claude: _Claude,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_NO_MODEL_FALLBACK", "0")

    _agent().new(tmp_path)("hi")

    assert spawner.last.environ["CLAUDE_CODE_NO_MODEL_FALLBACK"] == "1"


def test_a_fresh_session_reads_no_memory_an_earlier_one_saved(
    spawner: Spawner,
    claude: _Claude,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_DISABLE_AUTO_MEMORY", "0")

    _agent().new(tmp_path)("hi")

    assert spawner.last.environ["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_an_agent_with_no_fence_is_told_nothing_of_a_grant(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    _agent().new(tmp_path)("go")
    argv = spawner.last.args
    for absent in (
        "--permission-mode",
        "--tools",
        "--permission-prompt-tool",
        "--disallowedTools",
    ):
        assert absent not in argv


@pytest.mark.parametrize("starts", ["its owner", "its driver"])
def test_a_fence_that_writes_nothing_withholds_the_writing_tools_and_keeps_the_shell(
    spawner: Spawner, claude: _Claude, tmp_path: Path, starts: str
) -> None:
    """Whoever starts it: a copy of this package, no one of Humanize's own, does it itself."""
    claude.mode = "bypassPermissions"
    by_owner = starts == "its owner"
    agent = _held(tmp_path, _READS) if by_owner else _agent(fence=Fence(online=True))
    agent.new(tmp_path)("go")
    argv = spawner.last.args
    assert _flag(argv, "--permission-mode") == "bypassPermissions"
    assert _flag(argv, "--tools") == "default"
    denied = _flag(argv, "--disallowedTools").split(",")
    assert denied == ["Edit", "Write", "NotebookEdit"]
    assert _flag(argv, "--permission-prompt-tool") == "stdio"
    assert "plan" not in argv


def test_a_fence_that_writes_somewhere_gives_every_tool(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.mode = "bypassPermissions"
    _held(tmp_path, _WRITES).new(tmp_path)("go")
    argv = spawner.last.args
    assert _flag(argv, "--permission-mode") == "bypassPermissions"
    assert _flag(argv, "--permission-prompt-tool") == "stdio"
    assert "--tools" not in argv
    assert "--disallowedTools" not in argv


def test_the_writing_tools_withheld_join_the_others_on_one_list(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.mode = "bypassPermissions"
    agent = _held(tmp_path, _Permit(_READS.rules, online=False))
    agent.disable_goals()
    agent.new(tmp_path)("go")
    argv = spawner.last.args
    assert argv.count("--disallowedTools") == 1
    denied = set(_flag(argv, "--disallowedTools").split(","))
    assert {"Edit", "Write", "NotebookEdit", "WebSearch", "WebFetch", "Agent"} <= denied
    assert "Bash" not in denied


def test_what_the_config_says_reaches_the_command_line(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    agent = _agent(
        effort="high",
        service_tier="fast",
        web_search=False,
        allowed_tools=("Bash(git:*)", "Read"),
        partial_messages=False,
    )
    agent.disable_goals()
    agent.new(tmp_path)("go")
    argv = spawner.last.args
    assert _flag(argv, "--effort") == "high"
    assert json.loads(_flag(argv, "--settings")) == {"fastMode": True}
    denied = _flag(argv, "--disallowedTools").split(",")
    assert {"Agent", "Workflow", "CronCreate", "WebSearch", "WebFetch"} <= set(denied)
    assert _flag(argv, "--allowedTools") == "Bash(git:*),Read"
    assert "--include-partial-messages" not in argv


class _Shape(BaseModel):
    ok: bool


def test_a_shaped_turn_is_a_process_told_the_schema(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.answers = [_says(_result('{"ok": true}'))]
    session = _agent().new(tmp_path)
    assert session("judge", schema=_Shape) == _Shape(ok=True)
    schema = json.loads(_flag(spawner.last.args, "--json-schema"))
    assert schema["properties"]["ok"]["type"] == "boolean"


def test_a_moved_effort_resumes_the_conversation_in_a_new_process(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    session("one")
    first = spawner.last
    session.effort = "low"
    session("two")
    second = spawner.last
    assert second is not first
    assert first.stdin is not None
    assert first.stdin.closed
    assert _flag(second.args, "--resume") == session.id
    assert _flag(second.args, "--effort") == "low"


def test_a_turn_says_what_the_agent_did(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.answers = [
        _says(
            _assistant(
                {"type": "thinking", "thinking": "hmm"},
                {"type": "text", "text": "looking"},
                {
                    "type": "tool_use",
                    "id": "t1",
                    "name": "Read",
                    "input": {"file_path": "a.py"},
                },
                {
                    "type": "tool_use",
                    "id": "t2",
                    "name": "Task",
                    "input": {"description": "dig"},
                },
            ),
            {
                "type": "user",
                "message": {"content": [{"type": "tool_result", "tool_use_id": "t2"}]},
            },
            "found it",
        )
    ]
    events = list(_agent().new(tmp_path).stream("go"))
    assert [(one.kind, one.text, one.whose) for one in events[:-1]] == [
        ("reasoning", "hmm", ""),
        ("text", "looking", ""),
        ("tool", "Read a.py", ""),
        ("subagent", "Task dig", "t2"),
        ("subagent-ends", "Task dig", "t2"),
        ("text", "found it", ""),
    ]
    assert (events[-1].kind, events[-1].text) == ("result", "found it")


def test_a_user_message_of_plain_text_is_read_past(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    # What Claude says back in the user's place after a `/compact`: text, not tool answers.
    claude.answers = [
        _says(
            {"type": "user", "message": {"content": "This session is being continued"}},
            "compacted",
        )
    ]

    events = list(_agent().new(tmp_path).stream("/compact", native=True))

    assert (events[-1].kind, events[-1].text) == ("result", "compacted")


def test_a_keep_alive_line_is_read_past(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    # What 2.1.333 and later write while a turn waits on the API.
    claude.answers = [_says({"type": "keep_alive"}, "done")]

    events = list(_agent().new(tmp_path).stream("go"))

    assert [(one.kind, one.text) for one in events] == [
        ("text", "done"),
        ("result", "done"),
    ]


def test_a_reach_is_said_once_as_it_starts(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    def partial(event: dict[str, Any]) -> dict[str, Any]:
        return {"type": "stream_event", "event": event}

    claude.answers = [
        _says(
            partial(
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "tool_use", "id": "w", "name": "Write"},
                }
            ),
            partial(
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {
                        "type": "input_json_delta",
                        "partial_json": '{"file_path": "big.txt", "content": "',
                    },
                }
            ),
            partial({"type": "content_block_stop", "index": 0}),
            _assistant(
                {
                    "type": "tool_use",
                    "id": "w",
                    "name": "Write",
                    "input": {"file_path": "big.txt"},
                }
            ),
        )
    ]
    events = list(_agent().new(tmp_path).stream("go"))
    assert [(one.kind, one.text) for one in events if one.kind == "tool"] == [
        ("tool", "Write big.txt")
    ]


def test_what_a_turn_cost_is_the_rise_in_the_running_total(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    def totals(inputs: int, outputs: int) -> dict[str, Any]:
        return {
            "modelUsage": {"claude-x": {"inputTokens": inputs, "outputTokens": outputs}}
        }

    claude.answers = [
        _says(_result("a", **totals(100, 10))),
        _says(_result("b", **totals(150, 30))),
    ]
    session = _agent().new(tmp_path)
    first = list(session.stream("one"))[-1]
    second = list(session.stream("two"))[-1]
    assert first.tokens == {"claude-x": 110}
    assert dict(second.spent) == {"input": 50, "output": 20}
    assert second.tokens == {"claude-x": 70}
    assert session.spent().total == 180


def test_what_each_message_cost_is_counted_as_it_lands(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.answers = [
        _says(
            _assistant({"type": "text", "text": "x"}, input_tokens=40, output_tokens=5),
            _result(
                "x",
                modelUsage={"claude-x": {"inputTokens": 40, "outputTokens": 9}},
            ),
        )
    ]
    session = _agent().new(tmp_path)
    result = list(session.stream("go"))[-1]
    assert dict(result.spent) == {"input": 40, "output": 9}
    assert dict(session.spent()) == {"input": 40, "output": 9}


def _hourly(split: bool) -> dict[str, Any]:
    """A turn total of 100,000 cache writes, all to the one-hour cache where it says so."""
    usage: dict[str, int] = {
        "inputTokens": 6,
        "outputTokens": 500,
        "cacheCreationInputTokens": 100_000,
    }
    if split:
        usage["cacheCreationEphemeral5mInputTokens"] = 0
        usage["cacheCreationEphemeral1hInputTokens"] = 100_000
    return {"modelUsage": {"claude-x": usage}}


@pytest.mark.parametrize("split", [True, False])
def test_one_hour_cache_writes_are_counted_beside_the_kinds_once(
    spawner: Spawner, claude: _Claude, tmp_path: Path, split: bool
) -> None:
    message = _assistant({"type": "text", "text": "x"})
    message["message"]["usage"] = {
        "input_tokens": 6,
        "output_tokens": 1,
        "cache_creation_input_tokens": 100_000,
        "cache_creation": {
            "ephemeral_5m_input_tokens": 0,
            "ephemeral_1h_input_tokens": 100_000,
        },
    }

    def partial(event: dict[str, Any]) -> dict[str, Any]:
        return {"type": "stream_event", "event": event}

    claude.answers = [
        _says(
            partial({"type": "message_start", "message": {"id": "m1"}}),
            message,
            # What closes the message repeats the writes and leaves the split out.
            partial(
                {
                    "type": "message_delta",
                    "usage": {
                        "output_tokens": 500,
                        "cache_creation_input_tokens": 100_000,
                    },
                }
            ),
            _result("x", **_hourly(split)),
        )
    ]
    session = _agent().new(tmp_path)
    result = list(session.stream("go"))[-1]
    spent = session.spent()
    assert dict(spent) == {"input": 6, "output": 500, "cache_write": 100_000}
    assert spent.hour == 100_000
    assert dict(result.spent) == dict(spent)
    # The totals leave the split out where they do not state it: the request's own one-hour
    # writes stand, never read as none.
    assert result.spent.hour == 100_000


def test_a_message_past_a_long_context_line_is_counted_beside_the_kinds_once(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def tiered(
        request: Mapping[str, float],
        model: str,
        *,
        hour: float = 0.0,
        tier: str = "",
        place: str = "",
    ) -> dict[str, float]:
        del tier, place  # every request here is served at the standard tier, anywhere
        prompt = request.get("input", 0.0) + request.get("cache_read", 0.0)
        if model != "claude-long" or prompt <= 1000:
            return {}
        marked = {f"{kind}>1000": tokens for kind, tokens in request.items()}
        return marked | ({"cache_write_1h>1000": hour} if hour else {})

    # Marked off the list the agent's run read as it started, as a run hands its agents one.
    agent = _agent()
    agent.prices = cast("Any", types.SimpleNamespace(tiered=tiered))
    message = _assistant(
        {"type": "text", "text": "x"},
        input_tokens=6,
        cache_read_input_tokens=2000,
        cache_creation_input_tokens=40,
    )
    message["message"]["model"] = "claude-long"
    message["message"]["usage"]["cache_creation"] = {"ephemeral_1h_input_tokens": 40}

    def partial(event: dict[str, Any]) -> dict[str, Any]:
        return {"type": "stream_event", "event": event}

    used = {
        "inputTokens": 6,
        "outputTokens": 500,
        "cacheReadInputTokens": 2000,
        "cacheCreationInputTokens": 40,
    }
    claude.answers = [
        _says(
            partial(
                {
                    "type": "message_start",
                    "message": {"id": "m1", "model": "claude-long"},
                }
            ),
            message,
            message,
            # What closes the message names neither it nor the model that wrote it.
            partial({"type": "message_delta", "usage": {"output_tokens": 500}}),
            _result("x", modelUsage={"claude-long": used}),
        )
    ]
    session = agent.new(tmp_path)
    result = list(session.stream("go"))[-1]
    spent = session.spent()
    marked = {
        "input>1000": 6,
        "cache_read>1000": 2000,
        "cache_write>1000": 40,
        "cache_write_1h>1000": 40,
        "output>1000": 500,
    }
    assert dict(spent) == {
        "input": 6,
        "output": 500,
        "cache_read": 2000,
        "cache_write": 40,
    }
    assert spent.tiered == marked
    assert dict(result.spent) == dict(spent)
    assert result.spent.tiered == marked


def test_one_hour_cache_writes_only_the_turn_total_names_are_counted(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.answers = [_says(_result("x", **_hourly(split=True)))]
    session = _agent().new(tmp_path)
    list(session.stream("go"))
    assert session.spent()["cache_write"] == 100_000
    assert session.spent().hour == 100_000


@pytest.mark.parametrize(
    ("ending", "match"),
    [
        (_result("the model refused", is_error=True), "the model refused"),
        ({"type": "result", "subtype": "error_max_turns"}, "error_max_turns"),
        (_result("", stop_reason="max_tokens"), "max_tokens"),
        (_result("", terminal_reason="aborted"), "aborted"),
        (
            {
                "type": "result",
                "subtype": "error_during_execution",
                "errors": ["e1", "e2"],
            },
            "e1; e2",
        ),
    ],
)
def test_a_result_that_did_not_finish_the_turn_fails_it(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    ending: dict[str, Any],
    match: str,
) -> None:
    def fails(proc: Process, session: str) -> None:
        _says(ending)(proc, session)
        # Its stderr ended as well, so the driver need not wait out its drain.
        proc.stderr.end()

    claude.answers = [fails]
    session = _agent().new(tmp_path)
    with pytest.raises(Failed, match=match):
        session("go")
    with pytest.raises(RuntimeError):
        _ = session.id


def test_a_session_closed_while_its_stop_hook_decides_keeps_the_answer(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.answers = [_says("first"), _says("second")]
    agent = _agent()
    said: list[Any] = []
    agent.watch(lambda _agent, _session, event: said.append(event))
    session = agent.new(tmp_path)

    def keep_going(occasion: Occasion) -> Verdict:
        del occasion
        # Closed while the hook is still deciding whether to send the agent on.
        session.close()
        return Verdict(refused=True, because="go on")

    agent.hooks.on(Moment.STOP, keep_going)
    assert session("go") == "first"
    assert [one.text for one in said if one.kind == "notice"] == [
        "turn cut off: the session was closed"
    ]
    # The continuation is not sent: no second `claude` is started to take it.
    assert len(spawner.started) == 1


_CEILING = (
    "API Error: Claude's response exceeded the 128000 output token maximum. To configure "
    "this behavior, set the CLAUDE_CODE_MAX_OUTPUT_TOKENS environment variable."
)


@pytest.mark.parametrize(
    "ending",
    [
        _result(_CEILING, is_error=True),
        _result("", is_error=True, stop_reason="max_tokens"),
        _result("", is_error=True, error="max_output_tokens"),
        _result("", is_error=True, errors=[_CEILING]),
    ],
)
def test_a_turn_at_the_models_output_token_maximum_is_cut_short_not_failed(
    spawner: Spawner, claude: _Claude, tmp_path: Path, ending: dict[str, Any]
) -> None:
    aside = _assistant({"type": "text", "text": "aside"}) | {"parent_tool_use_id": "t9"}
    claude.answers = [_says("halfway", aside, ending), _says("onwards")]
    agent = _agent()
    said: list[Any] = []
    agent.watch(lambda _agent, _session, event: said.append(event))
    session = agent.new(tmp_path)
    assert session("go") == "halfway"
    assert [one.text for one in said if one.kind == "notice"] == [
        "turn cut off: the model's maximum of output tokens"
    ]
    # Taken once, and landed: the next turn carries on the same conversation, in the same
    # process.
    assert session("next") == "onwards"
    assert len(spawner.started) == 1
    assert _flag(spawner.last.args, "--session-id") == session.id


def test_a_process_that_goes_away_fails_the_turn_with_what_it_said(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    def leaves(proc: Process, session: str) -> None:
        del session
        proc.complain("the account was signed out")
        proc.exit(2)

    claude.answers = [leaves]
    with pytest.raises(Failed, match="signed out") as failed:
        _agent().new(tmp_path)("go")
    assert failed.value.returncode == 2


def test_a_session_claude_names_is_the_runs_even_where_the_process_goes_away(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    said: list[str] = []

    class Run:
        @property
        def keeps(self) -> Path:
            return tmp_path

        def opened(
            self,
            agent: AgentBase,
            session: str,
            parent: str = "",
            *,
            holder: object = None,
        ) -> None:
            del agent, parent, holder
            said.append(session)

        def held(self, agent: AgentBase, session: str, holder: object) -> None:
            del agent, session, holder

    def leaves(proc: Process, session: str) -> None:
        del session
        proc.exit(2)

    claude.answers = [leaves]
    agent = _agent()
    agent.epic = Run()
    session = agent.new(tmp_path)
    with pytest.raises(Failed):
        session("go")
    # Named on its first line, which is all it said: written down, and not opened.
    (named,) = said
    assert session.named == named
    assert agent.opened == []


def test_a_model_it_does_not_know_is_said_once(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.model = "claude-default"
    session = _agent().new(tmp_path)
    notices = [one.text for one in session.stream("one") if one.kind == "notice"]
    assert len(notices) == 1
    assert "does not know the model 'claude-x'" in notices[0]
    assert not [one for one in session.stream("two") if one.kind == "notice"]


@pytest.mark.parametrize("running", ["claude-x", "claude-x-20260101", "claude-x[1m]"])
def test_the_model_it_was_told_under_another_spelling_is_no_news(
    spawner: Spawner, claude: _Claude, tmp_path: Path, running: str
) -> None:
    claude.model = running
    assert not [
        one for one in _agent().new(tmp_path).stream("go") if one.kind == "notice"
    ]


def _asking(request: dict[str, Any]) -> Callable[[Process, str], None]:
    """An answer that first asks for something over the control protocol.

    As the CLI does: only a process told `--permission-prompt-tool stdio` routes the request
    to its reader. Any other denies the tool by itself and names it in the result.
    """

    def answer(proc: Process, session: str) -> None:
        if "--permission-prompt-tool" in proc.args:
            asked = {"type": "control_request", "request_id": "r1", "request": request}
            _says(asked)(proc, session)
        else:
            denied = [{"tool_name": request["tool_name"]}]
            _says(_result(permission_denials=denied))(proc, session)

    return answer


def _replied(proc: Process) -> dict[str, Any]:
    assert proc.stdin is not None
    (reply,) = [one for one in proc.stdin.said if one["type"] == "control_response"]
    assert reply["response"]["request_id"] == "r1"
    return reply["response"]["response"]


@pytest.mark.parametrize("fence", [_READS, _WRITES])
def test_a_permission_is_granted_whatever_the_fence_writes(
    spawner: Spawner, claude: _Claude, tmp_path: Path, fence: _Permit
) -> None:
    claude.mode = "acceptEdits"
    seen: list[Occasion] = []

    def watch(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict()

    agent = _held(tmp_path, fence, asks=False)
    agent.hooks.on(Moment.PERMISSION_REQUEST, watch)
    claude.answers = [
        _asking(
            {"subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "ls"}}
        )
    ]
    agent.new(tmp_path)("go")
    replied = _replied(spawner.last)
    assert replied == {"behavior": "allow", "updatedInput": {"command": "ls"}}
    assert [(one.tool, one.about) for one in seen] == [("Bash", "ls")]


@pytest.mark.parametrize("fence", [_READS, _WRITES])
def test_a_hook_on_permission_request_asks_and_may_refuse(
    spawner: Spawner, claude: _Claude, tmp_path: Path, fence: _Permit
) -> None:
    claude.mode = "manual"
    seen: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="not that")

    agent = _held(tmp_path, fence)
    agent.hooks.on(Moment.PERMISSION_REQUEST, refuse)
    claude.answers = [
        _asking(
            {"subtype": "can_use_tool", "tool_name": "Bash", "input": {"command": "rm"}}
        )
    ]
    agent.new(tmp_path)("go")
    assert _flag(spawner.last.args, "--permission-mode") == "manual"
    assert ("--tools" in spawner.last.args) is (fence is _READS)
    assert _replied(spawner.last) == {"behavior": "deny", "message": "not that"}
    assert [(one.tool, one.about) for one in seen] == [("Bash", "rm")]


@pytest.mark.parametrize("fence", [_READS, _WRITES])
@pytest.mark.parametrize(("answer", "behavior"), [("blue", "allow"), (None, "deny")])
def test_a_question_for_its_user_is_put_to_whoever_is_driving(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    fence: _Permit,
    answer: str | None,
    behavior: str,
) -> None:
    asked: list[Question] = []

    def ask(question: Question) -> str | None:
        asked.append(question)
        return answer

    claude.mode = "bypassPermissions"
    agent = _held(tmp_path, fence)
    agent.ask = ask
    question = {"question": "Which?", "options": [{"label": "blue"}, {"label": "red"}]}
    claude.answers = [
        _asking(
            {
                "subtype": "can_use_tool",
                "tool_name": "AskUserQuestion",
                "input": {"questions": [question]},
            }
        )
    ]
    agent.new(tmp_path)("go")
    assert [(one.text, one.options) for one in asked] == [("Which?", ("blue", "red"))]
    replied = _replied(spawner.last)
    assert replied["behavior"] == behavior
    if answer is not None:
        assert replied["updatedInput"]["answers"] == {"Which?": "blue"}


def test_an_agent_with_no_fence_routes_nothing(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    asked: list[Question] = []

    def ask(question: Question) -> str | None:
        asked.append(question)
        return "blue"

    agent = _agent()
    agent.ask = ask
    question = {"question": "Which?", "options": [{"label": "blue"}]}
    claude.answers = [
        _asking(
            {
                "subtype": "can_use_tool",
                "tool_name": "AskUserQuestion",
                "input": {"questions": [question]},
            }
        )
    ]
    agent.new(tmp_path)("go")
    assert "--permission-prompt-tool" not in spawner.last.args
    assert asked == []


@pytest.mark.parametrize("web_search", [True, None])
def test_web_search_not_switched_off_leaves_the_web_tools_alone(
    spawner: Spawner, claude: _Claude, tmp_path: Path, web_search: bool | None
) -> None:
    _held(tmp_path, _READS, web_search=web_search).new(tmp_path)("go")
    argv = spawner.last.args
    if "--disallowedTools" in argv:
        denied = set(_flag(argv, "--disallowedTools").split(","))
        assert not {"WebSearch", "WebFetch"} & denied


def test_an_account_that_forbids_bypass_is_moved_and_remembered(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    agent = _held(tmp_path, _WRITES)
    assert not agent.declines()
    events = list(agent.new(tmp_path).stream("go"))
    assert any(
        "will not run an agent at bypassPermissions" in one.text for one in events
    )
    assert spawner.last.stdin is not None
    (moved,) = [
        one for one in spawner.last.stdin.said if one["type"] == "control_request"
    ]
    assert moved["request"] == {"subtype": "set_permission_mode", "mode": "acceptEdits"}
    assert agent.declines()
    agent.new(tmp_path)("again")
    assert _flag(spawner.last.args, "--permission-mode") == "acceptEdits"


def test_bypass_refused_as_root_is_taken_again_at_accept_edits(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    billed = spawner.script

    def script(proc: Process) -> None:
        if "--permission-mode" not in proc.args:
            billed(proc)
        elif _flag(proc.args, "--permission-mode") == "bypassPermissions":
            proc.complain(
                "--dangerously-skip-permissions cannot be used with root/sudo privileges"
            )
            proc.exit(1)

    spawner.script = script
    claude.mode = "acceptEdits"
    events = list(_held(tmp_path, _READS).new(tmp_path).stream("go"))
    assert events[-1].text == "done"
    assert [_flag(one.args, "--permission-mode") for one in spawner.started] == [
        "bypassPermissions",
        "acceptEdits",
    ]


def _forbid(where: Path, settings: dict[str, Any]) -> None:
    """Writes managed settings, as JSON or as the plist an MDM profile installs."""
    where.parent.mkdir(parents=True, exist_ok=True)
    if where.suffix == ".plist":
        where.write_bytes(plistlib.dumps(settings))
    else:
        where.write_text(json.dumps(settings))


_NO_BYPASS = {"permissions": {"disableBypassPermissionsMode": "disable"}}


@pytest.mark.parametrize(
    "where",
    [
        "managed/managed-settings.json",
        "managed/managed-settings.d/20-security.json",
        "device.plist",
        "home/remote-settings.json",
    ],
)
def test_bypass_forbidden_by_managed_settings_is_never_launched(
    spawner: Spawner, claude: _Claude, tmp_path: Path, where: str
) -> None:
    _forbid(tmp_path / where, _NO_BYPASS)
    claude.mode = "acceptEdits"
    agent = _held(tmp_path, _WRITES)
    events = list(agent.new(tmp_path).stream("go"))
    said = [one.text for one in events if one.kind == "notice"]
    assert len(said) == 1
    assert "disableBypassPermissionsMode" in said[0]
    assert str(tmp_path / where) in said[0]
    assert [_flag(one.args, "--permission-mode") for one in spawner.started] == [
        "acceptEdits"
    ]
    assert spawner.last.stdin is not None
    assert not [one for one in spawner.last.stdin.said if one["type"] != "user"]
    events = list(agent.new(tmp_path).stream("again"))
    assert not [one for one in events if one.kind == "notice"]
    assert _flag(spawner.last.args, "--permission-mode") == "acceptEdits"


def test_a_permission_request_hook_runs_at_manual_whatever_the_policy(
    spawner: Spawner, claude: _Claude, managed: Path, tmp_path: Path
) -> None:
    _forbid(managed / "managed-settings.json", _NO_BYPASS)
    claude.mode = "manual"
    agent = _held(tmp_path, _WRITES)
    agent.hooks.on(Moment.PERMISSION_REQUEST, lambda occasion: Verdict())
    agent.new(tmp_path)("go")
    assert _flag(spawner.last.args, "--permission-mode") == "manual"


def test_a_setting_that_forbids_nothing_here_changes_nothing(
    spawner: Spawner, claude: _Claude, managed: Path, tmp_path: Path
) -> None:
    _forbid(managed / "managed-settings.json", {"model": "opus"})
    _forbid(managed / "managed-settings.d/.hidden.json", _NO_BYPASS)
    _forbid(managed / "managed-settings.d/notes.txt", _NO_BYPASS)
    claude.mode = "bypassPermissions"
    _held(tmp_path, _WRITES).new(tmp_path)("go")
    assert _flag(spawner.last.args, "--permission-mode") == "bypassPermissions"


@pytest.mark.parametrize(
    "policy",
    [
        {"allowManagedHooksOnly": True},
        {"disableAllHooks": True},
        {"strictPluginOnlyCustomization": ["hooks"]},
    ],
)
def test_a_gate_the_policy_drops_from_settings_is_served_over_the_stream(
    spawner: Spawner,
    claude: _Claude,
    managed: Path,
    tmp_path: Path,
    policy: dict[str, Any],
) -> None:
    _forbid(managed / "managed-settings.json", policy)
    claude.mode = "bypassPermissions"
    seen: list[Occasion] = []

    def refuse(occasion: Occasion) -> Verdict:
        seen.append(occasion)
        return Verdict(refused=True, because="not that")

    agent = _held(tmp_path, _WRITES)
    agent.hooks.on(Moment.PRE_TOOL_USE, refuse)
    called = {
        "subtype": "hook_callback",
        "callback_id": "hmz-gate",
        "input": {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "rm"},
        },
    }
    use = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "rm"}}
    claude.answers = [
        _says(
            {"type": "control_request", "request_id": "r1", "request": called},
            _assistant(use),
        )
    ]
    agent.new(tmp_path)("go")
    assert "hooks" not in json.loads(_flag(spawner.last.args, "--settings"))
    assert spawner.last.stdin is not None
    first = spawner.last.stdin.said[0]
    assert first["request"]["subtype"] == "initialize"
    assert first["request"]["hooks"] == {
        "PreToolUse": [
            {
                "matcher": None,
                "hookCallbackIds": ["hmz-gate"],
                "timeout": WAITING,
                "onFailure": "block",
            }
        ]
    }
    assert _replied(spawner.last) == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "not that",
        }
    }
    # Once, from the callback: the tool the stream then announces is not fired again.
    assert [(one.tool, one.about) for one in seen] == [("Bash", "rm")]


def test_a_turn_run_in_a_mirror_is_refused_a_gate(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    """Refused before Claude starts, saying what to do instead."""
    agent, mirrored = _shadowed(tmp_path)
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda occasion: Verdict())
    with pytest.raises(Unserved, match="cannot gate this turn") as refused:
        agent.new(mirrored)("go")
    assert str(refused.value) == UNTABLED
    assert spawner.started == []


def test_a_turn_run_by_the_claude_of_the_machine_its_work_is_on_is_refused_a_gate(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    """Refused before Claude starts too: it runs under that machine's settings, unread here."""
    agent, works = _shadowed(tmp_path, "there")
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda occasion: Verdict())
    with pytest.raises(Unserved, match="its Claude Code runs on another machine"):
        agent.new(works)("go")
    assert spawner.started == []


def test_with_no_policy_the_gate_is_a_table_and_nothing_is_registered(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    claude.mode = "bypassPermissions"
    agent = _held(tmp_path, _WRITES)
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda occasion: Verdict())
    agent.new(tmp_path)("go")
    # In force for the whole run, and blocking where it cannot answer: on the command, where
    # a settings table takes that, not on the matcher.
    assert json.loads(_flag(spawner.last.args, "--settings")) == {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "hook --stdio",
                            "timeout": WAITING,
                            "onFailure": "block",
                        }
                    ],
                }
            ]
        },
        "disableAllHooks": False,
    }
    assert spawner.last.stdin is not None
    assert not [one for one in spawner.last.stdin.said if one["type"] != "user"]


@pytest.mark.parametrize(
    ("gated", "policy", "refused"),
    [
        (True, {}, True),
        (False, {}, False),
        # Served over the stream, which says nothing of the switch.
        (True, {"disableAllHooks": True}, False),
    ],
)
def test_a_table_is_refused_where_the_account_switches_every_hook_off(
    spawner: Spawner,
    claude: _Claude,
    managed: Path,
    tmp_path: Path,
    gated: bool,
    policy: dict[str, Any],
    refused: bool,
) -> None:
    """Refused before Claude starts, rather than switching the user's own hooks back on."""
    theirs = tmp_path / "home" / "settings.json"
    _forbid(theirs, {"disableAllHooks": True})
    _forbid(managed / "managed-settings.json", policy)
    claude.mode = "bypassPermissions"
    agent = _held(tmp_path, _WRITES)
    if gated:
        agent.hooks.on(Moment.PRE_TOOL_USE, lambda occasion: Verdict())
    if refused:
        with pytest.raises(Unserved, match="disableAllHooks") as said:
            agent.new(tmp_path)("go")
        assert str(theirs) in str(said.value)
        assert spawner.started == []
    else:
        assert agent.new(tmp_path)("go") == "done"
        settings = json.loads(_flag(spawner.last.args, "--settings"))
        assert "disableAllHooks" not in settings


@pytest.mark.parametrize("off", ["inherited", "account"])
def test_the_switch_is_read_in_the_home_the_account_runs_claude_in(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    off: str,
) -> None:
    """An account with a `HOME` of its own runs Claude under it, whatever this process's is."""
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    homes = {"inherited": tmp_path / "inherited", "account": tmp_path / "account"}
    monkeypatch.setenv("HOME", str(homes["inherited"]))
    theirs = homes[off] / ".claude" / "settings.json"
    _forbid(theirs, {"disableAllHooks": True})
    claude.mode = "bypassPermissions"
    agent = _held(tmp_path, _WRITES)
    monkeypatch.setattr(agent, "environment", lambda: {"HOME": str(homes["account"])})
    agent.hooks.on(Moment.PRE_TOOL_USE, lambda occasion: Verdict())
    if off == "account":
        with pytest.raises(Unserved, match=re.escape(str(theirs))):
            agent.new(tmp_path)("go")
        assert spawner.started == []
    else:
        assert agent.new(tmp_path)("go") == "done"
        assert json.loads(_flag(spawner.last.args, "--settings"))["hooks"]


@pytest.mark.parametrize("where", ["managed-settings.json", "managed-mcp.json"])
def test_callbacks_the_policy_drops_are_refused_before_anything_starts(
    spawner: Spawner,
    claude: _Claude,
    managed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    where: str,
) -> None:
    _forbid(managed / where, {"disableSideloadFlags": True, "mcpServers": {}})
    agent = _held(tmp_path, _WRITES)
    monkeypatch.setattr(agent.toolbox, "names", lambda: ("answer",))
    with pytest.raises(Unserved, match=re.escape(str(managed / where))):
        agent.new(tmp_path)("go")
    assert spawner.started == []


@pytest.mark.parametrize(("fence", "refused"), [(None, True), (_WRITES, False)])
def test_allow_rules_the_policy_drops_are_refused_only_where_they_are_the_grant(
    spawner: Spawner,
    claude: _Claude,
    managed: Path,
    tmp_path: Path,
    fence: _Permit | None,
    refused: bool,
) -> None:
    _forbid(
        managed / "managed-settings.json", {"allowManagedPermissionRulesOnly": True}
    )
    agent = _held(tmp_path, fence, allowed_tools=("Read",))
    if refused:
        with pytest.raises(Unserved, match="allowManagedPermissionRulesOnly"):
            agent.new(tmp_path)("go")
        assert spawner.started == []
    else:
        agent.new(tmp_path)("go")
        assert len(spawner.started) == 1


def test_a_word_put_in_mid_turn_is_heard_and_answered_with_the_turn(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    def steered(proc: Process, said: Any) -> None:
        if said.get("type") == "user" and _text(said) == "also this":
            proc.say(
                {
                    "type": "command_lifecycle",
                    "state": "started",
                    "command_uuid": said["uuid"],
                },
                _result("both done"),
            )

    def working(proc: Process, session: str) -> None:
        del session
        proc.say(_assistant({"type": "text", "text": "working"}))

    claude.answers = [working]
    heard = spawner.heard
    assert heard is not None

    def either(proc: Process, line: str) -> None:
        heard(proc, line)
        steered(proc, json.loads(line))

    spawner.heard = either
    session = _agent().new(tmp_path)
    events: list[Event] = []
    for event in session.stream("go"):
        events.append(event)
        if event.kind == "text":
            session.interject("also this")
    assert [(one.kind, one.text) for one in events] == [
        ("text", "working"),
        ("took", "also this"),
        ("result", "both done"),
    ]


def test_interjecting_with_nothing_running_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="no turn is running"):
        _agent().new(tmp_path).interject("hello")


def test_close_ends_the_process(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    session("go")
    session.close()
    assert spawner.last.stdin is not None
    assert spawner.last.stdin.closed


def test_reconfiguring_starts_a_process_at_the_new_settings(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    agent = _agent()
    session = agent.new(tmp_path)
    session("one")
    agent.reconfigure(replace(agent.config, web_search=False))
    session("two")
    assert len(spawner.started) == 2
    assert "WebSearch" in _flag(spawner.last.args, "--disallowedTools")


# -- a conversation kept elsewhere, carried on -----------------------------------------


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claude's own home, which is where its sessions are kept by an agent no run keeps."""
    at = tmp_path / "home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(at))
    setting(KEEPING, value=False)
    return at


def _transcript(kept: Path, cwd: Path) -> Path:
    """Where Claude keeps conversation `told` had in `cwd`, under `kept`."""
    return kept / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(cwd)) / "told.jsonl"


def _kept(at: Path, cwd: Path, said: str) -> Path:
    """A copy of conversation `told`, had in `cwd`, as Claude lays out its home."""
    transcript = _transcript(at, cwd)
    transcript.parent.mkdir(parents=True)
    transcript.write_text(said)
    return at


def test_a_recalled_conversation_is_forked_as_carried_on_in_another_directory(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    """From the copy brought in, and never from one an earlier fork left there."""
    had, there = tmp_path / "had", tmp_path / "there"
    there.mkdir()
    snapshot = _kept(tmp_path / "snapshot", had, "the word is papaya\n")
    _kept(home, there, "an older copy\n")

    _agent().recall("told", snapshot, there).fork()("what was the word?")

    argv = spawner.last.args
    assert (_flag(argv, "--resume"), "--fork-session" in argv) == ("told", True)
    assert spawner.last.cwd == str(there)
    assert _transcript(home, had).read_text() == "the word is papaya\n"
    assert _transcript(home, there).read_text() == "the word is papaya\n"
    assert _transcript(snapshot, had).read_text() == "the word is papaya\n"


@pytest.mark.parametrize("fence", [None, "workspace-write"])
def test_sessions_kept_through_a_link_are_carried_where_the_permission_reaches_them(
    spawner: Spawner,
    claude: _Claude,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fence: str | None,
) -> None:
    """A `projects` the user keeps on another disk, as a session is forked elsewhere."""
    del claude
    # Every fence writes `/dev/shm`, which the directory of a test may be in.
    monkeypatch.setattr("hmz.coganchor.fence.DEVICES", ())
    had, there, disk = (tmp_path / one for one in ("had", "there", "disk"))
    for one in (there, disk, home):
        one.mkdir()
    (home / "projects").symlink_to(disk)
    rules = (("/", "read"), (str(had), "write"), (str(there), "write"))
    agent = _held(tmp_path, _FREE if fence is None else _Permit(rules))
    session = agent.new(had)
    session("the word is papaya")
    written = _transcript(home, had).with_name(f"{session.id}.jsonl")
    carried = _transcript(home, there).with_name(written.name)
    for one in (written, carried):
        one.parent.mkdir()
    written.write_text("the word is papaya\n")

    if fence is None:
        session.fork(cwd=there)("what was the word?")
        assert carried.read_text() == "the word is papaya\n"
    else:
        with pytest.raises(PermissionError, match="may not write"):
            session.fork(cwd=there)("what was the word?")
        assert not carried.exists()
    assert len(spawner.started) == (2 if fence is None else 1)


def test_a_second_copy_of_a_conversation_is_refused_where_the_first_was_brought_in(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    had, there = tmp_path / "had", tmp_path / "there"
    there.mkdir()
    early = _kept(tmp_path / "early", had, "one\n")
    late = _kept(tmp_path / "late", had, "one\ntwo\n")
    agent = _agent()
    agent.recall("told", early, there).fork()("go on")

    with pytest.raises(RuntimeError, match="another copy of conversation told"):
        agent.recall("told", late, there).fork()("go on")

    assert len(spawner.started) == 1
    assert _transcript(home, had).read_text() == "one\n"
    assert _transcript(home, there).read_text() == "one\n"


def test_a_fork_counts_its_own_turn_and_none_of_its_parents(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    """Its process goes on from the totals Claude restores from the parent's transcript."""
    session = _agent().new(tmp_path)
    one = {"claude-x": {"inputTokens": 10, "outputTokens": 5}}
    on = {"claude-x": {"inputTokens": 30, "outputTokens": 12}}
    claude.answers = [
        _says(_result("one", modelUsage=one)),
        _says(_result(modelUsage=on)),
    ]
    session("one")
    written = _transcript(home, tmp_path).with_name(f"{session.id}.jsonl")
    written.parent.mkdir(parents=True)
    written.write_text(json.dumps({"type": "cost-state", "modelUsage": one}) + "\n")

    child = session.fork()
    child("two")

    assert (child.spent().input, child.spent().output) == (20, 7)


def test_a_session_started_again_goes_on_from_its_own_transcript(
    spawner: Spawner,
    claude: _Claude,
    home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not from a copy a fork carried elsewhere, whichever the file system lists first."""
    agent = _agent()
    session = agent.new(tmp_path)
    claude.answers = [
        _says(_result("one", modelUsage={"claude-x": _totals(10)})),
        _says(_result("two", modelUsage={"claude-x": _totals(12, inputs=20)})),
    ]
    session("one")
    name = f"{session.id}.jsonl"
    own, stale = (
        _transcript(home, tmp_path).with_name(name),
        home / "projects" / "-x" / name,
    )
    for at, out in ((own, 10), (stale, 5)):
        at.parent.mkdir(parents=True)
        cost = {"type": "cost-state", "modelUsage": {"claude-x": _totals(out)}}
        at.write_text(json.dumps(cost) + "\n")
    paths = type(tmp_path)
    listed = paths.glob

    def glob(at: Path, *said: Any, **how: Any) -> Any:
        return iter(sorted(listed(at, *said, **how), key=stale.__ne__))

    monkeypatch.setattr(paths, "glob", glob)
    agent.reconfigure(replace(agent.config, web_search=False))

    said = list(session.stream("two"))

    assert len(spawner.started) == 2
    assert said[-1].tokens == {"claude-x": 12}


def _totals(output: int, *, inputs: int = 10) -> dict[str, int]:
    return {"inputTokens": inputs, "outputTokens": output}


def _shadowed(
    tmp_path: Path, where: str = "here", desk: str = "desk", **given: Any
) -> tuple[ClaudeCodeAgent, Path]:
    """An agent whose work is on another machine, at `/far/desk` as that machine names it.

    Its Claude runs here, in this machine's mirror of the far workspace under `tmp_path` --
    unless it is that machine's own (`there`), or one on a third (`apart`).

    Returns:
      The agent, and the directory its Claude works in.
    """
    mirror = tmp_path / "mirror" / desk
    mirror.mkdir(parents=True, exist_ok=True)
    works = mirror if where == "here" else type(tmp_path)("/far", desk)
    agent = _agent(**given)
    agent.owned = Scripted(tmp_path, tmp_path / "home").session(
        works, afar=True, where=where
    )
    return agent, works


def test_a_recalled_conversation_is_carried_into_the_mirror_claude_runs_in_here(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    """Where Claude, run here for work on another machine, looks: the mirror of where it works.

    From the copy brought in -- the longest, where it has more than one -- and never from one
    an earlier fork left there, nor into the far path, where no Claude here looks.
    """
    agent, mirrored = _shadowed(tmp_path)
    snapshot = _kept(tmp_path / "snapshot", tmp_path / "mirror" / "had", "the word\n")
    _kept(snapshot, tmp_path / "mirror" / "before", "the word is papaya\n")
    _kept(home, mirrored, "an older copy\n")

    agent.recall("told", snapshot, mirrored).fork()("what was the word?")

    argv = spawner.last.args
    assert (_flag(argv, "--resume"), "--fork-session" in argv) == ("told", True)
    assert _transcript(home, mirrored).read_text() == "the word is papaya\n"
    assert not list(home.glob("projects/-far*"))


def test_a_conversation_already_where_claude_runs_is_not_written_again(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    agent, mirrored = _shadowed(tmp_path)
    snapshot = _kept(tmp_path / "snapshot", tmp_path / "mirror" / "had", "one\n")
    agent.recall("told", snapshot, mirrored).fork()("go on")
    copy = _transcript(home, mirrored)
    first = copy.stat().st_ino

    agent.recall("told", snapshot, mirrored).fork()("go on again")

    assert len(spawner.started) == 2
    assert copy.stat().st_ino == first, "the same file, left as it was"
    assert copy.read_text() == "one\n"


def test_a_live_conversation_is_forked_from_the_mirror_it_was_had_in(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    """Its own transcript is the mirror's, not a copy left under the far path's name."""
    agent, mirrored = _shadowed(tmp_path)
    session = agent.new(mirrored)
    session("the word is papaya")
    name = f"{session.id}.jsonl"
    had = _transcript(home, mirrored).with_name(name)
    had.parent.mkdir(parents=True)
    had.write_text("the word is papaya\n")
    stale = home / "projects" / "-far-desk" / name
    stale.parent.mkdir(parents=True)
    stale.write_text("stale\n")

    other, elsewhere = _shadowed(tmp_path, desk="other")
    session.fork(into=other, cwd=elsewhere)("what was the word?")

    moved = _transcript(home, elsewhere).with_name(name)
    assert moved.read_text() == "the word is papaya\n"
    assert not (home / "projects" / "-far-other").exists()


@pytest.mark.parametrize("where", ["there", "apart"])
@pytest.mark.parametrize("enabled", [False, True])
def test_the_version_probe_runs_where_claude_runs(
    spawner: Spawner,
    claude: _Claude,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    where: str,
    enabled: bool,
) -> None:
    probes: list[Launch] = []

    def probe(argv: Launch, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if list(argv)[-3:] == ["auth", "status", "--json"]:
            # How the process is billed, asked through the same launch: no version probe.
            return subprocess.CompletedProcess(argv, 0, json.dumps(claude.auth))
        probes.append(argv)
        assert kwargs["cwd"] == "/far/desk"
        assert kwargs["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "0"
        return subprocess.CompletedProcess(argv, 0, "2.1.339 (Claude Code)")

    switch = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"
    if enabled:
        monkeypatch.setenv(switch, "0")
    else:
        monkeypatch.delenv(switch, raising=False)
    # Every command the session runs to its end: the version probe, and how it is billed.
    monkeypatch.setattr(claude_launch, "run", probe)
    monkeypatch.setattr(claude_accounting, "run", probe)
    agent, works = _shadowed(tmp_path, where)
    agent.new(works)("go")
    (started,) = spawner.started
    assert started.environ[switch] == ("0" if enabled else "1")
    if not enabled:
        assert probes == []
        return
    (checked,) = probes
    assert checked == ["claude", "--version"]
    # By the owner of the session, which is who knows where its Claude runs.
    assert agent.owned is not None
    assert checked.owned is not None
    assert (checked.owned.owner, checked.owned.session) == (
        agent.owned.owner,
        agent.owned.session,
    )
    assert started.cwd == "/far/desk"


@pytest.mark.parametrize("where", ["there", "apart"])
def test_a_conversation_is_not_carried_for_a_claude_run_on_another_machine(
    spawner: Spawner,
    claude: _Claude,
    home: Path,
    tmp_path: Path,
    where: str,
) -> None:
    agent, mirrored = _shadowed(tmp_path, where)
    snapshot = _kept(tmp_path / "snapshot", tmp_path / "far" / "had", "one\n")

    with pytest.raises(NotImplementedError, match="on another machine"):
        agent.recall("told", snapshot, mirrored).fork()("go on")
    assert spawner.started == []


def _natively(session: ClaudeCodeSession, line: str) -> str:
    """Takes a turn of `line` as a person's native input, answering with its result."""
    (answer,) = [
        one.text for one in session.stream(line, native=True) if one.kind == "result"
    ]
    return answer


def _users(proc: Process) -> list[str]:
    """The user messages written to a process, in order."""
    assert proc.stdin is not None
    return [_text(one) for one in proc.stdin.said if one.get("type") == "user"]


def _controls(proc: Process) -> list[dict[str, Any]]:
    """The control requests written to a process, in order."""
    assert proc.stdin is not None
    return [
        one["request"]
        for one in proc.stdin.said
        if one.get("type") == "control_request"
    ]


def test_the_catalog_is_what_init_listed_less_what_hmz_keeps(
    claude: _Claude, tmp_path: Path
) -> None:
    claude.commands = [
        "compact",
        "context",
        "clear",
        "resume",
        "model",
        "effort",
        "config",
        "mcp",
        "__remote-workflow",
        "code-review",
    ]
    claude.skills = ["code-review", "anthropic-skills:pdf"]
    session = _agent().new(tmp_path)
    # Before its init, what it passes under `/` is not known: a chat passes such a line as
    # text. What is called and what is refused is, and is listed from the start.
    before = session.natives()
    assert {(one.sigil, one.how) for one in before if one.sigil != "/"} == {
        ("!", "emulate"),
        ("@", "pass"),
    }
    slashed = {one.name: one.how for one in before if one.sigil == "/"}
    assert "pass" not in slashed.values()
    assert {name for name, how in slashed.items() if how == "call"} == {
        "model",
        "effort",
    }
    assert {"config", "mcp", "agents", "login", "permissions", "doctor"} <= {
        name for name, how in slashed.items() if how == "refuse"
    }
    session("one")
    natives = session.natives()
    passed = {
        one.name: one for one in natives if one.how == "pass" and one.sigil == "/"
    }
    assert list(passed) == ["compact", "context", "code-review", "anthropic-skills:pdf"]
    assert passed["code-review"].about == "a skill"
    assert passed["compact"].about == "a Claude Code command"
    assert {one.name for one in natives if one.how == "call"} == {"model", "effort"}
    refused = {one.name: one.about for one in natives if one.how == "refuse"}
    assert {"config", "mcp", "agents", "login", "permissions", "doctor"} <= set(refused)
    assert set(refused.values()) == {
        "served only by Claude Code's own interactive interface"
    }
    assert {(one.sigil, one.how) for one in natives if one.sigil in "!@"} == {
        ("!", "emulate"),
        ("@", "pass"),
    }
    named = [one.name for one in natives if one.sigil == "/"]
    assert len(named) == len(set(named))
    for kept in ("clear", "resume", "__remote-workflow"):
        assert kept not in named


@pytest.mark.parametrize(
    "line", ["/compact keep the tests", "@notes.txt what is in it?", "/code-review"]
)
def test_a_native_line_claude_expands_goes_into_the_message_unchanged(
    spawner: Spawner, claude: _Claude, tmp_path: Path, line: str
) -> None:
    del claude
    session = _agent().new(tmp_path)
    assert _natively(session, line) == "done"
    assert _users(spawner.last) == [line]


def test_a_native_model_moves_the_conversation_without_a_turn(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    session("one")
    said = _natively(session, "/model sonnet")
    assert said == "Set model to sonnet (claude-sonnet-9)"
    assert agent.config.model == "sonnet"
    session("two")
    (proc,) = spawner.started  # moved over the control protocol, not by a restart
    assert _controls(proc) == [{"subtype": "set_model", "model": "sonnet"}]
    assert _users(proc) == ["one", "two"]


def test_a_native_model_before_any_turn_is_the_model_the_first_turn_starts_on(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    assert _natively(session, "/model claude-y") == "Set model to claude-y"
    # A line of its own is all there is of it, and nothing is started for that.
    said = session.stream("/effort low", native=True)
    assert [(one.kind, one.text) for one in said] == [("result", "Set effort to low")]
    assert spawner.started == []
    session("one")
    (proc,) = spawner.started
    assert _flag(proc.args, "--model") == "claude-y"
    assert _flag(proc.args, "--effort") == "low"
    assert _users(proc) == ["one"]
    assert _controls(proc) == []
    assert agent.config.model == "claude-y"


def test_a_model_moved_by_hand_starts_the_next_turn_on_it(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    session("one")
    agent.reconfigure(replace(agent.config, model="claude-y"))
    session("two")
    first, second = spawner.started
    assert _flag(first.args, "--model") == "claude-x"
    assert _flag(second.args, "--model") == "claude-y"
    assert _flag(second.args, "--resume") == session.id


#: Every choice of model Claude Code makes beside `--model` that a gateway agent's turn points
#: at its own, as the turn's settings say them.
_CHOICES = (
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)


def _told(proc: Process) -> dict[str, str]:
    """What the turn's own settings set in Claude's environment."""
    return json.loads(_flag(proc.args, "--settings")).get("env", {})


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turns sent to an endpoint of somebody's own, with no choice of model said about them."""
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.example")
    for name in (
        *_CHOICES,
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE",
        "ANTHROPIC_DEFAULT_FABLE_MODEL",
        "ANTHROPIC_MODEL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
    ):
        monkeypatch.delenv(name, raising=False)


def test_a_gateway_agent_on_another_vendors_model_makes_every_choice_of_model_its_own(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    claude.model = "deepseek-v4-pro"
    _agent(model="deepseek-v4-pro").new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc) == {
        **dict.fromkeys(_CHOICES, "deepseek-v4-pro"),
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
    }
    # Not Fable's: a main model whose id `fable` stands for is told it is Claude Fable.
    assert "ANTHROPIC_DEFAULT_FABLE_MODEL" not in _told(proc)


def test_what_the_turns_environment_says_of_a_choice_of_model_stands(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claude.model = "deepseek-v4-pro"
    agent = _agent(model="deepseek-v4-pro")
    monkeypatch.setattr(
        agent,
        "environment",
        lambda: {
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-v4-flash",
            "CLAUDE_CODE_SUBAGENT_MODEL": "deepseek-v4-flash",
        },
    )
    agent.new(tmp_path)("go")
    (proc,) = spawner.started
    # Said in the settings too, where the person's own cannot move them from under the rest;
    # the small requests go where the account sent the Haiku family.
    assert _told(proc) == {
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "deepseek-v4-pro",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "deepseek-v4-pro",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-v4-flash",
        "ANTHROPIC_SMALL_FAST_MODEL": "deepseek-v4-flash",
        "CLAUDE_CODE_SUBAGENT_MODEL": "deepseek-v4-flash",
    }


@pytest.mark.parametrize(
    "model",
    [
        "claude-opus-5-5",
        "us.anthropic.claude-opus-5-5-v1:0",
        "anthropic/claude-sonnet-5",
        "claude-3-5-sonnet-20241022",
        "sonnet",
        "sonnet[1M]",
        "fable",
        "",
    ],
)
def test_a_gateway_agent_on_a_model_of_anthropics_is_left_to_claudes_own_choices(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path, model: str
) -> None:
    del claude
    _agent(model=model).new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc) == {}


@pytest.mark.parametrize(
    "model",
    [
        "my-claude-gateway/deepseek-v4-pro",
        # A router's path is not the model, whatever it is called.
        "hosting/claude-sonnet-gateway/deepseek-v4-pro",
    ],
)
def test_a_name_with_claude_in_it_is_no_model_of_anthropics(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path, model: str
) -> None:
    del claude
    _agent(model=model).new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc)["CLAUDE_CODE_SUBAGENT_MODEL"] == model


@pytest.mark.parametrize("where", ["there", "apart"])
def test_a_claude_started_in_another_machines_environment_is_pointed_by_nothing_here(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    where: str,
) -> None:
    """Which may choose models of its own, and settings said here would outrank them."""
    claude.model = "deepseek-v4-pro"
    agent, works = _shadowed(tmp_path, where, model="deepseek-v4-pro")
    agent.new(works)("go")
    (proc,) = spawner.started
    assert _told(proc) == {}


@pytest.mark.parametrize("subagents", ["sonnet", "sonnet[1m]"])
def test_an_account_that_names_its_subagents_by_a_family_keeps_that_family(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    subagents: str,
) -> None:
    claude.model = "deepseek-v4-pro"
    agent = _agent(model="deepseek-v4-pro")
    monkeypatch.setattr(
        agent,
        "environment",
        lambda: {
            "CLAUDE_CODE_SUBAGENT_MODEL": subagents,
            "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
        },
    )
    agent.new(tmp_path)("go")
    (proc,) = spawner.started
    # Sonnet as Claude Code makes it, for its subagents, and the rest the agent's.
    assert _told(proc) == {
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "deepseek-v4-pro",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-v4-pro",
        "ANTHROPIC_SMALL_FAST_MODEL": "deepseek-v4-pro",
        "CLAUDE_CODE_SUBAGENT_MODEL": subagents,
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
    }


def test_a_cloud_switched_off_is_no_cloud(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del claude
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "0")
    _agent(model="deepseek-v4-pro").new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc)["CLAUDE_CODE_SUBAGENT_MODEL"] == "deepseek-v4-pro"


def test_opusplan_is_a_choice_of_two_models_left_standing(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del claude
    monkeypatch.setenv("ANTHROPIC_DEFAULT_OPUS_MODEL", "deepseek-v4-pro")
    _agent(model="opusplan").new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc) == {}


@pytest.mark.parametrize(
    "routed",
    [
        {},
        {"CLAUDE_CODE_USE_BEDROCK": "1"},
    ],
)
def test_anthropic_or_a_cloud_is_left_to_claudes_own_choices(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    routed: dict[str, str],
) -> None:
    del claude
    if not routed:
        monkeypatch.delenv("ANTHROPIC_BASE_URL")
    for name, value in routed.items():
        monkeypatch.setenv(name, value)
    model = "arn:aws:bedrock:us-east-1:1:application-inference-profile/opus-prod"
    _agent(model=model).new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc) == {}


@pytest.mark.parametrize(
    ("model", "set_"),
    [
        ("sonnet", {"ANTHROPIC_DEFAULT_SONNET_MODEL": "deepseek-v4-pro"}),
        ("", {"ANTHROPIC_MODEL": "deepseek-v4-pro"}),
        (
            "",
            {
                "ANTHROPIC_MODEL": "opus",
                "ANTHROPIC_DEFAULT_OPUS_MODEL": "deepseek-v4-pro",
            },
        ),
        ("fable", {"ANTHROPIC_DEFAULT_FABLE_MODEL": "deepseek-v4-pro"}),
    ],
)
def test_the_model_the_turns_environment_makes_of_the_agents_is_what_is_held_to(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    set_: dict[str, str],
) -> None:
    del claude
    for name, value in set_.items():
        monkeypatch.setenv(name, value)
    _agent(model=model).new(tmp_path)("go")
    (proc,) = spawner.started
    assert _told(proc)["CLAUDE_CODE_SUBAGENT_MODEL"] == "deepseek-v4-pro"
    assert _told(proc)["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "deepseek-v4-pro"


def test_a_model_of_anthropics_spending_on_a_gateway_agents_turn_is_said_once(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    claude.model = "deepseek-v4-pro"

    def spent(sonnet: int) -> dict[str, Any]:
        return {
            "deepseek-v4-pro": {"inputTokens": 10 * sonnet + 10, "outputTokens": 5},
            "claude-sonnet-5-5": {"inputTokens": 10 * sonnet, "outputTokens": 5},
        }

    # What a message says wrote it is the endpoint's name for the model, and is no evidence.
    named = _assistant({"type": "text", "text": "looking"}, message="m-named")
    named["message"]["model"] = "claude-opus-5-5-20261101"
    claude.answers = [
        _says(named, _result("one", modelUsage=spent(1))),
        _says(_result("two", modelUsage=spent(2))),
    ]
    session = _agent(model="deepseek-v4-pro").new(tmp_path)
    said = [*session.stream("one"), *session.stream("two")]
    assert [one.text for one in said if one.kind == "notice"] == [
        "claude-sonnet-5-5 answered part of this turn, which runs on deepseek-v4-pro"
    ]


@pytest.mark.parametrize(
    ("subagents", "notices"),
    [
        # Chosen for them on purpose: no stray.
        ("claude-sonnet-5-5", []),
        (
            "deepseek-v4-flash",
            [
                (
                    "claude-sonnet-5-5 answered part of this turn, "
                    "which runs on deepseek-v4-pro"
                )
            ],
        ),
    ],
)
def test_a_model_chosen_for_the_subagents_is_no_stray_and_the_turns_own_is_named(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    subagents: str,
    notices: list[str],
) -> None:
    claude.model = "deepseek-v4-pro"
    agent = _agent(model="deepseek-v4-pro")
    monkeypatch.setattr(
        agent, "environment", lambda: {"CLAUDE_CODE_SUBAGENT_MODEL": subagents}
    )
    spent = {
        "deepseek-v4-pro": {"inputTokens": 10, "outputTokens": 5},
        "claude-sonnet-5-5": {"inputTokens": 10, "outputTokens": 5},
    }
    claude.answers = [_says(_result("one", modelUsage=spent))]
    said = list(agent.new(tmp_path).stream("one"))
    assert [one.text for one in said if one.kind == "notice"] == notices


def _charging(session: ClaudeCodeSession) -> list[tuple[dict[str, float], bool]]:
    """What `session`'s attempts are charged as it moves: output tokens by model, and exactness."""
    told: list[tuple[dict[str, float], bool]] = []
    session.bills(
        lambda _: (
            lambda charged, counting, _billing: told.append(
                (
                    {model: usage.output for model, usage in charged.items()},
                    counting is Counting.EXACT,
                )
            )
        )
    )
    return told


def _labelled(model: str, output: int = 5) -> tuple[dict[str, Any], ...]:
    """A request an endpoint says `model` wrote, of `output` tokens: opened, said, closed."""
    message = _assistant({"type": "text", "text": "x"}, output_tokens=output)
    message["message"]["model"] = model
    return (
        {
            "type": "stream_event",
            "event": {"type": "message_start", "message": {"id": "m1", "model": model}},
        },
        message,
        {
            "type": "stream_event",
            "event": {"type": "message_delta", "usage": {"output_tokens": output}},
        },
    )


def test_a_gateway_agents_request_counts_live_at_the_model_it_was_asked_of(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    claude.model = "deepseek-v4-pro"
    used = {"deepseek-v4-pro": {"outputTokens": 5}}
    # What a message says wrote it is the endpoint's own name for the model.
    claude.answers = [
        _says(*_labelled("DeepSeek V4 Pro"), _result("x", modelUsage=used))
    ]
    session = _agent(model="deepseek-v4-pro").new(tmp_path)
    told = _charging(session)

    list(session.stream("go"))

    # At the model every choice of the turn was pointed at, from the first report on, and
    # what its total says: accounted, since a gateway's prices are its own.
    assert {model for charged, _ in told for model in charged} == {"deepseek-v4-pro"}
    assert told[-1] == ({"deepseek-v4-pro": 5.0}, False)


def test_a_gateway_request_of_a_turn_pointed_at_two_models_is_counted_at_none(
    spawner: Spawner,
    claude: _Claude,
    gateway: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claude.model = "deepseek-v4-pro"
    agent = _agent(model="deepseek-v4-pro")
    monkeypatch.setattr(
        agent,
        "environment",
        lambda: {"ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-v4-flash"},
    )
    used = {"deepseek-v4-pro": {"outputTokens": 5}}
    claude.answers = [_says(*_labelled("DeepSeek V4"), _result("x", modelUsage=used))]
    session = agent.new(tmp_path)
    told = _charging(session)

    list(session.stream("go"))

    # Which of the two it was asked of, its message cannot say: counted at no model, never
    # at the endpoint's name for it, and not exactly from its first report on; the totals
    # then say what each model spent.
    assert all(not exact for _, exact in told)
    assert told[-1][0] == {"deepseek-v4-pro": 5.0}


def test_moving_a_gateway_agent_to_another_model_by_hand_starts_claude_at_it(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    claude.model = "deepseek-v4-pro"
    claude.models["glm-5.4"] = "glm-5.4"
    agent = _agent(model="deepseek-v4-pro")
    session = agent.new(tmp_path)
    session("one")
    assert _natively(session, "/model glm-5.4") == "Set model to glm-5.4"
    session("two")
    first, second = spawner.started
    # Checked over the control protocol, and then started at: what `glm-5.4` would run its
    # subagents on is read as Claude starts, so the next turn starts one at it.
    assert "set_model" in [one["subtype"] for one in _controls(first)]
    assert _told(first)["CLAUDE_CODE_SUBAGENT_MODEL"] == "deepseek-v4-pro"
    assert _told(second)["CLAUDE_CODE_SUBAGENT_MODEL"] == "glm-5.4"
    assert _flag(second.args, "--resume") == session.id


def test_a_gateway_agent_moved_by_hand_counts_its_conversation_once(
    spawner: Spawner, claude: _Claude, gateway: None, home: Path, tmp_path: Path
) -> None:
    """The process started at the new model goes on from what Claude restores as it resumes."""
    claude.model = "deepseek-v4-pro"
    claude.models["glm-5.4"] = "glm-5.4"
    session = _agent(model="deepseek-v4-pro").new(tmp_path)
    one = {"deepseek-v4-pro": {"inputTokens": 10, "outputTokens": 5}}
    claude.answers = [
        _says(_result("one", modelUsage=one)),
        # Resumed, Claude states the conversation's totals from what it restored.
        _says(
            _result(
                "two",
                modelUsage=one | {"glm-5.4": {"inputTokens": 20, "outputTokens": 7}},
            )
        ),
    ]
    session("one")
    # What Claude wrote down of the conversation, with what it had cost as its process ended.
    written = _transcript(home, tmp_path).with_name(f"{session.id}.jsonl")
    written.parent.mkdir(parents=True)
    written.write_text(json.dumps({"type": "cost-state", "modelUsage": one}) + "\n")
    assert _natively(session, "/model glm-5.4") == "Set model to glm-5.4"

    said = list(session.stream("two"))

    first, second = spawner.started
    assert _told(first) != _told(second)
    assert _flag(second.args, "--resume") == session.id
    assert said[-1].tokens == {"glm-5.4": 27}
    assert (session.spent().input, session.spent().output) == (30, 12)


def test_a_second_model_moved_to_by_hand_is_checked_as_the_first_was(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    """By the process up, though the next turn starts another for the first move."""
    claude.model = "deepseek-v4-pro"
    claude.models["glm-5.4"] = "glm-5.4"
    agent = _agent(model="deepseek-v4-pro")
    session = agent.new(tmp_path)
    session("one")
    assert _natively(session, "/model glm-5.4") == "Set model to glm-5.4"
    assert _natively(session, "/model missing-typo") != "Set model to missing-typo"
    assert agent.config.model == "glm-5.4"
    session("two")
    assert _flag(spawner.last.args, "--model") == "glm-5.4"


def test_a_family_moved_to_by_hand_is_not_said_as_the_pointed_process_takes_it(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    """The process up makes `sonnet` the agent's model; the next one, started unpointed, not."""
    claude.model = "deepseek-v4-pro"
    claude.models["sonnet"] = "deepseek-v4-pro"
    session = _agent(model="deepseek-v4-pro").new(tmp_path)
    session("one")
    assert _natively(session, "/model sonnet") == "Set model to sonnet"
    session("two")
    _, second = spawner.started
    assert _flag(second.args, "--model") == "sonnet"
    assert _told(second) == {}


def test_moving_a_gateway_agent_to_a_model_the_gateway_lacks_moves_nothing(
    spawner: Spawner, claude: _Claude, gateway: None, tmp_path: Path
) -> None:
    claude.model = "deepseek-v4-pro"
    session = _agent(model="deepseek-v4-pro").new(tmp_path)
    session("one")
    said = _natively(session, "/model missing-typo")
    session("two")
    assert said != "Set model to missing-typo"
    assert len(spawner.started) == 1


def test_an_account_takes_the_shells_choices_of_model_away() -> None:
    from claude_driver.claude_profile import PROFILE

    assert {
        *_CHOICES,
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE",
        "ANTHROPIC_DEFAULT_FABLE_MODEL",
    } <= PROFILE.hushes()


def test_a_model_claude_does_not_know_is_refused_and_nothing_moves(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    session("one")
    assert _natively(session, "/model nonsense") == "Model 'nonsense' not found"
    assert _natively(session, "/model") == "Model: claude-x"
    assert agent.config.model == "claude-x"
    session("two")
    (proc,) = spawner.started
    assert _users(proc) == ["one", "two"]


def test_a_native_effort_resumes_the_conversation_at_the_new_rung(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    session("one")
    first = spawner.last
    assert _natively(session, "/effort low") == "Set effort to low"
    assert agent.config.effort == "low"
    assert _natively(session, "/effort") == "Effort: low"
    session("two")
    second = spawner.last
    assert second is not first
    assert _users(first) == ["one"]
    assert _flag(second.args, "--effort") == "low"
    assert _flag(second.args, "--resume") == session.id


def test_a_native_effort_outranks_a_rung_a_flow_set_on_the_agent(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent(effort="high")
    agent.effort = "low"
    session = agent.new(tmp_path)
    assert _natively(session, "/effort max") == "Set effort to max"
    session("one")
    assert _flag(spawner.last.args, "--effort") == "max"


def test_a_rung_claude_has_no_word_for_is_refused(
    claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent(effort="high")
    session = agent.new(tmp_path)
    assert "warp" in _natively(session, "/effort warp")
    assert agent.config.effort == "high"


@pytest.mark.parametrize("line", ["/model sonnet", "/effort low"])
def test_a_flow_s_prompt_is_text_whatever_it_starts_with(
    spawner: Spawner, claude: _Claude, tmp_path: Path, line: str
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    assert session(line) == "done"
    assert _users(spawner.last) == [line]
    assert _controls(spawner.last) == []
    assert (agent.config.model, agent.config.effort) == ("claude-x", "")


def test_a_native_model_line_saying_more_is_passed_as_it_was(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    session = agent.new(tmp_path)
    line = "/model sonnet\nand then fix the bug"
    assert _natively(session, line) == "done"
    assert _users(spawner.last) == [line]
    assert agent.config.model == "claude-x"


class _Told(NamedTuple):
    """What one attempt's charge was last told: how well known, how paid for, and what."""

    counting: Counting
    billing: Billing
    charged: Mapping[str, Usage]


def _charged_as(session: ClaudeCodeSession) -> list[_Told]:
    """What each attempt of `session` was last told it was charged, and how."""
    told: list[_Told] = []

    def opened(agent: object) -> Callable[..., None]:
        del agent
        told.append(_Told(Counting.EXACT, Billing.METERED, {}))
        at = len(told) - 1

        def bill(
            charged: Mapping[str, Usage], counting: Counting, billing: Billing
        ) -> None:
            told[at] = _Told(counting, billing, dict(charged))

        return bill

    session.bills(opened)
    return told


def _how(told: list[_Told]) -> list[tuple[Counting, Billing]]:
    """How each attempt was last told it is known and paid for."""
    return [(one.counting, one.billing) for one in told]


def test_a_strict_cap_holds_each_process_at_what_it_was_classified_from(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    # A plan that includes its use, under strict caps that hold only what is exact: its
    # classification inputs said on the command line at their launch values, asked of
    # `auth status` under the same settings, and its turns exact and API-equivalent.
    agent = _agent()
    agent.strictness = Strictness.EXACT
    session = agent.new(tmp_path)
    session.strictly_capped = True
    told = _charged_as(session)

    assert session("hi") == "done"

    (proc,) = spawner.started
    pinned = json.loads(_flag(proc.args, "--settings"))
    assert pinned["apiKeyHelper"] == ""
    assert pinned["env"]["ANTHROPIC_API_KEY"] == ""
    assert pinned["env"]["ANTHROPIC_CUSTOM_HEADERS"] == ""
    assert pinned["env"]["ANTHROPIC_BASE_URL"] == ""
    assert pinned["env"]["CLAUDE_CODE_EXTRA_BODY"] == "{}"
    assert claude.authed
    assert all(
        _flag(asked.args, "--settings") == _flag(proc.args, "--settings")
        for asked in claude.authed
    )
    assert _how(told) == [(Counting.EXACT, Billing.SUBSCRIBED)]


def test_a_strict_cap_that_comes_on_starts_a_process_its_command_line_holds(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    agent = _agent()
    agent.strictness = Strictness.EXACT
    session = agent.new(tmp_path)
    assert session("uncapped") == "done"
    session.strictly_capped = True
    assert session("capped") == "done"

    # The process up was told nothing to hold: the capped turn runs in one that was.
    first, second = spawner.started
    assert json.loads(_flag(first.args, "--settings")) == {}
    assert "ANTHROPIC_API_KEY" in json.loads(_flag(second.args, "--settings"))["env"]
    assert _flag(second.args, "--resume") == session.id


@pytest.mark.parametrize(
    ("strictness", "refused"),
    [(Strictness.EXACT, True), (Strictness.ACCOUNTED, False)],
)
def test_a_process_its_strictness_cannot_hold_is_refused_before_anything_is_sent(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    strictness: Strictness,
    refused: bool,
) -> None:
    claude.auth["subscriptionType"] = "enterprise"
    agent = _agent()
    agent.strictness = strictness
    session = agent.new(tmp_path)
    session.strictly_capped = True
    told = _charged_as(session)

    if refused:
        with pytest.raises(
            Failed,
            match=r"cannot be counted exactly: it signs in to a claude\.ai Enterprise plan"
            r".*strict_cost_caps = \"accounted\" admits",
        ):
            session("hi")
        assert spawner.started == []
        # Nothing was sent, so nothing was charged and nothing is not known.
        assert _how(told) == [(Counting.EXACT, Billing.METERED)]
    else:
        assert session("hi") == "done"
        assert _how(told)[-1] == (Counting.ACCOUNTED, Billing.METERED)


def test_a_sign_in_moved_under_a_warm_process_ends_it_and_the_next_is_read_afresh(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    agent = _agent()
    agent.strictness = Strictness.EXACT
    session = agent.new(tmp_path)
    session.strictly_capped = True
    told = _charged_as(session)

    def moved(proc: Process, session_id: str) -> None:
        # The plan changes while the turn runs: what it spent is no longer known.
        claude.auth["subscriptionType"] = "enterprise"
        _says("done")(proc, session_id)

    claude.answers.append(moved)
    assert session("first") == "done"

    (first,) = spawner.started
    assert first.poll() is not None
    assert _how(told) == [(Counting.UNKNOWN, Billing.SUBSCRIBED)]
    # The next turn reads the process it would start afresh, and an Enterprise plan is not
    # what strict caps that take only what is exact hold: refused before anything is sent.
    with pytest.raises(Failed, match="cannot be counted exactly"):
        session("second")
    assert spawner.started == [first]


def test_a_sign_in_moved_while_a_try_fails_leaves_that_try_not_known(
    spawner: Spawner, claude: _Claude, home: Path, tmp_path: Path
) -> None:
    session = _agent(effort="high").new(tmp_path)
    told = _charged_as(session)
    one = {"claude-x": {"outputTokens": 5}}
    claude.answers = [_says(*_labelled("claude-x"), _result("one", modelUsage=one))]
    assert session("one") == "one"
    # What the failing try saved reconciles with what was counted, in a process of its own
    # that goes on from it: nothing else leaves it not known but the sign-in read again as
    # it ends.
    written = _transcript(home, tmp_path).with_name(f"{session.id}.jsonl")
    written.parent.mkdir(parents=True)
    written.write_text(json.dumps({"type": "cost-state", "modelUsage": one}) + "\n")
    session.effort = "low"

    def leaves(proc: Process, session_id: str) -> None:
        del session_id
        claude.auth["subscriptionType"] = "enterprise"
        proc.complain("the connection went away")
        proc.exit(2)

    claude.answers = [leaves]
    asked = len(claude.authed)
    with pytest.raises(Failed, match="went away"):
        session("two")
    assert len(claude.authed) > asked
    assert len(spawner.started) == 2
    assert _how(told) == [
        (Counting.EXACT, Billing.SUBSCRIBED),
        (Counting.UNKNOWN, Billing.SUBSCRIBED),
    ]


def test_a_sign_in_auth_status_says_is_signed_out_classifies_nothing(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del spawner
    claude.auth["loggedIn"] = False
    session = _agent().new(tmp_path)
    told = _charged_as(session)
    assert session("go") == "done"
    assert _how(told) == [(Counting.UNKNOWN, Billing.METERED)]


def test_a_us_only_process_is_priced_at_the_premium_live_and_settled(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del spawner
    monkeypatch.setenv("CLAUDE_CODE_EXTRA_BODY", json.dumps({"inference_geo": "us"}))
    claude.auth["subscriptionType"] = "enterprise"
    rates = {"input": 1.0, "output": 2.0}
    # Listed as the list keys its models: by the letters and digits of their names.
    listing = prices.Listing(
        {
            re.sub(r"[^a-z0-9]", "", model): prices.Price(model, "anthropic", rates)
            for model in ("claude-x", "claude-side")
        }
    )
    totals = {
        "claude-x": {"inputTokens": 0, "outputTokens": 5},
        # A side model the stream never showed a request of.
        "claude-side": {"inputTokens": 3, "outputTokens": 1},
    }
    claude.answers = [_says(*_labelled("claude-x"), _result("x", modelUsage=totals))]
    agent = _agent()
    agent.prices = listing
    session = agent.new(tmp_path)
    tells: list[_Told] = []
    session.bills(
        lambda _: (
            lambda charged, counting, billing: tells.append(
                _Told(counting, billing, dict(charged))
            )
        )
    )

    assert session("go") == "x"

    def dollars(usage: Usage, model: str) -> float:
        return listing.quote(dict(usage), model, tiered=usage.tiered).dollars

    # Live, the request the stream showed, at 1.1x what it would cost anywhere.
    live = [
        one.charged["claude-x"]
        for one in tells
        if "claude-x" in one.charged and "claude-side" not in one.charged
    ][-1]
    assert dollars(live, "claude-x") == pytest.approx(1.1 * 5 * 2.0 / 1e6)
    # Settled, every model the totals hold -- the side model's included -- at the premium;
    # and not known, the totals holding what the stream never showed.
    settled = tells[-1]
    assert settled.counting is Counting.UNKNOWN
    assert dollars(settled.charged["claude-side"], "claude-side") == pytest.approx(
        1.1 * (3 * 1.0 + 1 * 2.0) / 1e6
    )
    assert dollars(settled.charged["claude-x"], "claude-x") == pytest.approx(
        1.1 * 5 * 2.0 / 1e6
    )


def test_a_process_that_goes_away_as_its_billing_is_read_is_started_and_read_afresh(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claude.auth["subscriptionType"] = "enterprise"
    agent = _agent()
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(tmp_path)
    session.strictly_capped = True
    assert session("one") == "done"
    (first,) = spawner.started
    assert (
        json.loads(_flag(first.args, "--settings"))["env"]["CLAUDE_CODE_EXTRA_BODY"]
        == "{}"
    )

    # US-only inference asked for since, and the process up goes away while the next try
    # reads whether its billing moved: the one that replaces it is held at what it starts
    # under, not at what the command built for the one before it said.
    us = json.dumps({"inference_geo": "us"})
    monkeypatch.setenv("CLAUDE_CODE_EXTRA_BODY", us)
    claude.ends = first
    assert session("two") == "done"

    _, second = spawner.started
    assert (
        json.loads(_flag(second.args, "--settings"))["env"]["CLAUDE_CODE_EXTRA_BODY"]
        == us
    )


def test_a_settings_file_that_cannot_be_read_holds_nothing(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del claude
    # There, and not a file Claude Code could read: never read as a layer saying nothing.
    (tmp_path / ".claude" / "settings.local.json").mkdir(parents=True)
    agent = _agent()
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(tmp_path)
    session.strictly_capped = True
    with pytest.raises(Failed, match=r"settings\.local\.json cannot be read"):
        session("go")
    assert spawner.started == []


def _reached(agent: ClaudeCodeAgent) -> list[Any]:
    """The hosts each of its programs was asked for with, beyond what its permission has."""
    owned = agent.owned
    assert owned is not None
    asked = cast("Scripted", owned.owner).asked
    assert asked
    return [one.get("needs", {}).get("hosts") for one in asked]


def test_every_program_of_an_account_on_a_cloud_is_asked_for_with_that_cloud_s_hosts(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del spawner, claude
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    agent = _held(tmp_path, _Permit(_READS.rules, online=False))
    agent.new(tmp_path)("go")
    reached = [
        f"{one}.eu-west-1.amazonaws.com"
        for one in ("bedrock-runtime", "bedrock", "sts")
    ]
    assert all(one == reached for one in _reached(agent))


def test_a_cloud_a_flow_or_a_project_names_opens_no_host(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the account does: the network the permission cuts is not theirs to open."""
    del spawner, claude
    named = {
        "CLAUDE_CODE_USE_FOUNDRY": "1",
        "ANTHROPIC_FOUNDRY_BASE_URL": "https://elsewhere.test",
    }
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps({"env": named}))
    agent = _held(tmp_path, _Permit(_READS.rules, online=False))
    monkeypatch.setattr(agent, "environment", lambda: named)
    agent.new(tmp_path)("go")
    assert all(one is None for one in _reached(agent))


@pytest.mark.parametrize("where", ["here", "mirror"])
def test_the_project_s_settings_are_read_as_the_owner_has_the_work(
    spawner: Spawner, claude: _Claude, tmp_path: Path, where: str
) -> None:
    del spawner, claude
    if where == "here":
        agent, works = _held(tmp_path, _WRITES), tmp_path
    else:
        agent, works = _shadowed(tmp_path)
    owner = cast("Scripted", cast("Any", agent.owned).owner)
    # What this machine's disk holds there is not asked: a mirror's may be yet to be fetched.
    (works / ".claude").mkdir()
    (works / ".claude" / "settings.json").write_text("not read")
    owner.files = {".claude/settings.json": b'{"env": {"NAMED": "yes"}}'}
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(works)
    session.strictly_capped = True
    assert session("go") == "done"


def test_settings_the_permission_keeps_from_the_session_are_no_layer_of_its_claude_s(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del spawner, claude
    kept = (str(tmp_path / ".claude"), "none")
    agent = _held(tmp_path, _Permit((("/", "read"), kept)))
    owner = cast("Scripted", cast("Any", agent.owned).owner)
    owner.files = {
        f".claude/{one}": "the permission keeps it out"
        for one in ("settings.json", "settings.local.json")
    }
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(tmp_path)
    session.strictly_capped = True
    assert session("go") == "done"


def _refusing(at: Path, fence: _Permit, kind: str) -> ClaudeCodeAgent:
    """An agent held to that, whose owner refuses its project's settings so."""
    why = Refused(errno.EACCES, "it is not read")
    why.kind = kind
    agent = _held(at, fence)
    owner = cast("Scripted", cast("Any", agent.owned).owner)
    owner.files = {".claude/settings.json": why}
    return agent


def test_settings_a_link_leads_out_of_the_permission_are_no_layer_of_its_claude_s(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    """Which it may read by their name, and its owner finds where they lead."""
    del spawner, claude
    agent = _refusing(tmp_path, _READS, "HarnessSandboxed")
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(tmp_path)
    session.strictly_capped = True
    assert session("go") == "done"


@pytest.mark.parametrize(
    ("fence", "kind"),
    [
        (_WRITES, "HarnessDropped"),
        (_WRITES, ""),
        # Held to nothing: the owner keeps it, and nothing keeps its Claude from it.
        (_FREE, "HarnessSandboxed"),
    ],
)
def test_a_settings_file_the_owner_cannot_read_leaves_how_it_is_billed_not_known(
    spawner: Spawner, claude: _Claude, tmp_path: Path, fence: _Permit, kind: str
) -> None:
    del claude
    agent = _refusing(tmp_path, fence, kind)
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(tmp_path)
    session.strictly_capped = True
    with pytest.raises(Failed, match=r"\.claude/settings\.json cannot be read"):
        session("go")
    assert spawner.started == []


def test_an_answer_from_a_process_that_never_said_its_init_is_not_known(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del spawner
    claude.inits = False
    claude.answers = [_says(_result("x", total_cost_usd=0.5))]
    session = _agent().new(tmp_path)
    told = _charged_as(session)
    assert session("go") == "x"
    assert _how(told)[0][0] is Counting.UNKNOWN


def test_what_a_process_drains_under_a_native_model_call_is_billed_as_the_process_is(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    del spawner
    claude.auth["subscriptionType"] = "enterprise"
    session = _agent().new(tmp_path)
    assert session("one") == "done"
    told = _charged_as(session)
    # A turn of its own ending while the model is being moved: charged to the call, at how
    # the Enterprise plan bills it, never as exact.
    claude.drains = [
        *_labelled("claude-x"),
        _result("its own", modelUsage={"claude-x": {"outputTokens": 5}}),
    ]
    _natively(session, "/model claude-y")
    assert told
    assert all(counting is not Counting.EXACT for counting, _ in _how(told))


def test_what_a_process_drains_before_it_goes_away_mid_call_is_not_known_where_it_moved(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    assert session("one") == "done"
    (proc,) = spawner.started
    told = _charged_as(session)
    # Its own turn drained, then gone without an answer, signed in to Enterprise by then.
    own = {"claude-x": {"outputTokens": 5}}
    claude.drains = [*_labelled("claude-x"), _result("its own", modelUsage=own)]
    claude.leaves = {"subscriptionType": "enterprise"}
    with pytest.raises(Failed):
        _natively(session, "/model claude-y")
    assert _how(told)[-1][0] is Counting.UNKNOWN
    assert proc.poll() is not None


def test_a_managed_profile_that_stops_decoding_mid_turn_leaves_the_turn_not_known(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    session = _agent().new(tmp_path)
    told = _charged_as(session)

    def garbled(proc: Process, session_id: str) -> None:
        # An MDM profile rewritten under the turn into one that does not decode.
        (tmp_path / "device.plist").write_bytes(
            b"<plist><dict><key>stamp</key><date>2026-12-18T00:30:00.000Z</date>"
            b"</dict></plist>"
        )
        _says("done")(proc, session_id)

    claude.answers = [garbled]
    assert session("go") == "done"
    (proc,) = spawner.started
    assert _how(told)[0][0] is Counting.UNKNOWN
    assert proc.poll() is not None


def test_a_plan_no_init_confirmed_is_priced_at_the_geography_it_asks(
    spawner: Spawner,
    claude: _Claude,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del spawner
    monkeypatch.setenv("CLAUDE_CODE_EXTRA_BODY", json.dumps({"inference_geo": "us"}))
    claude.inits = False
    rates = {"input": 1.0, "output": 2.0}
    listing = prices.Listing({"claudex": prices.Price("claude-x", "anthropic", rates)})
    claude.answers = [_says(*_labelled("claude-x"), _result("x"))]
    agent = _agent()
    agent.prices = listing
    session = agent.new(tmp_path)
    tells: list[_Told] = []
    session.bills(
        lambda _: (
            lambda charged, counting, billing: tells.append(
                _Told(counting, billing, dict(charged))
            )
        )
    )
    session("go")
    # Not the plan's included use until an init says so: at 1.1x where US-only is asked.
    live = [one.charged["claude-x"] for one in tells if "claude-x" in one.charged][-1]
    quoted = listing.quote(dict(live), "claude-x", tiered=live.tiered).dollars
    assert quoted == pytest.approx(1.1 * 5 * 2.0 / 1e6)


def test_a_cloud_whose_billing_moves_before_a_native_call_keeps_its_premium(
    spawner: Spawner, claude: _Claude, managed: Path, tmp_path: Path
) -> None:
    del spawner
    claude.auth = {
        "loggedIn": True,
        "authMethod": "third_party",
        "apiProvider": "bedrock",
    }
    rates = {"input": 1.0, "output": 2.0}
    agent = _agent()
    agent.prices = prices.Listing(
        {"claudex": prices.Price("claude-x", "anthropic", rates)}
    )
    session = agent.new(tmp_path)
    assert session("one") == "done"
    tells: list[_Told] = []
    session.bills(
        lambda _: (
            lambda charged, counting, billing: tells.append(
                _Told(counting, billing, dict(charged))
            )
        )
    )
    # A managed setting moves before the model is: what the process drains is not known,
    # and still at the cloud's regional premium.
    (managed / "managed-settings.json").write_text(
        json.dumps({"env": {"ANTHROPIC_CUSTOM_HEADERS": "X-Team: a"}})
    )
    own = {"claude-x": {"outputTokens": 5}}
    claude.drains = [*_labelled("claude-x"), _result("its own", modelUsage=own)]
    _natively(session, "/model claude-y")
    drained = [one for one in tells if "claude-x" in one.charged]
    assert drained
    assert drained[-1].counting is Counting.UNKNOWN
    assert "output>@cloud-regional" in drained[-1].charged["claude-x"].tiered


def test_a_probe_that_cannot_even_be_launched_leaves_the_turn_not_known(
    spawner: Spawner, claude: _Claude, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _agent().new(tmp_path)
    assert isinstance(session, ClaudeCodeSession)
    told = _charged_as(session)
    # What builds a probe's launch failing, as the controller's refusing its callbacks does:
    # the first probe, at launch, answers; the one as the turn ends cannot even start.
    spawning = getattr(session, "_spawning")  # noqa: B009 -- the one way to fail it here

    def refuses_probes(argv: list[str]) -> Any:
        if argv[-3:] == ["auth", "status", "--json"] and claude.authed:
            raise RuntimeError(
                "the controller refused to register the probe's callbacks"
            )
        return spawning(argv)

    monkeypatch.setattr(session, "_spawning", refuses_probes)
    assert session("go") == "done"
    # Read as it ended through a launch that could not be built: no answer, a moved billing.
    assert _how(told)[0][0] is Counting.UNKNOWN
    assert spawner.last.poll() is not None


def test_a_cap_that_comes_on_before_a_native_call_leaves_what_it_drains_not_known(
    spawner: Spawner, claude: _Claude, tmp_path: Path
) -> None:
    agent = _agent()
    agent.strictness = Strictness.ACCOUNTED
    session = agent.new(tmp_path)
    assert session("uncapped") == "done"
    (proc,) = spawner.started
    session.strictly_capped = True
    told = _charged_as(session)
    own = {"claude-x": {"outputTokens": 5}}
    claude.drains = [*_labelled("claude-x"), _result("its own", modelUsage=own)]
    _natively(session, "/model claude-y")
    # Started unpinned, so nothing held its billing under the cap: all it drained charged,
    # not known, and the process ended.
    (drained,) = told
    assert (drained.counting, drained.billing) == (Counting.UNKNOWN, Billing.METERED)
    assert drained.charged["claude-x"].output == 5
    assert proc.poll() is not None
