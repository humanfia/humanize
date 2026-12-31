"""What an agent and a session of it are opened with: what the owner sent, on the engine's own.

None of it is in any answer, so the engine's agent is looked at; no CLI is started.
"""

from __future__ import annotations

import functools
import json
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor.prices import published
from hmz.coganchor.types import Strictness
from hmz.drivers._internal.peer import Cancelled
from hmz.drivers.harnessdriving import configuring, params, placing
from hmz.drivers.manifest import HarnessDriver, read
from tests.support.doubles_agents import standins

from ...support.harness_owner import BUILTIN
from ...support.harness_talk import agent, homed
from .harness_here import (
    Host,
    lacking,
    moves,
    refusal,
    scripted,
    serving,
    there,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from hmz.coganchor.agents import AgentBase, SessionBase
    from hmz.drivers.harnessdriving.session import Session

#: Claude Code, asking its user one question: denied by itself unless told to route it.
CLAUDE = r"""
note()
session = flags.get("--session-id") or flags.get("--resume") or "s-none"
out({"type": "system", "subtype": "init", "session_id": session,
     "served_by_anthropic": True, "apiKeySource": "none",
     "model": flags.get("--model"),
     "permissionMode": flags.get("--permission-mode", "default")})


def result(text):
    out({"type": "result", "subtype": "success", "session_id": session, "result": text})


for line in sys.stdin:
    note(json.loads(line)["message"]["content"][0]["text"])
    if flags.get("--permission-prompt-tool") != "stdio":
        result("denied by itself")
        continue
    out({"type": "control_request", "request_id": "r1", "request": {
        "subtype": "can_use_tool", "tool_name": "AskUserQuestion",
        "input": {"questions": [{"question": "Which?", "options": [{"label": "blue"}]}]}}})
    answer = json.loads(sys.stdin.readline())["response"]["response"]
    result(answer["behavior"] + ":" + str(answer.get("updatedInput", {}).get("answers")))
"""

CLOSED = {"preset": "workspace-write", "network": False}
OPEN = {"preset": "workspace-write", "network": True}


def _ids() -> dict[str, str]:
    """Humanize's own harnesses, by the directory each is in."""
    found: dict[str, str] = {}
    for one in sorted(BUILTIN.glob("*/hmz.toml")):
        said = read(one.parent)
        # The env drivers are beside them.
        if (
            isinstance(said, HarnessDriver) and said.id != "acp"
        ):  # whose agents each name a CLI added by hand
            found[one.parent.name] = said.id
    return found


IDS = _ids()
TOOL: dict[str, Any] = {"name": "n", "about": "", "takes": {}}


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return scripted(tmp_path, monkeypatch)


@pytest.fixture
def host(package: Path) -> Iterator[Host]:
    with serving(package) as one:
        yield one


@pytest.fixture
def opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[..., Session]]:
    """Opens a session of one of Humanize's own harnesses, none of whose CLIs is started."""
    work = homed(tmp_path, monkeypatch, "claude", "codex", "grok", "kimi")
    held: list[Any] = []

    def one(harness: str, **over: Any) -> Session:
        entered = serving(BUILTIN / harness, harness)
        host = entered.__enter__()
        held.append(entered)
        said = agent(harness=harness, model="m", effort="", **over.pop("agent", {}))
        return host.opens(None, workdir=str(work), agent=said, **over)

    yield one
    for entered in reversed(held):
        entered.__exit__(None, None, None)


def config(session: Session) -> Any:
    return session.engine.config


# ------------------------------------------------------------------------- the network


@pytest.mark.parametrize("grant", [OPEN, CLOSED])
def test_the_web_goes_with_the_network_where_the_cli_can_be_told(
    opens: Callable[..., Session], grant: dict[str, Any]
) -> None:
    """REQ-HRNDRV-008."""
    session = opens("claude", permission=grant)
    assert config(session).web_search is grant["network"]
    assert config(session).fence.online is grant["network"]
    assert config(session).fence.writes


