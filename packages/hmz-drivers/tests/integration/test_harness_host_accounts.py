"""What the environment of a CLI holds under an account, whatever is exported beside it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from tests.support import doubles_agents
from tests.support.harness_owner import BUILTIN, Owner
from tests.support.harness_talk import Talk, agent

if TYPE_CHECKING:
    from pathlib import Path

#: A host nobody's account names.
ELSEWHERE = "https://elsewhere.example/v1"

#: Where each CLI would send a key.
ADDRESSES = ("ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "XAI_BASE_URL")

KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_OAUTH_TOKEN", "OPENAI_API_KEY", "XAI_API_KEY")


def _started(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    harness: str,
    model: str,
    account: dict[str, Any] | None,
) -> dict[str, str | None]:
    """The addresses and keys the CLI of a turn was started with, every address exported."""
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
    calls = held.calls(harness)
    assert calls, why
    assert all(one.env == calls[-1].env for one in calls)
    return calls[-1].env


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
) -> None:
    """REQ-HRNDRV-040."""
    account = {"way": way, "env": {key: "sk-of-the-account"}}
    env = _started(tmp_path, monkeypatch, harness, model, account)

    assert env[key] == "sk-of-the-account"
    assert env[without] is None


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
