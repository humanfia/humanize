"""`hmz.coganchor.backends`: everything outside a driver needs to know about each CLI."""

from __future__ import annotations

import base64
import json
import os
import re
import time
import tomllib
from pathlib import Path

import pytest

from hmz.coganchor import backends
from hmz.coganchor._internal import settings
from hmz.coganchor._internal.model.accounts import AUTO, Asked, Model, Way
from hmz.coganchor.backends import Profile

# --- the table -------------------------------------------------------------------------------


@pytest.mark.parametrize("sign", backends.SIGNS, ids=lambda one: one.says)
def test_every_shared_sign_is_a_fault_and_a_pattern(sign: backends.Sign) -> None:
    assert sign.fault in backends.FAULTS
    re.compile(sign.says)


def test_a_bundle_fingerprint_must_be_a_pattern() -> None:
    assert backends.Bundled("cli.js", re.escape("VERSION:")).digest == ""
    with pytest.raises(ValueError, match="must be a pattern"):
        backends.Bundled("cli.js", "unclosed(")


# --- names -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("claude", "claude"),
        ("claude-code", "claude"),
        ("antigravity", "agy"),
        ("grokbuild", "grok"),
        ("minimax-code", "mcode"),
        ("cursor-cli", "cursor-agent"),
        ("devin-cli", "devin"),
    ],
)
def test_named_by_any_alias(said: str, name: str) -> None:
    found = backends.named(said)
    assert found is not None
    assert found.name == name


@pytest.mark.parametrize("said", ["", "Claude", "nobody"])
def test_named_nothing(said: str) -> None:
    assert backends.named(said) is None


def _profile(**given: object) -> Profile:
    fields: dict[str, object] = {
        "name": "x",
        "aliases": ("x",),
        "home_var": "X_HOME",
        "home_dir": ".x",
        "logs": ("logs/{ident}.jsonl",),
        "efforts": ("high", "low"),
    }
    return Profile(**(fields | given))  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize(
    ("given", "effort", "takes"),
    [
        ({}, "high", True),
        ({}, "", True),
        ({}, AUTO, True),
        ({}, "medium", False),
        ({}, "swarmhigh", False),
        ({"swarms": True}, "swarmhigh", True),
        ({"swarms": True}, "swarm", True),
        ({"beyond": ("ultra",)}, "ultra", True),
        ({"efforts": ()}, "anything", True),
        ({"efforts": ("as configured",)}, "anything", True),
    ],
)
def test_takes(given: dict[str, object], effort: str, takes: bool) -> None:
    assert _profile(**given).takes(effort) is takes


@pytest.mark.parametrize(
    ("encodes", "ident"), [(False, r"run\[12]*?"), (True, r"team/run\[12]*?")]
)
def test_logged_matches_only_the_sessions_filename(
    encodes: bool, ident: str, tmp_path: Path
) -> None:
    spelled = (
        base64.urlsafe_b64encode(ident.encode()).decode().rstrip("=")
        if encodes
        else ident
    )
    log = tmp_path / "logs" / f"{spelled}.jsonl"
    log.parent.mkdir()
    log.touch()
    (log.parent / r"run\1-other.jsonl").touch()

    (pattern,) = _profile(encodes=encodes).logged(ident)

    assert list(tmp_path.glob(pattern)) == [log]


def test_mcode_names_a_session_in_base64() -> None:
    profile = backends.named("mcode")
    assert profile is not None
    encoded = base64.urlsafe_b64encode(b"s-1").decode().rstrip("=")
    assert all(encoded in one for one in profile.logged("s-1"))