#: The harnesses that can be told to leave the web alone. The search of some of them is made by
#: their model's own host, which a fence that cuts the network leaves reachable.
SEARCH = {"agy", "claude", "codex", "dsh", "grok", "kimi", "mimo", "opencode", "qwen"}
#: Those that cannot, and whose search a fence would not stop either.
ONLINE = {"cursor-agent", "mcode"}


@pytest.mark.parametrize("kept", sorted(IDS))
def test_each_harness_is_told_of_the_web_or_left_alone_where_it_cannot_be(
    kept: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008."""
    work = homed(tmp_path, monkeypatch, IDS[kept])
    over: dict[str, Any] = {"workdir": str(work)}
    model = {"model": "m/m", "effort": ""}
    with serving(BUILTIN / kept, IDS[kept]) as host:
        for grant in (OPEN, CLOSED):
            asked: dict[str, Any] = {**over, "agent": agent(harness=IDS[kept], **model)}
            if IDS[kept] in ONLINE and not grant["network"]:
                refusal(
                    functools.partial(host.opens, None, **asked, permission=CLOSED),
                    "HarnessSandboxed",
                )
                continue
            session = host.opens(None, **asked, permission=grant)
            told = grant["network"] if IDS[kept] in SEARCH else None
            assert config(session).web_search is told


def test_the_network_cut_leaves_the_road_to_where_the_account_s_model_is(
    opens: Callable[..., Session],
) -> None:
    """An account of a gateway goes there, whatever a turn's own variables then say."""
    account = {
        "cli": "claude",
        "name": "gate",
        "env": {"ANTHROPIC_BASE_URL": "https://gate.example:8443"},
    }
    session = opens("claude", agent={"account": account}, permission=CLOSED)
    assert "gate.example:8443" in config(session).fence.hosts
    assert "api.anthropic.com" in config(session).fence.hosts

    told = {"kind": "env", "env_vars": {"ANTHROPIC_BASE_URL": None}}
    session = opens(
        "claude",
        agent={"account": account},
        permission=CLOSED,
        where={"harness": told},
    )
    assert "gate.example:8443" not in config(session).fence.hosts


def test_a_rule_no_fence_can_be_drawn_by_is_refused(host: Host, tmp_path: Path) -> None:
    """REQ-HRNDRV-008."""
    grant = {**OPEN, "granular": [{"path": "", "access": "read"}]}
    said = refusal(
        lambda: host.opens(None, workdir=str(tmp_path), permission=grant),
        "InvalidParams",
    )
    assert said.startswith("permission: ")


# --------------------------------------------------------------------------- the agent


def test_an_agent_is_what_its_owner_said_it_is(host: Host, tmp_path: Path) -> None:
    """REQ-HRNDRV-008."""
    said = agent(
        name="roofer",
        goals=False,
        memory=True,
        fence_backend="bwrap",
        strictness="exact",
    )
    skill = tmp_path / "skills" / "roofing"
    skill.mkdir(parents=True)
    session = host.opens(
        None,
        workdir=str(tmp_path),
        agent=said,
        skills=[{"name": "roofing", "at": str(skill)}],
    )
    made = session.engine
    assert made.id == "roofer"
    assert made.strictness is Strictness.EXACT
    assert not made.goals_enabled
    assert [(one.name, one.at) for one in made.loaded] == [("roofing", skill)]
    settled = config(session)
    assert (settled.model, settled.effort) == ("counted-one", "low")
    assert (settled.memory, settled.fence_backend) == (True, "bwrap")
    # Asked about rather than driven, it is counted as strictly.
    known = configuring.configured(
        host.served, params.Agent.model_validate(said), Cancelled()
    )
    assert known.asked(known.config).strictness is Strictness.EXACT


def test_a_tier_a_harness_has_not_is_refused(host: Host, tmp_path: Path) -> None:
    """REQ-HRNDRV-008."""
    said = agent(service_tier="fast")
    refused = refusal(
        lambda: host.opens(None, workdir=str(tmp_path), agent=said),
        "HarnessUnrecoverable",
    )
    assert "fast" in refused


def test_a_tier_a_harness_has_is_asked_for(opens: Callable[..., Session]) -> None:
    session = opens("codex", agent={"service_tier": "fast"})
    assert config(session).service_tier == "fast"


def test_an_agent_has_the_prices_its_run_goes_by(host: Host, tmp_path: Path) -> None:
    """REQ-HRNDRV-008: a driver of somebody's own may mark what it spends by them."""
    each = [{"category": "input_tokens", "price": 2}]
    model = {"id": "counted-one", "name": "Counted One", "pricingItems": each}
    listed = {
        "currency": "USD",
        "unit": "1M tokens",
        "versions": [{"date": "2026-01-01", "models": [model]}],
    }
    session = host.opens(None, workdir=str(tmp_path), prices=listed)
    assert session.engine.prices is not None
    price = session.engine.prices.price("counted-one")
    assert price is not None
    assert price == published(listed).price("counted-one")


def test_an_agent_with_goals_off_is_given_none(host: Host, tmp_path: Path) -> None:
    session = host.opens(None, workdir=str(tmp_path), agent=agent(goals=False))
    with pytest.raises(Exception, match="goal"):
        host.turn(session, "mend it", goal=True)


def test_an_effort_the_account_s_list_has_not_is_refused(host: Host) -> None:
    """REQ-HRNDRV-020, of what was last known to run under the account."""
    listed = [{"name": "counted-one", "efforts": ["high"]}]
    for effort, refused in (("low", True), ("high", False), ("auto", False)):
        said = params.Agent.model_validate(agent(effort=effort, offered=listed))

        def asks(said: params.Agent = said) -> object:
            return configuring.configured(host.served, said, Cancelled())

        if refused:
            assert "counted-one" in refusal(asks, "HarnessUnrecoverable")
        else:
            asks()


def test_a_memory_is_kept_in_the_directory_named_for_it(
    opens: Callable[..., Session], tmp_path: Path
) -> None:
    """REQ-HRNDRV-008: a memory of its own, which naming its directory switches on."""
    at = tmp_path / "memory"
    session = opens("claude", agent={"memory_dir": str(at)})
    assert (config(session).memory, config(session).memory_dir) == (True, at)


def test_a_harness_that_keeps_no_memory_of_its_own_is_given_no_directory_for_one(
    host: Host, tmp_path: Path
) -> None:
    said = agent(memory_dir=str(tmp_path / "memory"))
    refused = refusal(
        lambda: host.opens(None, workdir=str(tmp_path), agent=said),
        "UnsupportedOperation",
    )
    assert "scoped memory" in refused


@pytest.mark.parametrize("name", IDS)
def test_no_harness_keeps_a_memory_unless_it_is_asked_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """REQ-HRNDRV-008, and only those whose memory can be kept apart are given a place for it."""
    homed(tmp_path, monkeypatch)
    with serving(BUILTIN / name, IDS[name]) as host:

        def made(**over: Any) -> Any:
            said = agent(harness=IDS[name], model="provider/m", effort="", **over)
            known = params.Agent.model_validate(said)
            return configuring.configured(host.served, known, Cancelled()).config

        kept = made()
        assert (kept.memory, kept.memory_dir) == (False, None)
        at = str(tmp_path / "memory")
        if name in {"claude", "codex", "grok", "qwen"}:
            assert made(memory_dir=at).memory
        else:
            refusal(lambda: made(memory_dir=at), "UnsupportedOperation")


def test_an_added_cli_is_run_as_the_command_it_was_added_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008."""
    homed(tmp_path, monkeypatch)
    program = tmp_path / "bin" / "roofer-acp"
    program.write_text("#!/bin/sh\nexit 1\n")
    program.chmod(0o755)
    said = agent(harness="roofer", model="", effort="")
    with serving(BUILTIN / "acp", "acp") as host:
        known = {**said, "command": [str(program), "--acp"]}
        session = host.opens(None, workdir=str(tmp_path), agent=known)
        assert session.agent.program == str(program)
        program.unlink()
        gone = refusal(
            lambda: host.opens(None, workdir=str(tmp_path), agent=known),
            "HarnessNotInstalled",
        )
        assert gone.startswith("roofer is not installed here")


# --------------------------------------------------------------------------- its hooks


def test_a_cli_asks_only_while_a_hook_needs_it_to(
    opens: Callable[..., Session],
) -> None:
    """REQ-HRNDRV-016."""
    asks = opens("claude", hooks=["permission_request"])
    assert config(asks).asks
    assert not config(opens("claude", hooks=["pre_tool_use"])).asks
    asks.settles(frozenset())
    assert not config(asks).asks
    asks.settles(frozenset({"permission_request"}))
    assert config(asks).asks


@pytest.mark.parametrize(
    ("hooks", "asks"),
    [
        ([], False),
        (["pre_tool_use"], False),
        (["permission_request"], True),
        (["ask_user"], True),
    ],
)
def test_kimi_asks_only_for_the_hooks_the_flow_hung(
    opens: Callable[..., Session], hooks: list[str], asks: bool
) -> None:
    """Said outright, so that what the driver hangs of its own is not read as the flow's."""
    assert config(opens("kimi", hooks=hooks)).asks is asks


def test_a_question_asked_under_a_fence_that_writes_nothing_reaches_its_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-016: Claude routes it for every fenced agent, whatever its fence writes."""

    def enforceable(**_: object) -> bool:
        return True

    def inside(argv: list[str], *_: object, **__: object) -> list[str]:
        return argv

    # The fence is drawn, and the wall itself not put up: it would keep the stand-in from
    # writing down its calls, and what is looked at is what Claude is told.
    monkeypatch.setattr("hmz.coganchor.fence.enforceable", enforceable)
    monkeypatch.setattr("hmz.coganchor.fence.inside", inside)
    claude = standins(tmp_path, monkeypatch)
    claude.install("claude", CLAUDE)
    work = tmp_path / "work"
    work.mkdir()
    with serving(BUILTIN / "claude", "claude") as host:
        host.peer.says["ask_user"] = {"answer": "blue"}
        session = host.opens(
            None,
            workdir=str(work),
            agent=agent(harness="claude", model="claude-stand-in", effort=""),
            permission={"preset": "read-only", "network": True},
            hooks=["ask_user"],
        )
        assert not config(session).fence.writes
        said = host.turn(session, hooks=("ask_user",))["text"]
        session.closes()
    assert said == "allow:{'Which?': 'blue'}"
    told = [one["moment"] for how, one in host.peer.told if how == "hook.invoke"]
    (asked,) = [one for one in told if one["hook"] == "ask_user"]
    assert (asked["question"], asked["options"]) == ("Which?", ["blue"])
    (launch,) = (one for one in claude.calls() if not one.stdin)
    assert launch.flag("--permission-mode") == "bypassPermissions"
    assert launch.flag("--permission-prompt-tool") == "stdio"
    kept = (launch.flag("--disallowedTools") or "").split(",")[:3]
    assert kept == ["Edit", "Write", "NotebookEdit"]


def test_codex_starts_again_for_a_hook_its_server_was_started_without(
    opens: Callable[..., Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    session = opens("codex")
    again: list[bool] = []
    monkeypatch.setattr(
        session.conversation, "starts_again", lambda: again.append(True)
    )
    before = config(session)
    session.settles(frozenset({"permission_request"}))
    assert config(session).approvals != before.approvals
    assert not again  # said to the server it has, a turn at a time
    session.settles(frozenset({"ask_user"}))
    assert config(session).features != before.features
    assert again


# ------------------------------------------------------------------------------ copies


@pytest.mark.parametrize(
    ("over", "why"),
    [
        ({"agent": agent(account={"cli": "scripted", "name": "other"})}, "account"),
        ({"sessions": "/elsewhere"}, "sessions"),
    ],
)
def test_a_copy_is_of_the_account_and_the_run_of_its_original(
    host: Host, tmp_path: Path, over: dict[str, Any], why: str
) -> None:
    """REQ-HRNDRV-017."""
    first = host.opens(None, workdir=str(tmp_path))
    host.turn(first)
    said = refusal(
        lambda: host.opens(
            None, workdir=str(tmp_path), forked=first.origin(), fork_of="s1", **over
        ),
        "InvalidParams",
    )
    assert why in said


def test_a_harness_that_copies_only_in_place_copies_into_no_other_directory(
    package: Path, host: Host, tmp_path: Path
) -> None:
    """REQ-HRNDRV-017."""
    here, other = tmp_path / "here", tmp_path / "other"
    here.mkdir()
    other.mkdir()
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    manifest.write_text(said.replace('"fork"', '"fork-in-place"'))
    first = host.opens(None, workdir=str(here))
    host.turn(first, "papaya")

    def copied(at: Path) -> Session:
        return host.opens(None, workdir=str(at), forked=first.origin(), fork_of="s1")

    assert host.turn(copied(here), "recall")["text"] == "papaya"
    assert "another workdir" in refusal(lambda: copied(other), "UnsupportedOperation")
    assert "another workdir" in refusal(
        lambda: moves(first, None, workdir=str(other)), "UnsupportedOperation"
    )
    # Where it was, and what it was: a move refused leaves both.
    assert host.turn(first, "recall")["text"].splitlines()[0] == "papaya"


def test_a_harness_that_makes_no_copies_neither_forks_nor_moves(
    package: Path, host: Host, tmp_path: Path
) -> None:
    """REQ-HRNDRV-017, REQ-HRNDRV-025."""
    lacking(package, "fork")
    first = host.opens(None, workdir=str(tmp_path))
    host.turn(first)
    other = tmp_path / "other"
    other.mkdir()
    assert "cannot fork" in refusal(
        lambda: host.opens(
            None, workdir=str(tmp_path), forked=first.origin(), fork_of="s1"
        ),
        "UnsupportedOperation",
    )
    assert "cannot move" in refusal(
        lambda: moves(first, None, workdir=str(other)), "UnsupportedOperation"
    )


def test_an_agent_whose_conversation_cannot_be_made_is_stopped(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-008."""
    stopped: list[AgentBase] = []

    def new(self: AgentBase, cwd: object = None) -> SessionBase:
        del self, cwd
        raise RuntimeError("no room for it")

    def stop(self: AgentBase) -> None:
        stopped.append(self)

    session = host.opens(None, workdir=str(tmp_path))
    kind = type(session.engine)
    monkeypatch.setattr(kind, "new", new)
    monkeypatch.setattr(kind, "stop", stop)
    said = refusal(lambda: host.opens(None, workdir=str(tmp_path)), "SessionError")
    assert "no room for it" in said
    assert len(stopped) == 1
    assert stopped[0] is not session.engine


def test_what_an_agent_left_behind_still_says_is_no_part_of_a_turn(
    host: Host, tmp_path: Path
) -> None:
    """REQ-HRNDRV-025."""
    other = tmp_path / "other"
    other.mkdir()
    session = host.opens(None, workdir=str(tmp_path))
    host.turn(session)
    left = session.conversation
    moves(session, None, workdir=str(other))
    host.turn(session)
    host.peer.told.clear()
    session.channel = session.turns("next")
    for conversation, said in ((left, "late"), (session.conversation, "now")):
        conversation(json.dumps([["say", said]]))
    assert [params.get("text") for _, params in host.peer.told] == ["now"]


def test_a_conversation_of_another_harness_is_not_carried_on(
    host: Host, tmp_path: Path
) -> None:
    kept = {"harness": "claude", "id": "told", "at": str(tmp_path)}
    said = refusal(
        lambda: host.opens(None, workdir=str(tmp_path), carry_on=kept),
        "UnsupportedOperation",
    )
    assert "claude" in said


# --------------------------------------------------------------------------- its tools


@pytest.mark.parametrize(
    ("left", "over", "refused"),
    [
        ("mcp", {"clis": ["tix"]}, "cli"),
        ("cli", {"tools": [TOOL]}, "mcp"),
    ],
)
def test_a_harness_is_offered_a_flow_s_tools_only_as_it_takes_them(
    package: Path,
    host: Host,
    tmp_path: Path,
    left: str,
    over: dict[str, Any],
    refused: str,
) -> None:
    """REQ-HRNDRV-008."""
    manifest = package / "hmz.toml"
    said = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        said.replace('reflective = ["cli", "mcp"]', f'reflective = ["{left}"]')
    )
    why = refusal(
        lambda: host.opens(None, workdir=str(tmp_path), **over), "UnsupportedOperation"
    )
    assert f"no {refused}-mode tools" in why
    host.opens(None, workdir=str(tmp_path))


