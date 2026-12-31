"""What a harness driver's process is asked beside its sessions, over the wire.

What its driver is, what is wrong with a package that will not load, and what each capability
answers, of Humanize's own drivers and of a format 0 package of somebody else's.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import threading
from http.server import BaseHTTPRequestHandler
from typing import TYPE_CHECKING, Any

import pytest

from hmz.coganchor.agents import KINDS
from hmz.drivers.manifest import HarnessDriver, read
from tests.support import doubles_core
from tests.support.loopback import Bound

from ..support.harness_owner import BUILTIN, ROOT, SCRIPTED, Owner
from ..support.harness_talk import Talk, agent, allowed, homed

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def _is_harness(at: Path) -> bool:
    return (at / "hmz.toml").is_file() and isinstance(read(at), HarnessDriver)


#: Humanize's own.
IDS = sorted(one.name for one in BUILTIN.iterdir() if _is_harness(one))
#: What each serves a flow. What one is said to do and does not is refused only as it is asked.
_HOOKS = {
    "ask-user-hook",
    "permission-request-hook",
    "subagent-start-hook",
    "subagent-stop-hook",
}
SERVES = {
    "acp": {"fork-in-place"},
    "agy": set[str](),
    "claude": {
        "blocking-pre-tool-use-hook",
        "fork",
        "goal-command",
        "loop-command",
        "memory",
        "steering",
        *_HOOKS,
    },
    "codex": {"fork", "goal-command", "memory", "steering", *_HOOKS},
    "cursor_agent": {"subagent-start-hook", "subagent-stop-hook"},
    "devin": set[str](),
    "dsh": {"goal-command"},
    "grok": {"fork-in-place", "memory"},
    "kimi": {
        "ask-user-hook",
        "fork",
        "goal-command",
        "permission-request-hook",
        "steering",
    },
    "litellm": {"fork"},
    "mcode": {"subagent-start-hook", "subagent-stop-hook"},
    "mimo": {"fork-in-place"},
    "omp": {"ask-user-hook", "fork-in-place", "steering"},
    "opencode": {"fork-in-place"},
    "pi": {"ask-user-hook", "fork-in-place", "steering"},
    "qwen": {"blocking-pre-tool-use-hook", "fork-in-place", "memory"},
}
ECHO = ROOT / "tests" / "e2e" / "harnessdrivers" / "echo-cli"


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return homed(tmp_path, monkeypatch, "scripted", "claude", "echo-cli")


def checking(**over: Any) -> dict[str, Any]:
    return {
        "agent": agent(),
        "permission": allowed(),
        "dirs": [],
        "elsewhere": False,
        "fenceless": False,
        "probe": False,
        **over,
    }


# ----------------------------------------------------------------------- what a driver is


@pytest.mark.parametrize("name", IDS)
def test_every_harness_of_humanize_s_says_what_it_is(work: Path, name: str) -> None:
    """REQ-HRNDRV-008, REQ-HRNDRV-021."""
    manifest = read(BUILTIN / name)
    assert isinstance(manifest, HarnessDriver)
    assert set(manifest.driver.agent_mixins) == SERVES[name]
    with Owner(BUILTIN / name) as owner:
        owner.call("driver.prepare")
        said = owner.call("driver.info")
        assert said["profile"]["name"] == manifest.id
        assert set(said["profile"]["aliases"]) == set(manifest.names)
        # What it says it lacks is refused, and what it has answers.
        window = {"home": str(work), "workspace": None, "sessions": None}
        asked: dict[str, tuple[Any, dict[str, Any]]] = {
            "traces.collect": (said["traces"], {**window, "window": [0, 0]}),
            "skills.list": (said["skills"], {"workspace": str(work)}),
            "install.check": (said["install"], {"workspace": str(work)}),
            "mirror.programs": (said["mirror"], {"program": "x", "shebang": []}),
            "tally.parse": (said["tally"], {"rows": []}),
            "sessions.adopt.list": (
                said["adoption"],
                {"home": str(work), "workspace": str(work)},
            ),
        }
        # Asked only where there is none: what there is reaches for its CLI.
        if not said["accounts"]:
            account: dict[str, Any] = {"cli": manifest.id, "name": "mine", "env": {}}
            asked["account.check"] = (None, {"account": account})
        if not said["models"]:
            asked["models.list"] = (None, {"account": None})
        for method, (has, params) in asked.items():
            call = owner.start(method, **params)
            if has:
                assert isinstance(call.result(), dict)
            else:
                assert call.refused().kind == "UnsupportedOperation"


@pytest.mark.parametrize("name", IDS)
def test_every_kind_of_token_a_cli_reports_is_told(work: Path, name: str) -> None:
    """REQ-HRNDRV-029: what its agents read out of its reports, and no other."""
    del work
    manifest = read(BUILTIN / name)
    assert isinstance(manifest, HarnessDriver)
    module, _, made = manifest.driver.object.partition(":")
    drives = getattr(importlib.import_module(module), made)()
    with Owner(BUILTIN / name) as owner:
        said = owner.call("driver.info")["counts"]
    assert said == sorted(drives.agent.counts)
    if name == "acp":  # any CLI added by hand
        assert said == []
    else:
        assert {"input", "output"} <= set(said) <= set(KINDS)


def test_a_driver_that_does_not_know_what_its_cli_reports_tells_none(
    work: Path,
) -> None:
    """REQ-HRNDRV-029."""
    del work
    with Owner(SCRIPTED) as owner:
        assert owner.call("driver.info")["counts"] == []


def test_a_package_of_another_format_is_served_as_it_was_written(work: Path) -> None:
    """REQ-HRNDRV-008."""
    del work
    with Owner(ECHO) as owner:
        assert owner.call("driver.info")["profile"]["name"] == "echo-cli"


def test_what_will_not_load_says_why_and_is_tried_again_once_changed(
    work: Path,
) -> None:
    """REQ-HRNDRV-008."""
    package = work.parent / "package"
    shutil.copytree(SCRIPTED, package)
    source = package / "scripted.py"
    whole = source.read_text(encoding="utf-8")
    source.write_text(whole.replace("PROFILE = Profile(", "PROFILE = profile("))
    with Owner(package) as owner:
        why = owner.refused("driver.info")
        assert why.kind == "HarnessUnrecoverable"
        assert why.message.startswith("the harness driver scripted cannot be loaded: ")
        assert "profile" in why.message
        manifest = package / "hmz.toml"
        kept = manifest.read_text(encoding="utf-8")
        manifest.write_text("type = 3\n")
        os.utime(manifest, (1, 1))
        assert owner.refused("driver.info").kind == "HarnessUnrecoverable"
        source.write_text(whole)
        manifest.write_text(kept)
        os.utime(manifest, (2, 2))
        assert owner.call("driver.info")["profile"]["name"] == "scripted"
    assert not list(package.rglob("__pycache__"))


@pytest.mark.parametrize(
    ("modules", "here"),
    [(("json", "tomllib"), True), (("json", "nowhere_at_all"), False)],
)
def test_a_harness_is_installed_where_every_module_it_needs_is(
    work: Path, modules: tuple[str, ...], here: bool
) -> None:
    """openrpc.json `install.check`."""
    package = work.parent / "package"
    shutil.copytree(SCRIPTED, package)
    source = package / "scripted.py"
    needs = (
        "\n\nfrom hmz.harnessdrivers import Installing\n"
        "Scripted.installing = lambda self: "
        f"Installing(modules={modules!r}, missing='It is not all here')\n"
    )
    source.write_text(source.read_text(encoding="utf-8") + needs)
    with Owner(package) as owner:
        assert owner.call("install.check", workspace=str(work)) == {
            "installed": here,
            "missing": "" if here else "It is not all here",
            "ready": here,
        }


# ------------------------------------------------------------------------------ admission


def test_an_agent_is_checked_with_no_session_and_no_prompt(work: Path) -> None:
    """REQ-HRNDRV-020."""
    del work
    with Owner(SCRIPTED) as owner:
        said = owner.call("agent.check", **checking())
        assert said == {
            "counting": "exact",
            "uncounted": "",
            "unheld": "",
            "prediction": {"holder": "none", "why": ""},
        }
        vague = checking(agent=agent(model="vague"))
        assert owner.call("agent.check", **vague)["counting"] == "unknown"
        listed = [{"name": "vague", "efforts": ["high"]}]
        somebody = checking(agent=agent(harness="somebody"))
        assert owner.refused("agent.check", **somebody).kind == "InvalidParams"
        at_work = {"cli": "scripted", "name": "work"}
        for wrong, spelled in (
            ({"effort": "ludicrous"}, "scripted/counted-one:ludicrous"),
            (
                {"effort": "ludicrous", "account": at_work},
                "scripted@work/counted-one:ludicrous",
            ),
            (
                {"model": "vague", "offered": listed, "effort": "low"},
                "scripted/vague:low",
            ),
        ):
            why = owner.refused("agent.check", **checking(agent=agent(**wrong)))
            assert why.kind == "HarnessUnrecoverable"
            assert why.message.startswith(f"worker={spelled}: ")
        assert not owner.of("turn.event")


def test_an_agent_is_checked_with_no_cli_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-020."""
    doubles_core.install(tmp_path, monkeypatch)
    (tmp_path / "home").mkdir()
    one = agent(harness="claude", model=doubles_core.MODEL, effort="low")
    with Owner(BUILTIN / "claude") as owner:
        said = owner.call("agent.check", **checking(agent=one, probe=True))
        assert said["counting"] == "exact"
    assert doubles_core.started(tmp_path) == []