# --- homes -------------------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    held = tmp_path / "home"
    held.mkdir()
    monkeypatch.setenv("HOME", str(held))
    monkeypatch.delenv("X_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return held


def test_directory_defaults_under_the_home(home: Path) -> None:
    assert _profile().directory() == home / ".x"


def test_directory_moved_by_its_variable(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("X_HOME", "/moved")
    assert _profile().directory() == Path("/moved")
    assert _profile(home_in="x").directory() == Path("/moved/x")


def test_directory_read_from_a_turns_own_environment(home: Path) -> None:
    profile = _profile()
    assert profile.directory({"X_HOME": "/theirs"}) == Path("/theirs")
    assert profile.directory({"HOME": "/elsewhere"}) == Path("/elsewhere/.x")
    assert profile.directory({}) == home / ".x"


def test_litellm_keeps_its_conversations_in_the_state_home(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    litellm = backends.named("litellm")
    assert litellm is not None
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert litellm.directory() == home / ".local/state/hmz/litellm"
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "st"))
    assert litellm.directory() == home / "st/hmz/litellm"
    # A relative one is no XDG directory at all.
    monkeypatch.setenv("XDG_STATE_HOME", "st")
    assert litellm.directory() == home / ".local/state/hmz/litellm"


def test_configuration(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert Profile.configuration() == home / ".config"
    monkeypatch.setenv("XDG_CONFIG_HOME", "/cfg")
    assert Profile.configuration() == Path("/cfg")


def test_credentials_under_three_roots(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "/cfg")
    profile = _profile(creds=("auth.json", "~/.x.json", "config/x/auth.json"))
    assert profile.credentials() == (
        (str(home / ".x" / "auth.json"), "home/auth.json"),
        (str(home / ".x.json"), "user/.x.json"),
        ("/cfg/x/auth.json", "config/x/auth.json"),
    )


def test_kept_maps_each_session_path_into_humanizes_own(
    home: Path, tmp_path: Path
) -> None:
    profile = _profile(sessions=("sessions", "index.jsonl"))
    at = tmp_path / "kept"
    assert profile.kept(at) == (
        (str(home / ".x" / "sessions"), str(at / "x" / "sessions")),
        (str(home / ".x" / "index.jsonl"), str(at / "x" / "index.jsonl")),
    )


def test_kept_also_spells_a_linked_home_with_the_link_followed(
    home: Path, tmp_path: Path
) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (home / ".x").symlink_to(real)
    profile = _profile(sessions=("sessions",))
    instead = str(tmp_path / "kept" / "x" / "sessions")
    assert profile.kept(tmp_path / "kept") == (
        (str(home / ".x" / "sessions"), instead),
        (str(real.resolve() / "sessions"), instead),
    )


@pytest.mark.parametrize("given", [{"told": True}, {}])
def test_kept_nothing_for_a_told_backend_or_one_without_sessions(
    home: Path, tmp_path: Path, given: dict[str, object]
) -> None:
    assert _profile(**given).kept(tmp_path) == ()


# --- accounts ----------------------------------------------------------------------------------


def test_accounts_and_hushes() -> None:
    profile = _profile(
        ways=(
            Way(
                "key",
                "a key",
                asks=(Asked("MOONSHOT_API_KEY", "key?", secret=True),),
                sets=(("USE_IT", "1"),),
            ),
        ),
        ambient=("X_BASE_URL",),
    )
    assert profile.accounts() == {"MOONSHOT_API_KEY", "USE_IT", "X_BASE_URL"}
    assert profile.hushes() == {
        "MOONSHOT_API_KEY",
        "KIMI_API_KEY",
        "USE_IT",
        "X_BASE_URL",
    }


@pytest.mark.parametrize(
    ("variable", "alike"),
    [
        ("GOOGLE_API_KEY", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
        ("OPENAI_API_BASE", ("OPENAI_BASE_URL", "OPENAI_API_BASE")),
        ("SOMETHING_ELSE", ("SOMETHING_ELSE",)),
    ],
)
def test_alike(variable: str, alike: tuple[str, ...]) -> None:
    assert backends.alike(variable) == alike


def test_alike_names_each_credential_in_one_group() -> None:
    names = [name for group in backends.ALIKE for name in group]
    assert len(names) == len(set(names))


def test_serves_respells_an_account_for_another_backend() -> None:
    assert backends.serves({"ANTHROPIC_API_KEY": "k"}, "claude") == {
        "ANTHROPIC_API_KEY": "k"
    }


@pytest.mark.parametrize(
    ("env", "backend"),
    [
        ({"ANTHROPIC_API_KEY": "k"}, "nobody"),
        ({}, "claude"),
        ({"NOBODY_READS_THIS": "k"}, "claude"),
    ],
)
def test_serves_nothing_it_cannot_carry(env: dict[str, str], backend: str) -> None:
    assert backends.serves(env, backend) is None


@pytest.mark.parametrize("backend", ["opencode", "mimo"])
@pytest.mark.parametrize("address", ["OPENAI_BASE_URL", "OPENAI_API_BASE"])
def test_serves_no_openai_address_to_a_backend_of_openais_models_alone(
    backend: str, address: str
) -> None:
    env = {"OPENAI_API_KEY": "k", address: "https://plan.example/v1"}

    assert backends.serves(env, backend) is None
    assert backends.serves(env, "codex") is not None
    assert backends.serves({"OPENAI_API_KEY": "k"}, backend) == {"OPENAI_API_KEY": "k"}


def test_serves_an_anthropic_address_wherever_it_is_read() -> None:
    env = {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": "https://gate.example"}

    for backend in ("claude", "omp", "opencode", "mimo"):
        assert backends.serves(env, backend) == env


# --- hosts -------------------------------------------------------------------------------------


def test_reachable_is_the_profiles_hosts_alone_by_default() -> None:
    claude = backends.named("claude")
    assert claude is not None
    assert backends.reachable(claude, {}) == claude.hosts


@pytest.mark.parametrize(
    ("value", "host"),
    [
        ("https://gw.example/v1", "gw.example"),
        ("https://GW.Example.:8443/v1", "gw.example:8443"),
        ("gw.example", "gw.example"),
        ("http://[::1]:9000", "[::1]:9000"),
    ],
)
def test_reachable_follows_an_accounts_endpoint(value: str, host: str) -> None:
    profile = _profile(endpoint="X_BASE_URL", ambient=("X_BASE_URL",), hosts=("api.x",))
    assert backends.reachable(profile, {"X_BASE_URL": value}) == ("api.x", host)


@pytest.mark.parametrize("value", ["", "   ", "https://", "http://bad:port"])
def test_reachable_ignores_a_value_naming_no_host(value: str) -> None:
    profile = _profile(endpoint="X_BASE_URL", hosts=("api.x",))
    assert backends.reachable(profile, {"X_BASE_URL": value}) == ("api.x",)


def test_reachable_names_each_host_once() -> None:
    profile = _profile(
        endpoint="X_BASE_URL", ambient=("X_AUTH_HOST",), hosts=("api.x",)
    )
    said = {"X_BASE_URL": "https://api.x/", "X_AUTH_HOST": "auth.x"}
    assert backends.reachable(profile, said) == ("api.x", "auth.x")


@pytest.mark.parametrize(
    "search",
    [
        "KIMI_SEARCH_BASE_URL",
        "MOONSHOT_SEARCH_BASE_URL",
        "STENCIL_SEARCH_URL",
        "STENCIL_SPOTLIGHT_URL",
    ],
)
def test_reachable_leaves_out_where_a_search_is_asked(search: str) -> None:
    model = "STENCIL_CLOUD_URL"
    profile = _profile(ambient=(model, search), hosts=("api.x",))
    said = {model: "https://model.example", search: "https://search.example"}
    assert backends.reachable(profile, said) == ("api.x", "model.example")


def test_reachable_follows_a_switch_onto_a_cloud() -> None:
    claude = backends.named("claude")
    assert claude is not None
    found = backends.reachable(
        claude, {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1"}
    )
    # Membership of a tuple of hosts, which CodeQL reads as a URL substring check.
    assert {"bedrock-runtime.eu-west-1.amazonaws.com"} <= set(found)
    defaulted = backends.reachable(claude, {"CLAUDE_CODE_USE_BEDROCK": "1"})
    assert {"bedrock-runtime.us-east-1.amazonaws.com"} <= set(defaulted)


def test_reachable_refuses_a_region_that_is_not_a_label() -> None:
    claude = backends.named("claude")
    assert claude is not None
    found = backends.reachable(
        claude, {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "evil.com/x"}
    )
    assert not any("amazonaws" in one for one in found)


# --- failures ----------------------------------------------------------------------------------

#: What coganchor says where it cannot put a plain turn's fence up, and a native turn's.
_UNFENCED = "coganchor cog: this machine cannot fence a program: it has no bwrap"
_UNFENCED_NATIVE = (
    "hmz internal fence: this machine cannot fence a program: it has no bwrap"
)


@pytest.mark.parametrize(
    ("said", "status", "fault"),
    [
        ((), 126, "missing"),
        # A fence bubblewrap left capabilities in is the machine's sandbox.
        (
            ("coganchor cog: bubblewrap did not drop the fence's capabilities",),
            126,
            "sandboxed",
        ),
        ((), 127, "missing"),
        ((_UNFENCED,), 126, "sandboxed"),
        ((_UNFENCED_NATIVE,), 126, "sandboxed"),
        ((_UNFENCED,), 127, "missing"),
        ((), -9, "killed"),
        ((), 137, "killed"),
        (("HTTP 429 Too Many Requests",), 1, "throttled"),
        ((b"Rate limit reached",), 1, "throttled"),
        (("You have exceeded your quota",), 1, "spent"),
        (("401 Unauthorized",), 1, "refused"),
        (("Error: model not found",), 1, "retired"),
        (("database is locked",), 1, "contended"),
        (("read ECONNRESET",), 1, "dropped"),
        (("bwrap: setting up uid map: Permission denied",), 1, "sandboxed"),
        (("something nobody recognises",), 1, ""),
        ((None, ""), 1, ""),
        # The stream it complains on is read before the protocol stream.
        (("rate limit", "401"), 1, "throttled"),
    ],
)
def test_trouble(said: tuple[str | bytes | None, ...], status: int, fault: str) -> None:
    assert backends.trouble("claude", *said, status=status) == fault


def test_trouble_reads_the_journal_last() -> None:
    assert backends.trouble("agy", "terminated", journal="status 429") == "throttled"
    assert backends.trouble("agy", "401", journal="status 429") == "refused"


def test_agy_not_reaching_its_server_is_dropped() -> None:
    said = "There was a network issue connecting to the server, please try again."
    assert backends.trouble("agy", said) == "dropped"
    assert backends.trouble("claude", said) == ""


def test_trouble_reads_only_the_end_of_a_long_stream() -> None:
    said = "429 " + "x" * 10_000
    assert backends.trouble("claude", said) == ""


def test_trouble_for_an_unknown_backend_reads_the_shared_signs() -> None:
    assert backends.trouble("nobody", "429") == "throttled"


def test_trouble_reads_a_backends_own_signs_first() -> None:
    said = "couldn't set model: unknown model id"
    assert backends.trouble("grok", said) == "throttled"
    assert backends.trouble("claude", said) == "retired"
    assert backends.trouble("mcode", "Please sign in to MiniMax") == "refused"


#: How codex's app server files a failure it is trying again, whatever the failure was.
_RECONNECTING = {"responseStreamDisconnected": {"httpStatusCode": None}}


@pytest.mark.parametrize(
    ("said", "fault"),
    [
        (
            {"message": "stream disconnected before completion: error decoding body"},
            "dropped",
        ),
        (
            {"message": "Reconnecting... 5/5", "codexErrorInfo": _RECONNECTING},
            "dropped",
        ),
        # What it wraps is read first: a rate limit tried again is still a rate limit.
        (
            {
                "message": "Reconnecting... 2/5",
                "codexErrorInfo": _RECONNECTING,
                "additionalDetails": "rate limit exceeded: try again in 2s",
            },
            "throttled",
        ),
        # The provider's content filter, in the same sentence: refused, not the wire.
        (
            {
                "message": "stream disconnected before completion: Incomplete response"
                " returned, reason: content_filter"
            },
            "",
        ),
        (
            {
                "message": "Reconnecting... 1/5",
                "codexErrorInfo": _RECONNECTING,
                "additionalDetails": "stream disconnected before completion: Incomplete"
                " response returned, reason: content_filter",
            },
            "",
        ),
    ],
)
def test_trouble_reads_codexs_broken_stream_last(
    said: dict[str, object], fault: str
) -> None:
    assert backends.trouble("codex", json.dumps(said)) == fault


def test_journalled_reads_the_newest_recent_log(home: Path) -> None:
    agy = backends.named("agy")
    assert agy is not None
    logs = agy.directory() / "log"
    logs.mkdir(parents=True)
    older, newer = logs / "cli-1.log", logs / "cli-2.log"
    older.write_text("old 401", encoding="utf-8")
    newer.write_text("new 429", encoding="utf-8")
    long_ago = time.time() - 60
    os.utime(older, (long_ago, long_ago))
    assert backends.journalled("agy") == "new 429"
    os.utime(newer, (long_ago - 1, long_ago - 1))
    assert backends.journalled("agy") == "old 401"
    assert backends.journalled("agy", within=10) == ""


def test_journalled_reads_the_home_of_the_turns_environment(tmp_path: Path) -> None:
    agy = backends.named("agy")
    assert agy is not None
    theirs = tmp_path / "theirs"
    log = agy.directory({"HOME": str(theirs)}) / "cli.log"
    log.parent.mkdir(parents=True)
    log.write_text("429", encoding="utf-8")
    assert backends.journalled("agy", {"HOME": str(theirs)}) == "429"


@pytest.mark.parametrize("backend", ["claude", "nobody"])
def test_journalled_nothing_for_a_backend_without_a_log(
    home: Path, backend: str
) -> None:
    assert backends.journalled(backend) == ""


@pytest.mark.parametrize(
    ("backend", "said"),
    [
        ("agy", "install agy and put it on PATH"),
        ("antigravity", "install agy and put it on PATH"),
        ("nobody", "install nobody and put it on PATH"),
    ],
)
def test_installing_a_backend_nobody_wrote_the_install_of(
    backend: str, said: str
) -> None:
    assert backends.installing(backend) == said


def test_installing_a_known_backend_names_its_line() -> None:
    claude = backends.named("claude")
    assert claude is not None
    assert backends.installing("claude-code") == claude.installs != ""


# --- finding programs --------------------------------------------------------------------------


def _executable(at: Path, mode: int = 0o755) -> Path:
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("#!/bin/sh\n", encoding="utf-8")
    at.chmod(mode)
    return at


_NAME = "hmz-unit-test-no-such-cli"


@pytest.fixture
def path(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    held = tmp_path / "bin"
    held.mkdir()
    monkeypatch.setenv("PATH", str(held))
    return held


def test_program_on_path(path: Path) -> None:
    on = _executable(path / _NAME)
    assert backends.program(_NAME) == str(on)
    assert backends.elsewhere(_NAME) is None


def test_program_installed_where_path_does_not_look(path: Path, home: Path) -> None:
    there = _executable(home / ".local" / "bin" / _NAME)
    assert backends.program(_NAME) == str(there)
    assert backends.elsewhere(_NAME) == str(there)


def test_program_not_installed(path: Path) -> None:
    _executable(path.parent / "not-on-path" / _NAME)
    assert backends.program(_NAME) is None
    assert backends.elsewhere(_NAME) is None


def test_program_as_a_path(tmp_path: Path) -> None:
    runs = _executable(tmp_path / "runs")
    stays = _executable(tmp_path / "stays", 0o644)
    assert backends.program(str(runs)) == str(runs)
    assert backends.program(str(stays)) is None
    assert backends.program(str(tmp_path)) is None
    assert backends.elsewhere(str(runs)) is None


# --- reading -a --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "place", "backend", "model", "effort", "provider"),
    [
        ("claude/claude-opus-5", "", "claude", "claude-opus-5", "", ""),
        ("claude/claude-opus-5:high", "", "claude", "claude-opus-5", "high", ""),
        ("claude/claude-opus-5:auto", "", "claude", "claude-opus-5", "", ""),
        ("coder=codex/gpt-5:xhigh", "coder", "codex", "gpt-5", "xhigh", ""),
        (" coder = codex/gpt-5", "coder", "codex", "gpt-5", "", ""),
        ("claude@work/m:low", "", "claude", "m", "low", "work"),
        ("kimi/moonshot/kimi-k3:max", "", "kimi", "moonshot/kimi-k3", "max", ""),
        ("mcode/custom:gw/m", "", "mcode", "custom:gw/m", "", ""),
        (
            "a=cursor-agent/g[context=1m,reasoning_effort=high]",
            "a",
            "cursor-agent",
            "g[context=1m,reasoning_effort=high]",
            "",
            "",
        ),
        ("cursor-agent/g[context=1m]", "", "cursor-agent", "g[context=1m]", "", ""),
    ],
)
def test_read(
    spec: str, place: str, backend: str, model: str, effort: str, provider: str
) -> None:
    name, profile, *rest = backends.read(spec)
    assert (name, profile.name, *rest) == (place, backend, model, effort, provider)


@pytest.mark.parametrize(
    ("spec", "why"),
    [
        ("1bad=claude/m", "not a place a flow could declare"),
        ("claude/m,codex/n", "expected one agent"),
        ("cursor-agent/g[x=1],y", "expected one agent"),
        ("claude@/m", "expected an account"),
        ("nobody/m", "unknown CLI 'nobody'; see the CLI reference"),
        ("claude", "missing model"),
        ("claude:high", "missing model"),
        ("claude/ :high", "missing model"),
    ],
)
def test_read_refuses(spec: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        backends.read(spec)


# --- added CLIs --------------------------------------------------------------------------------


def test_nothing_added_is_the_built_in_backends_alone() -> None:
    assert backends.speaking() == {}
    assert [one.name for one in backends.profiles()] == [
        one.name for one in backends.harnesses()
    ]
    assert backends.declared("my-agent") == ((), ())


def test_remember_makes_a_backend_of_an_added_cli() -> None:
    assert backends.remember("", ["/opt/bin/my-agent", "--acp", " "]) == "my-agent"
    assert backends.speaking() == {"my-agent": ("/opt/bin/my-agent", "--acp")}
    added = backends.named("my-agent")
    assert added is not None
    assert added in backends.profiles()
    assert added.efforts == ("as configured",)
    assert added.takes("anything")
    assert added.resumes
    assert added.forks
    assert backends.read("my-agent/whatever")[1] == added


def test_a_cli_added_under_a_name_a_harness_driver_claims_is_that_drivers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hmz.coganchor import harnessed

    def driver(id_: str, *aliases: str) -> harnessed.Described:
        return harnessed.Described(
            id=id_,
            name=id_,
            description="",
            aliases=aliases,
            agent_mixins=(),
            reflective=frozenset(),
            environment=False,
            origin="local",
            at=Path(id_),
        )

    added = ("mine", "aliased", "profiled", "broken", "broken-alias")
    settings.changes(lambda held: held.update(clis={one: [one] for one in added}))
    # A driver answering to `aliased`, whose profile answers to `profiled` as well, and one
    # called `broken`, answering to `broken-alias`, that will not load.
    monkeypatch.setattr(
        backends, "harnesses", lambda: (_profile(aliases=("x", "aliased", "profiled")),)
    )
    monkeypatch.setattr(
        harnessed,
        "described",
        lambda: {
            "x": driver("x", "aliased"),
            "broken": driver("broken", "broken-alias"),
        },
    )

    assert backends.unclaimed() == {"mine": ("mine",)}
    assert [one.name for one in backends.profiles()] == ["x", "mine"]
    # Kept for wherever no driver claims them, and none of those names added again.
    assert set(backends.speaking()) == set(added)
    for claimed in ("aliased", "profiled", "broken", "broken-alias"):
        with pytest.raises(ValueError, match="already a backend"):
            backends.remember("", [claimed])


@pytest.mark.parametrize(
    ("name", "command", "why"),
    [
        ("x", [], "needs a command"),
        ("x", ["  "], "needs a command"),
        ("", ["claude", "--acp"], "already a backend"),
        ("", ["/usr/bin/claude-code"], "already a backend"),
        ("other", ["my-agent"], "called what it runs"),
    ],
)
def test_remember_refuses(name: str, command: list[str], why: str) -> None:
    with pytest.raises(ValueError, match=why):
        backends.remember(name, command)
    assert backends.speaking() == {}


def test_remember_again_replaces_the_command_and_keeps_what_was_declared() -> None:
    settings.changes(
        lambda held: held.update(
            clis={
                "my-agent": {
                    "command": ["my-agent"],
                    "hosts": ["api.mine", " "],
                    "state": ["~/.mine"],
                }
            }
        )
    )
    assert backends.declared("my-agent") == (("api.mine",), ("~/.mine",))
    added = backends.named("my-agent")
    assert added is not None
    assert added.hosts == ("api.mine",)

    backends.remember("my-agent", ["my-agent", "--v2"])

    assert backends.speaking() == {"my-agent": ("my-agent", "--v2")}
    assert backends.declared("my-agent") == (("api.mine",), ("~/.mine",))


def test_declared_hosts_are_read_as_hosts_whether_written_as_urls_or_not(
    caplog: pytest.LogCaptureFixture,
) -> None:
    written = [
        "https://API.example.com/v1",
        "*.example.org",
        "gateway:8080",
        "2001:db8::1",
        "api.example.com",
        "https://",
    ]
    settings.changes(
        lambda held: held.update(
            clis={"my-agent": {"command": ["my-agent"], "hosts": written}}
        )
    )
    hosts = ("api.example.com", "*.example.org", "gateway:8080", "2001:db8::1")
    assert backends.declared("my-agent") == (hosts, ())
    assert "'https://' names no host" in caplog.text

    settings.changes(
        lambda held: held.update(
            clis={"my-agent": {"command": ["my-agent"], "hosts": ["https://"]}}
        )
    )
    assert backends.declared("my-agent") == ((), ())

    # Read as hosts, but written back as the person wrote them.
    backends.remember("my-agent", ["my-agent", "--v2"])
    assert settings.read()["clis"]["my-agent"]["hosts"] == ["https://"]


def test_forget_takes_an_added_cli_away() -> None:
    settings.changes(lambda held: held.update(other=1))
    backends.remember("my-agent", ["my-agent"])
    backends.remember("their-agent", ["their-agent"])
    assert backends.forget("my-agent")
    assert not backends.forget("my-agent")
    assert backends.speaking() == {"their-agent": ("their-agent",)}
    assert backends.named("my-agent") is None
    assert settings.read()["other"] == 1


@pytest.mark.parametrize(
    "clis",
    [
        "not a map",
        {"bad": "not a list", "empty": [], "also": {"command": "nope"}},
    ],
)
def test_speaking_reads_a_hand_edited_file_forgivingly(clis: object) -> None:
    settings.changes(lambda held: held.update(clis=clis))
    assert backends.speaking() == {}


def test_a_mistyped_key_and_a_lone_host_are_read_fixed_and_written_fixed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    at = settings.where()
    at.write_text(
        at.read_text(encoding="utf-8")
        + '\n[clis.my-agent]\ncomand = ["my-agent", "--acp"]\nhost = "api.mine"\n'
        'state = "~/.mine"\n',
        encoding="utf-8",
    )
    written = at.read_text(encoding="utf-8")

    assert backends.speaking() == {"my-agent": ("my-agent", "--acp")}
    assert backends.declared("my-agent") == (("api.mine",), ("~/.mine",))
    assert backends.broken("my-agent") is None
    # Read fixed, and the file left as it is: no read writes it.
    assert at.read_text(encoding="utf-8") == written

    with caplog.at_level("INFO", logger="hmz.coganchor._internal.settings"):
        backends.remember("their-agent", ["their-agent"])
    assert tomllib.loads(at.read_text(encoding="utf-8"))["clis"]["my-agent"] == {
        "command": ["my-agent", "--acp"],
        "hosts": ["api.mine"],
        "state": ["~/.mine"],
    }
    assert "'host' renamed to 'hosts'" in caplog.text
    assert "'~/.mine' made a list" in caplog.text


@pytest.mark.parametrize(
    ("entry", "why"),
    [
        ("my-agent --acp", r"expected a command as a list"),
        (
            {"command": "my-agent --acp"},
            r"command must be a list, such as \['my-agent', '--acp'\]",
        ),
        ({"command": "my-agent 'unclosed"}, r"command must be a list(;|$)"),
        ({"command": []}, "command must be a non-empty list"),
        ({"hosts": ["api.mine"]}, "command must be a non-empty list"),
        ({"command": ["my-agent"], "notes": "x"}, "unknown key 'notes'"),
        ({"command": ["my-agent"], "hosts": {"a": 1}}, "hosts must be a list"),
    ],
)
def test_an_entry_that_cannot_be_fixed_is_ignored_and_refused_by_name(
    entry: object, why: str, caplog: pytest.LogCaptureFixture
) -> None:
    settings.changes(lambda held: held.update(clis={"my-agent": entry}))
    assert backends.speaking() == {}
    said = backends.broken("my-agent")
    assert said is not None
    assert said.startswith(f"clis.my-agent in {settings.where()}: ")
    assert re.search(why, said)
    assert re.search(why, caplog.text)
    with pytest.raises(ValueError, match=why):
        backends.read("my-agent/m")
    assert settings.read()["clis"]["my-agent"] == entry


def test_broken_is_none_for_a_name_nothing_was_written_under() -> None:
    assert backends.broken("my-agent") is None
    backends.remember("my-agent", ["my-agent"])
    assert backends.broken("my-agent") is None


def test_speaking_reads_an_unreadable_file_as_nothing_added() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text("clis = [unclosed\n", encoding="utf-8")
    assert backends.speaking() == {}


def test_speaking_sees_a_change_made_since_it_last_read() -> None:
    backends.remember("my-agent", ["my-agent"])
    assert "my-agent" in backends.speaking()
    settings.where().write_text(
        'clis.their-agent = ["their-agent", "--x"]\n', encoding="utf-8"
    )
    assert backends.speaking() == {"their-agent": ("their-agent", "--x")}


def test_speaking_reads_another_homes_file_afresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = {"one": 'clis.aaa-agent = ["aaa"]\n', "two": 'clis.bbb-agent = ["bbb"]\n'}
    for name, text in said.items():
        at = tmp_path / name / "hmz" / "settings.toml"
        at.parent.mkdir(parents=True)
        at.write_text(text, encoding="utf-8")
        # The same size and the same moment: only the path tells the two apart.
        os.utime(at, ns=(1_000_000_000, 1_000_000_000))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "one"))
    assert backends.speaking() == {"aaa-agent": ("aaa",)}
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "two"))
    assert backends.speaking() == {"bbb-agent": ("bbb",)}


def test_a_model_is_a_name_and_its_efforts() -> None:
    assert Model("m", ("high",)) == Model("m", ("high",), swarms=False)
    assert Model("m", ()) != Model("m", (), swarms=True)
