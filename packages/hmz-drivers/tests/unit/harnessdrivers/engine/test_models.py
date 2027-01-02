"""`_engine.models`: what each backend runs, asked of it, and as the owner says it.

Asking starts a coding agent, so every test that asks answers in place of the agent:
`_engine.launch.run` is replaced by a fake that never starts anything, and an endpoint
is answered by a fake opener that never reaches a socket.
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import types
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import pytest

from hmz.drivers._internal.model.accounts import Model
from hmz.harnessdrivers._engine import backends, launch, models, owned, providers
from tests.support.loopback import answering

from ....support.settled import writes

if TYPE_CHECKING:
    from collections.abc import Callable


class Ran:
    """What a fake backend was asked, and what it answers."""

    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = "") -> None:
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr
        self.argv: list[str] = []
        self.input = ""
        self.env: dict[str, str] = {}
        self.calls = 0

    def __call__(
        self, argv: list[str], **given: Any
    ) -> subprocess.CompletedProcess[str]:
        self.calls += 1
        self.argv = argv
        self.input = given.get("input") or ""
        self.env = given.get("env") or {}
        return subprocess.CompletedProcess(
            argv, self.returncode, self.stdout, self.stderr
        )


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Ran]:
    """Answers for the backend that is started, with every endpoint it could ask unset."""
    for profile in backends.harnesses():
        if profile.endpoint:
            monkeypatch.delenv(profile.endpoint, raising=False)

    def answering(stdout: str = "", returncode: int = 0, stderr: str = "") -> Ran:
        ran = Ran(stdout, returncode, stderr)
        monkeypatch.setattr(launch, "run", ran)
        return ran

    return answering


@pytest.fixture(autouse=True)
def _no_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    """No endpoint that whoever runs the suite has set: a test names the one it asks."""
    for profile in backends.profiles():
        if profile.endpoint:
            monkeypatch.delenv(profile.endpoint, raising=False)


def _asked(cli: str, provider: str = "") -> tuple[Model, ...]:
    """What a backend says it runs for one account, asked now."""
    profile = backends.named(cli)
    assert profile is not None
    found = models.listed(profile, provider)
    assert found is not None
    return tuple(found)


def test_a_process_nobody_owns_asks_no_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(owned, "_bound", None)
    with pytest.raises(OSError, match="nobody started this process"):
        _asked("claude")


def test_offered_for_an_unknown_backend_is_nothing() -> None:
    assert models.offered("nobody") == ()


def test_refuses_an_added_cli_that_cannot_be_asked(
    backend: Callable[..., Ran],
) -> None:
    writes(clis={"my-agent": ["my-agent"]})
    with pytest.raises(ValueError, match="no way of being asked"):
        _asked("my-agent")


def test_refuses_an_account_the_backend_does_not_have(
    backend: Callable[..., Ran],
) -> None:
    with pytest.raises(ValueError, match="no account called"):
        _asked("codex", "nobody-made-me")


def _claude_says(*answers: dict[str, Any]) -> str:
    lines = ["not json", json.dumps(["a list"]), json.dumps({"type": "other"})]
    lines += [
        json.dumps({"type": "control_response", "response": one}) for one in answers
    ]
    return "\n".join(lines) + "\n"


def test_claude_reads_its_control_response(backend: Callable[..., Ran]) -> None:
    ran = backend(
        _claude_says(
            {"request_id": "someone-else", "subtype": "error"},
            {
                "request_id": "models",
                "subtype": "success",
                "response": {
                    "models": [
                        {
                            "value": "opus",
                            "resolvedModel": "claude-opus-5[1m]",
                            "supportedEffortLevels": ["high", "low", "nonsense"],
                        },
                        {"value": "default", "resolvedModel": "claude-opus-5"},
                        {
                            "value": "my-alias",
                            "resolvedModel": "claude-sonnet-5",
                            "description": "Custom model from the environment",
                        },
                        {"value": "haiku", "supportedEffortLevels": ["nonsense"]},
                        "junk",
                    ]
                },
            },
        )
    )
    profile = backends.named("claude")
    assert profile is not None

    found = _asked("claude")

    # The rung it takes but never lists is kept on a ladder that was narrowed.
    assert found == (
        Model("claude-opus-5", ("ultracode", "high", "low")),
        Model("my-alias", profile.efforts),
        Model("haiku", ("ultracode",)),
    )
    assert ran.argv[1:] == [
        "-p",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--verbose",
    ]
    assert json.loads(ran.input)["request"] == {"subtype": "list_models"}


@pytest.mark.parametrize(
    ("said", "why"),
    [
        (
            _claude_says({"request_id": "models", "subtype": "error", "error": "nope"}),
            "nope",
        ),
        (_claude_says({"request_id": "models", "subtype": "error"}), "would not say"),
        ("nothing at all\n", "said nothing"),
    ],
)
def test_claude_refused_says_why(
    backend: Callable[..., Ran], said: str, why: str
) -> None:
    backend(said)
    with pytest.raises(ValueError, match=why):
        _asked("claude")


def test_kimi_reads_its_providers(backend: Callable[..., Ran]) -> None:
    backend(
        json.dumps(
            {
                "models": {
                    "kimi-k3": {"supportEfforts": ["max", "low"]},
                    "moonshot/other": {},
                }
            }
        )
    )
    profile = backends.named("kimi")
    assert profile is not None
    assert _asked("kimi-code") == (
        Model("kimi-k3", ("max", "low"), swarms=True),
        Model("moonshot/other", profile.efforts, swarms=True),
    )


def test_agy_reads_the_effort_off_the_name(backend: Callable[..., Ran]) -> None:
    backend(
        "gemini-3.7-flash-high  Gemini 3.7 Flash (High)\n"
        "gemini-4-neon-xhigh    Gemini 4 Neon (Extra High)\n"
        "gemini-4-neon-low      Gemini 4 Neon (Low)\n"
        "gemini-4-neon          Gemini 4 Neon\n"
        "claude-opus-5-5-max    Claude Opus 5.5 (Max)\n"
        "gemini-3-pro           Gemini 3 Pro\n"
        "gateway-model          gateway-model\n"
        "Unauthenticated\n"
        "\n"
    )
    assert _asked("antigravity") == (
        Model("gemini-3.7-flash-high", ("high",)),
        Model("gemini-4-neon-xhigh", ("xhigh",)),
        Model("gemini-4-neon-low", ("low",)),
        # A base name at the rungs its variants carry, hardest first.
        Model("gemini-4-neon", ("xhigh", "low")),
        Model("claude-opus-5-5-max", ("max",)),
        # And one with none listed at the three every model with variants has taken, rather
        # than at a `max` the picker would start it on and the model may refuse.
        Model("gemini-3-pro", ("high", "medium", "low")),
        Model("gateway-model", ()),
    )


@pytest.mark.parametrize("cli", ["opencode", "mimo"])
def test_opencode_and_mimo_read_provider_ids(
    backend: Callable[..., Ran], cli: str
) -> None:
    backend("Some banner\nanthropic/claude-opus-5 — 1M\nopenai/gpt-5\n\nwarning\n")
    assert [one.name for one in _asked(cli)] == [
        "anthropic/claude-opus-5",
        "openai/gpt-5",
    ]


@pytest.mark.parametrize("cli", ["dsh", "qwen"])
def test_an_advisory_backend_starts_nothing(
    backend: Callable[..., Ran], cli: str
) -> None:
    ran = backend()
    profile = backends.named(cli)
    assert profile is not None
    found = _asked(cli)
    assert found
    assert all(one.efforts == profile.efforts for one in found)
    assert ran.calls == 0


def test_litellm_reads_its_shipped_catalogue(
    backend: Callable[..., Ran], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = tmp_path / "litellm"
    package.mkdir()
    (package / "model_prices_and_context_window_backup.json").write_text(
        json.dumps(
            {
                "gpt-5": {
                    "litellm_provider": "openai",
                    "mode": "chat",
                    "supports_reasoning": True,
                },
                "anthropic/claude-opus-5": {
                    "litellm_provider": "anthropic",
                    "mode": "chat",
                },
                "gemini-3-pro": {
                    "litellm_provider": "vertex_ai-language-models",
                    "mode": "chat",
                },
                "text-embedding-3": {"litellm_provider": "openai", "mode": "embedding"},
                "somebody/else": {"litellm_provider": "nobody", "mode": "chat"},
                "sample_spec": "junk",
            }
        ),
        encoding="utf-8",
    )

    def found(name: str) -> types.SimpleNamespace:
        return types.SimpleNamespace(origin=str(package / "__init__.py"))

    monkeypatch.setattr(importlib.util, "find_spec", found)
    profile = backends.named("litellm")
    assert profile is not None
    assert _asked("litellm") == (
        Model("openai/gpt-5", profile.efforts),
        Model("anthropic/claude-opus-5", ()),
        Model("vertex_ai/gemini-3-pro", ()),
    )


def test_litellm_not_installed(
    backend: Callable[..., Ran], monkeypatch: pytest.MonkeyPatch
) -> None:
    def nowhere(name: str) -> None:
        return None

    monkeypatch.setattr(importlib.util, "find_spec", nowhere)
    with pytest.raises(ValueError, match="not installed"):
        _asked("litellm")


def test_a_backend_that_fails_says_its_last_line(
    backend: Callable[..., Ran],
) -> None:
    backend(returncode=3, stderr="starting\n  not signed in  \n")
    with pytest.raises(ValueError, match=r"codex exited 3: not signed in$"):
        _asked("codex")


def test_a_backend_that_fails_silently(backend: Callable[..., Ran]) -> None:
    backend(returncode=1)
    with pytest.raises(ValueError, match=r"grok exited 1$"):
        _asked("grok")


def test_names_each_model_once(backend: Callable[..., Ran]) -> None:
    backend("- grok-5\n- grok-5\n- grok-5-mini\n")
    assert [one.name for one in _asked("grok")] == ["grok-5", "grok-5-mini"]


class _Answer(io.BytesIO):
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class Endpoint:
    """Stands in for every endpoint: keeps what it was sent and answers `answer`."""

    def __init__(self) -> None:
        self.sent: list[urllib.request.Request] = []
        self.answer: object = None

    def open(self, asked: urllib.request.Request) -> _Answer:
        self.sent.append(asked)
        if isinstance(self.answer, Exception):
            raise self.answer
        return _Answer(json.dumps(self.answer).encode())


@pytest.fixture
def endpoint(monkeypatch: pytest.MonkeyPatch) -> Endpoint:
    held = Endpoint()

    def opening(
        _: urllib.request.OpenerDirector, asked: urllib.request.Request, **__: Any
    ) -> _Answer:
        return held.open(asked)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", opening)
    return held


def test_an_account_naming_an_endpoint_is_answered_by_it(
    backend: Callable[..., Ran],
    endpoint: Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran = backend()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gw.example/")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    endpoint.answer = {"data": [{"id": "gw-one"}, {"id": ""}, "junk", {"id": "gw-two"}]}
    profile = backends.named("claude")
    assert profile is not None

    assert _asked("claude") == (
        Model("gw-one", profile.efforts),
        Model("gw-two", profile.efforts),
    )
    assert ran.calls == 0
    (sent,) = endpoint.sent
    assert sent.full_url == "https://gw.example/v1/models"
    assert sent.get_header("Authorization") == "Bearer sk-test"


@pytest.mark.parametrize("host", ["127.0.0.1", "127.1", "0.0.0.0"])  # noqa: S104 -- called, not bound
def test_an_endpoint_of_this_machine_is_asked_past_any_proxy(
    backend: Callable[..., Ran], monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    """A proxy is handed the key of no endpoint of this machine, and is asked of every other."""
    backend()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    said = {"data": [{"id": "one"}]}
    with answering(said) as served, answering(said) as proxy:
        for name in ("http_proxy", "HTTP_PROXY"):
            monkeypatch.setenv(name, proxy.address)
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)

        monkeypatch.setenv(
            "ANTHROPIC_BASE_URL", served.address.replace("127.0.0.1", host)
        )
        assert [one.name for one in _asked("claude")] == ["one"]
        assert served.heard == [("/v1/models", "Bearer sk-test")]
        assert proxy.heard == []

        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://gw.example")
        assert [one.name for one in _asked("claude")] == ["one"]
        assert proxy.heard == [("http://gw.example/v1/models", "Bearer sk-test")]


def test_an_endpoint_with_its_version_is_asked_under_it(
    backend: Callable[..., Ran],
    endpoint: Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend()
    monkeypatch.setenv("OPENAI_BASE_URL", "http://gw.example/api/v1")
    endpoint.answer = {"data": [{"id": "q"}]}
    assert [one.name for one in _asked("qwen")] == ["q"]
    assert endpoint.sent[0].full_url == "http://gw.example/api/v1/models"
    assert endpoint.sent[0].get_header("Authorization") is None


@pytest.mark.parametrize(
    "answer",
    [urllib.error.URLError("down"), {"data": "nope"}, ["a list"], {"data": []}],
)
def test_an_endpoint_that_will_not_say_is_no_list_over_one_there_is(
    backend: Callable[..., Ran],
    endpoint: Endpoint,
    monkeypatch: pytest.MonkeyPatch,
    answer: object,
) -> None:
    ran = backend("- grok-shipped\n")
    grok = backends.named("grok")
    assert grok is not None
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "https://gw.example")
    endpoint.answer = answer

    assert models.listed(grok, kept=True) is None
    assert ran.calls == 0


def test_an_endpoint_that_will_not_say_asks_the_cli_for_a_new_account(
    backend: Callable[..., Ran],
    endpoint: Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend("- grok-shipped\n")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "https://gw.example")
    endpoint.answer = urllib.error.URLError("down")
    assert [one.name for one in _asked("grok")] == ["grok-shipped"]


def test_an_endpoint_that_is_not_http_asks_the_cli(
    backend: Callable[..., Ran],
    endpoint: Endpoint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend("- grok-shipped\n")
    monkeypatch.setenv("GROK_XAI_API_BASE_URL", "file:///etc")
    assert [one.name for one in _asked("grok")] == ["grok-shipped"]
    assert endpoint.sent == []


@pytest.mark.parametrize(
    ("host", "here"),
    [
        ("localhost", True),
        ("LocalHost", True),
        ("localhost.", True),
        ("api.localhost", True),
        ("127.0.0.1", True),
        ("127.8.8.8", True),
        ("127.1", True),
        ("2130706433", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("0.0.0.0", True),  # noqa: S104 -- no address is bound
        ("::", True),
        ("", False),
        ("notlocalhost", False),
        ("localhost.example", False),
        ("127.0.0.1.example", False),
        ("gw.example", False),
        ("10.0.0.1", False),
        ("::ffff:10.0.0.1", False),
        ("münchen.example", False),
    ],
)
def test_a_host_of_this_machine_is_known_however_it_is_spelled(
    host: str, here: bool
) -> None:
    assert models.on_this_machine(host) is here


def test_a_backend_is_asked_by_what_the_caller_runs_it_with(
    backend: Callable[..., Ran],
) -> None:
    kimi = backends.named("kimi")
    assert kimi is not None
    ran = backend("")
    own = Ran(json.dumps({"providers": {}, "models": {"kimi-k2": {"efforts": []}}}))
    found = models.listed(kimi, runs=own)
    assert found is not None
    assert (own.calls, ran.calls) == (1, 0)


@pytest.mark.parametrize("cli", ["claude", "opencode", "omp"])
def test_a_backend_is_asked_in_an_empty_directory_of_its_own(
    cli: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not in whatever directory the process asking stands in, nor left behind."""
    here = tmp_path / "here"
    here.mkdir()
    (here / "settings.json").write_text("{}")
    monkeypatch.chdir(here)
    seen: list[tuple[Path, list[str]]] = []

    def run(argv: list[str], **given: Any) -> subprocess.CompletedProcess[str]:
        where = Path(given["cwd"])
        seen.append((where, sorted(one.name for one in where.iterdir())))
        return subprocess.CompletedProcess(argv, 1, "", "not this time")

    profile = backends.named(cli)
    assert profile is not None
    with pytest.raises(ValueError, match="exited 1"):
        models.listed(profile, runs=run)

    assert seen
    for where, held in seen:
        assert held == []
        assert where.resolve() != here.resolve()
        assert not where.exists()


def test_a_backend_offers_what_the_owner_said_of_an_account() -> None:
    assert models.offered("claude") == ()
    providers.offers("claude", "work", [Model("ours", ("high",))])
    assert models.offered("claude-code", "work") == (Model("ours", ("high",)),)
    assert models.offered("claude") == ()
    providers.begins()
    assert models.offered("claude", "work") == ()