def test_a_grant_nothing_here_could_hold(work: Path) -> None:
    """REQ-HRNDRV-020."""
    grant = {"preset": "workspace-write", "network": False}
    pi = agent(harness="pi", model="m", effort="")
    asked = checking(agent=pi, permission=grant, dirs=[str(work)], probe=True)
    with Owner(BUILTIN / "pi") as owner:
        assert owner.call("agent.check", **asked)["unheld"] == ""
    unfenced = (
        "from hmz.coganchor.agents import AgentBase\n"
        "AgentBase.unenforceable = lambda *_: 'nothing here fences'"
    )
    with Owner(BUILTIN / "pi", before=unfenced) as owner:
        said = owner.call("agent.check", **asked)
        assert "nothing here fences" in said["unheld"]
        unasked = {**asked, "probe": False}
        assert owner.call("agent.check", **unasked)["unheld"] == ""


def test_an_agent_is_held_as_it_is_placed_whatever_takes_its_turn(work: Path) -> None:
    """REQ-HRNDRV-020: its owner says whether its turns may land on another machine."""
    del work
    model = agent(harness="litellm", model="openai/gpt-5", effort="")
    grant = {"preset": "workspace-write", "network": False}
    asked = checking(agent=model, permission=grant)
    with Owner(BUILTIN / "litellm") as owner:

        def holder(**over: bool) -> str:
            said = owner.call("agent.check", **{**asked, **over})
            return said["prediction"]["holder"]

        assert holder() == "native"
        assert holder(elsewhere=True) == "placement"
        assert holder(elsewhere=True, fenceless=True) == "native"