def test_a_tool_reached_for_between_turns_is_answered_with_why(
    host: Host, tmp_path: Path
) -> None:
    from hmz.coganchor.agents import ToolFailed

    takes: dict[str, Any] = {"type": "object"}
    session = host.opens(
        None,
        workdir=str(tmp_path),
        tools=[{"name": "count", "about": "Counts.", "takes": takes}],
        clis=["tix"],
    )
    (tool,), (program,) = session.conversation.tools, session.conversation.clis
    assert (tool.mode, tool.schema(), program.mode) == ("mcp", takes, "cli")
    with pytest.raises(ToolFailed, match="no turn is in flight"):
        tool.called({})
    assert program.run(["x"]) == (1, "", "tix: no turn is in flight\n")
    assert session.engine.ask is not None
    assert not [one for one, _ in host.peer.told if one == "tool.invoke"]


# ------------------------------------------------------------------------ where it works


def test_a_session_here_is_opened_in_a_directory_there_is(
    host: Host, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "desk").mkdir()
    session = host.opens(None, workdir="~/desk")
    assert session.conversation.cwd == str(tmp_path / "desk")
    said = refusal(lambda: host.opens(None, workdir="~/none"), "SessionError")
    assert said == f"{tmp_path / 'none'} is not a directory to open a session in"


