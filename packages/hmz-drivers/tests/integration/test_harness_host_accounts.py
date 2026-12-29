"""What the environment of a CLI holds under an account, whatever is exported beside it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from tests.support import doubles_agents

from ..support.harness_owner import BUILTIN, Owner
from ..support.harness_talk import Talk, agent

if TYPE_CHECKING:
    from pathlib import Path

#: A host nobody's account names.
ELSEWHERE = "https://elsewhere.example/v1"

#: The keys omp reads that an address other than the vendor's may lead, each with every variable
#: that names one.
LED = {
    "AIAND_API_KEY": ("AIAND_BASE_URL",),
    "AZURE_OPENAI_API_KEY": ("AZURE_OPENAI_BASE_URL", "AZURE_OPENAI_RESOURCE_NAME"),
    "BIFROST_API_KEY": ("BIFROST_BASE_URL",),
    "FUGU_API_KEY": ("FUGU_BASE_URL",),
    "KIMI_API_KEY": (
        "KIMI_CODE_BASE_URL",
        "KIMI_SEARCH_BASE_URL",
        "MOONSHOT_SEARCH_BASE_URL",
    ),
    "KIMI_CODE_GLOBAL_API_KEY": ("KIMI_CODE_BASE_URL",),
    "KIMI_SEARCH_API_KEY": ("KIMI_SEARCH_BASE_URL",),
    "LITELLM_API_KEY": ("LITELLM_BASE_URL",),
    "LLAMA_CPP_API_KEY": ("LLAMA_CPP_BASE_URL",),
    "LM_STUDIO_API_KEY": ("LM_STUDIO_BASE_URL",),
    "MODAL_PROXY_TOKEN": ("MODAL_BASE_URL",),
    "MOONSHOT_API_KEY": ("MOONSHOT_BASE_URL",),
    "MOONSHOT_SEARCH_API_KEY": ("MOONSHOT_SEARCH_BASE_URL",),
    "OLLAMA_API_KEY": ("OLLAMA_BASE_URL", "OLLAMA_HOST"),
    "OTARI_API_KEY": ("OTARI_BASE_URL",),
    "SAKANA_API_KEY": ("SAKANA_BASE_URL",),
    "STENCIL_API_KEY": (
        "STENCIL_CLOUD_URL",
        "STENCIL_SEARCH_URL",
        "STENCIL_SPOTLIGHT_URL",
    ),
    "TYPESAFE_API_KEY": ("TYPESAFE_BASE_URL",),
}

#: Where each CLI would send a key.
ADDRESSES = sorted(
    {
        "ANTHROPIC_BASE_URL",
        "OPENAI_BASE_URL",
        "XAI_BASE_URL",
        *(one for led in LED.values() for one in led),
    }
)

KEYS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_OAUTH_TOKEN",
    "OPENAI_API_KEY",
    "XAI_API_KEY",
    *LED,
)

#: Those that read an account's own file only where a supervisor answers for it, and what each says
#: where there is none. OpenCode is asked its version first, and does not pass on why it said none.
SUPERVISED = {
    "opencode": "Cannot determine the installed OpenCode version",
    "mimo": "nothing could supervise it",
}


def _asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    model: str,
    account: dict[str, Any] | None,
) -> tuple[list[dict[str, str | None]], str]:
    """The addresses and keys of each start of the CLI, every address exported, and its refusal."""
    held = doubles_agents.standins(tmp_path, monkeypatch, *ADDRESSES, *KEYS)
    held.install(harness, "note()\nsys.exit(1)")
    for name in ADDRESSES:
        monkeypatch.setenv(name, ELSEWHERE)
    for name in KEYS:
        monkeypatch.setenv(name, "sk-exported")
    named = None if account is None else {"cli": harness, "name": "mine", **account}
    # Mimocode's own memory is kept out of a turn only where a run keeps its sessions.
    asks = agent(harness=harness, model=model, effort="", account=named, memory=True)
    with Owner(BUILTIN / harness) as owner:
        why = Talk(owner, tmp_path, agent=asks).start(prompt="hello").refused()
    return [one.env for one in held.calls(harness)], str(why)


def _started(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    model: str,
    account: dict[str, Any] | None,
) -> dict[str, str | None]:
    """The addresses and keys the CLI of a turn was started with."""
    calls, why = _asked(tmp_path, monkeypatch, harness, model, account)
    assert calls, why
    assert all(one == calls[-1] for one in calls)
    return calls[-1]


@pytest.mark.parametrize(
    ("harness", "model", "way", "key", "without"),
    [
        ("omp", "xai/grok-4", "xai-key", "XAI_API_KEY", "XAI_BASE_URL"),
        (
            "omp",
            "anthropic/claude-sonnet-4-5",
            "anthropic-key",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_BASE_URL",
        ),
        (
            "omp",
            "anthropic/claude-sonnet-4-5",
            "anthropic-token",
            "ANTHROPIC_OAUTH_TOKEN",
            "ANTHROPIC_BASE_URL",
        ),
        (
            "opencode",
            "openai/gpt-5",
            "openai-key",
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
        ),
        ("mimo", "openai/gpt-5", "openai-key", "OPENAI_API_KEY", "OPENAI_BASE_URL"),
        (
            "opencode",
            "anthropic/claude-sonnet-4-5",
            "anthropic-key",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_BASE_URL",
        ),
        (
            "mimo",
            "anthropic/claude-sonnet-4-5",
            "anthropic-key",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_BASE_URL",
        ),
    ],
)
def test_an_account_s_key_is_led_to_no_other_address(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    model: str,
    way: str,
    key: str,
    without: str,
    supervises: bool,
) -> None:
    """REQ-HRNDRV-040: led to none at all where nothing supervises what reads it so."""
    account = {"way": way, "env": {key: "sk-of-the-account"}}
    if harness in SUPERVISED and not supervises:
        calls, why = _asked(tmp_path, monkeypatch, harness, model, account)
        assert SUPERVISED[harness] in why
        assert not calls
        return
    env = _started(tmp_path, monkeypatch, harness, model, account)

    assert env[key] == "sk-of-the-account"
    assert env[without] is None


@pytest.mark.parametrize("key", LED)
def test_no_key_of_omp_s_is_led_to_an_exported_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    """Every other of the `{account:variables}` of protocol/harnessdriver is removed."""
    account = {"way": "env", "env": {key: "sk-of-the-account"}}
    env = _started(tmp_path, monkeypatch, "omp", "xai/grok-4", account)

    assert env[key] == "sk-of-the-account"
    assert {name: env[name] for name in LED[key]} == dict.fromkeys(LED[key])
    # Nor does another's stay to be sent to its vendor without the address it goes with.
    assert [name for name in LED if name != key and env[name] is not None] == []


@pytest.mark.parametrize(
    ("way", "said", "exported"),
    [
        # Sent to the account's own gateway, in place of the account's key where it says so.
        (
            "env",
            {
                "ANTHROPIC_API_KEY": "sk-of-the-account",
                "ANTHROPIC_BASE_URL": "https://mine.example",
            },
            {"ANTHROPIC_CUSTOM_HEADERS": "X-Api-Key: sk-exported"},
        ),
        # Read before the account's location, and in place of its sign-in.
        (
            "vertex",
            {"GOOGLE_CLOUD_PROJECT": "mine", "GOOGLE_CLOUD_LOCATION": "us-central1"},
            {
                "GOOGLE_VERTEX_LOCATION": "elsewhere",
                "GOOGLE_CLOUD_ACCESS_TOKEN": "exported",
                "CLOUDSDK_AUTH_ACCESS_TOKEN": "exported",
            },
        ),
    ],
)
def test_nothing_exported_is_read_before_what_an_account_of_omp_s_says(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    way: str,
    said: dict[str, str],
    exported: dict[str, str],
) -> None:
    """The same, of what is no key and no address."""
    held = doubles_agents.standins(tmp_path, monkeypatch, *said, *exported)
    held.install("omp", "note()\nsys.exit(1)")
    for name, value in exported.items():
        monkeypatch.setenv(name, value)
    account = {"cli": "omp", "name": "mine", "way": way, "env": said}
    asks = agent(harness="omp", model="any/model", effort="", account=account)
    with Owner(BUILTIN / "omp") as owner:
        why = Talk(owner, tmp_path, agent=asks).start(prompt="hello").refused()

    calls = [one.env for one in held.calls("omp")]
    assert calls, str(why)
    assert {**said, **dict.fromkeys(exported)}.items() <= calls[-1].items()


def test_an_account_that_names_an_address_goes_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-040: an account that names an address."""
    said = {
        "XAI_API_KEY": "sk-of-the-account",
        "XAI_BASE_URL": "https://mine.example/v1",
    }
    account = {"way": "env", "env": said}
    env = _started(tmp_path, monkeypatch, "omp", "xai/grok-4", account)

    assert said.items() <= env.items()


def test_no_account_goes_where_the_exported_address_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REQ-HRNDRV-040: no account."""
    env = _started(tmp_path, monkeypatch, "opencode", "openai/gpt-5", None)

    assert env["OPENAI_BASE_URL"] == ELSEWHERE
    assert env["OPENAI_API_KEY"] == "sk-exported"