def test_an_account_is_never_said_back(work: Path) -> None:
    """REQ-HRNDRV-008."""
    del work
    account = {"cli": "scripted", "name": "mine", "env": {"KEY": 7}}
    with Owner(SCRIPTED) as owner:
        wrong = checking(agent=agent(account=account))
        wrong["agent"]["account"]["env"] = {"KEY": ["hush-hush"]}
        why = owner.raw("agent.check", wrong).refused()
        assert why.kind == "InvalidParams"
        assert "hush-hush" not in why.message
        assert b"hush-hush" not in owner.log


# ------------------------------------------------------------------------------- listings


class _Gateway(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        del format, args

    def do_GET(self) -> None:
        body = json.dumps({"data": [{"id": "gated-one"}, {"id": "gated-two"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def gateway() -> Iterator[str]:
    server = Bound(("127.0.0.1", 0), _Gateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_models_of_an_account(work: Path, gateway: str) -> None:
    """REQ-HRNDRV-026."""
    del work
    with Owner(BUILTIN / "claude") as owner:
        profile = owner.call("driver.info")["profile"]
        account: dict[str, Any] = {
            "cli": "claude",
            "name": "gate",
            "env": {profile["endpoint"]: gateway, "ANTHROPIC_AUTH_TOKEN": "t"},
        }
        found = owner.call("models.list", account=account)["models"]
        assert [one["name"] for one in found] == ["gated-one", "gated-two"]
        assert all(one["efforts"] == profile["efforts"] for one in found)
        account["env"][profile["endpoint"]] = "http://127.0.0.1:9"
        down = owner.call("models.list", account=account, kept=True)
        assert down == {"models": None}
    with Owner(SCRIPTED) as owner:
        found = owner.call("models.list", account=None)["models"]
        assert found == [
            {"name": "small", "efforts": ["high", "low"], "swarms": False},
            {"name": "large", "efforts": ["high"], "swarms": False},
        ]


def _logged(home: Path, work: Path) -> Path:
    """One session as Claude Code logs it."""
    at = home / "projects" / "".join(c if c.isalnum() else "-" for c in str(work))
    at.mkdir(parents=True)
    log = at / "0b1c.jsonl"
    common = {"sessionId": "0b1c", "cwd": str(work)}
    said = {"role": "user", "content": "mend the roof"}
    usage = {"input_tokens": 3, "output_tokens": 4}
    answered = {
        "id": "m1",
        "model": "claude-haiku-4-5",
        "role": "assistant",
        "content": [{"type": "text", "text": "mended"}],
        "usage": usage,
    }
    rows = [
        {"type": "user", "timestamp": "2026-12-01T10:00:00Z", "message": said},
        {"type": "assistant", "timestamp": "2026-12-01T10:00:09Z", "message": answered},
    ]
    log.write_text("".join(json.dumps({**common, **row}) + "\n" for row in rows))
    return log


def test_what_claude_code_logged_is_read_back(work: Path) -> None:
    """REQ-HRNDRV-008."""
    home = work.parent / "claude"
    log = _logged(home, work)
    asked = {"home": str(home), "workspace": str(work)}
    with Owner(BUILTIN / "claude") as owner:
        window = [0, 4_000_000_000]
        (trace,) = owner.call("traces.collect", **asked, sessions=None, window=window)[
            "sessions"
        ]
        assert trace["ident"] == "0b1c"
        assert trace["actions"]
        none = owner.call("traces.collect", **asked, sessions=["x"], window=window)
        assert none == {"sessions": []}
        # A log nothing can be read of hides no other.
        torn = log.with_name("torn.jsonl")
        torn.write_text('{"type": "user", "cwd": "' + str(work) + '\\q"}\n')
        (mine,) = owner.call("sessions.adopt.list", **asked)["sessions"]
        torn.unlink()
        assert (mine["ident"], mine["title"]) == ("0b1c", "mend the roof")
        assert (mine["model"], mine["log"]) == ("claude-haiku-4-5", str(log))
        assert mine["began"] == 1_796_119_200.0
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        (entry,) = owner.call("tally.parse", rows=rows[1:])["entries"]
        assert (entry["model"], entry["tokens"]) == ("claude-haiku-4-5", 7)
        # A row is the CLI's own, and any of it may be missing.
        assert len(owner.call("tally.parse", rows=[{}, rows[0]])["entries"]) == 2


def test_a_trace_longer_than_a_line_goes_as_a_blob(work: Path) -> None:
    """REQ-HRNDRV-023: what is no string goes so too, as the JSON of what was there."""
    home = work.parent / "claude"
    log = _logged(home, work)
    asked, answered = log.read_text().splitlines()
    said = "mended " * 500
    rows = [
        answered.replace('"m1"', f'"m{at}"').replace('"mended"', f'"{at} {said}"')
        for at in range(6000)
    ]
    log.write_text("\n".join([asked, *rows, ""]))
    of = {"home": str(home), "workspace": str(work)}
    with Owner(BUILTIN / "claude") as owner:
        told = owner.raw(
            "traces.collect", {**of, "sessions": None, "window": [0, 4_000_000_000]}
        ).result()
        assert set(told["sessions"]) == {"$blob"}
        assert told["sessions"]["$blob"]["size"] > 16_777_216
        (trace,) = owner.whole(told["sessions"])
    assert trace["ident"] == "0b1c"
    texts = [one["args"].get("text", "") for one in trace["actions"]]
    began = [one.split()[0] for one in texts if "mended" in one]
    assert began == [str(at) for at in range(6000)]


def test_the_skills_of_a_workspace(work: Path) -> None:
    """REQ-HRNDRV-008."""
    at = work / ".agents" / "skills" / "roofing"
    at.mkdir(parents=True)
    (at / "SKILL.md").write_text(
        "---\nname: roofing\ndescription: Mends\n  roofs.\n---\nHow.\n"
    )
    with Owner(BUILTIN / "dsh") as owner:
        found = owner.call("skills.list", workspace=str(work))["skills"]
        assert {"name": "roofing", "about": "Mends roofs."}.items() <= found[0].items()


def test_an_account_a_harness_cannot_use(work: Path) -> None:
    """REQ-HRNDRV-008."""
    del work
    with Owner(BUILTIN / "dsh") as owner:
        other = {"cli": "codex", "name": "mine"}
        assert owner.refused("account.check", account=other).kind == (
            "HarnessUnrecoverable"
        )


# -------------------------------------------------------------------- a harness not here


def test_a_harness_that_is_not_installed(work: Path) -> None:
    """REQ-HRNDRV-008."""
    (work.parent / "bin" / "scripted").unlink()
    with (
        Owner(SCRIPTED) as owner,
        pytest.raises(Exception, match="not installed here: install scripted"),
    ):
        Talk(owner, work)