def test_a_directory_under_a_login_s_home_is_the_anchor_s_to_find() -> None:
    def at(workdir: str) -> str | None:
        anchor = {"target": "ssh://box", "workspace": "/home/me/desk"}
        said = params.Placement.model_validate(there(anchor, workdir=workdir))
        return placing.placed(said).opened_at()

    assert at("/w/desk") == "/w/desk"
    assert at("~/desk") is None


def _on(machine_id: str | None, uid: int | None, target: str) -> placing.Placement:
    said = there({"target": target, "workspace": "/"})
    ids = {} if machine_id is None else {"machine_id": machine_id, "uid": uid}
    return placing.placed(params.Placement.model_validate({**said, **ids}))


def test_one_machine_is_known_by_its_id_whatever_the_way_there() -> None:
    """REQ-FLOW-008."""
    one = _on("m-1", 7, "ssh://box")
    assert one.same(_on("m-1", 7, "ssh://alias"))
    assert not one.same(_on("m-1", 0, "ssh://box"))
    assert not one.same(_on("m-2", 7, "ssh://box"))
    # Known by the way there alone, where nothing says which machine it is.
    assert _on(None, None, "ssh://box").same(_on(None, None, "ssh://box"))
    assert not _on(None, None, "ssh://box").same(_on(None, None, "ssh://alias"))


def test_an_anchor_is_taken_whole_or_refused() -> None:
    def anchor(**over: Any) -> Any:
        said = there({"target": "ssh://box", "workspace": "/w", **over})
        return placing.placed(params.Placement.model_validate(said))

    made = anchor(target_paths=["/opt/roof/bin"], shadow="/mirrors/w").machine
    assert made is not None
    assert made.anchor.target_paths == ("/opt/roof/bin",)
    assert made.anchor.shadow == "/mirrors/w"
    said = refusal(lambda: anchor(target="carrier-pigeon://box"), "InvalidParams")
    assert said.startswith("placement.anchor: ")
