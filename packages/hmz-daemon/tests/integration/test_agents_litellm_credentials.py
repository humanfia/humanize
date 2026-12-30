"""Whose key, organization and sign-in a turn of `LiteLLMAgent` is sent with.

litellm itself makes the call; no request leaves this machine.
"""

from __future__ import annotations

import enum
import json
import os
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Self

import litellm
import pytest

from hmz.coganchor.agents import Failed
from hmz.harnessdrivers.builtin.litellm import litellm_agent
from hmz.harnessdrivers.builtin.litellm.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)
from hmz.harnessdrivers.engine import backends
from tests.support.litellm_calls import KEY, agent, refusing

if TYPE_CHECKING:
    import httpx

#: What every credential of somebody else's in the environment has in it.
OTHER = "of-somebody-else"


@pytest.fixture(autouse=True)
def sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[httpx.Request]:
    """Each request a turn sent, with two AWS profiles there, of which `mine` is one."""
    keys = {"mine": "MINEKEY", "default": "DEFAULTKEY"}
    (tmp_path / "aws").write_text(
        "".join(
            f"[{name}]\naws_access_key_id = {key}\naws_secret_access_key = fake\n"
            for name, key in keys.items()
        )
    )
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "aws"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("ANTHROPIC_AWS_WORKSPACE_ID", "fake")
    return refusing(monkeypatch)


def _takes(held: LiteLLMAgent) -> str:
    """Takes a turn, which no provider here answers, and says what it failed with."""
    with pytest.raises(Failed) as failed:
        held.new()("hello")
    return str(failed.value)


def _alone(model: str) -> LiteLLMAgent:
    """An agent under no account."""
    return LiteLLMAgent(LiteLLMAgentConfig(model=model, effort=""))


def _said(sent: list[httpx.Request]) -> str:
    """All that the requests say, wherever they say it."""
    return str(
        [(one.url, one.headers.multi_items(), one.content.decode()) for one in sent]
    )


# ------------------------------------------------------------------------------ Amazon's


RUNTIME = ("converse/anthropic.claude-x", "invoke/anthropic.claude-3-x")
MANTLE = ("mantle/anthropic.claude-x", "mantle/openai.gpt-oss-120b")
CORE = "agentcore/arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/x"


@pytest.mark.parametrize("model", [*RUNTIME, *MANTLE, CORE])
def test_an_account_signs_as_its_own_aws_profile(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], model: str
) -> None:
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", f"token-{OTHER}")
    monkeypatch.setenv("ANTHROPIC_AWS_API_KEY", f"key-{OTHER}")

    _takes(agent(monkeypatch, "bedrock", model))

    assert sent
    for one in sent:
        assert one.headers["authorization"].startswith(
            "AWS4-HMAC-SHA256 Credential=MINEKEY/"
        )
    assert OTHER not in _said(sent)


def test_no_account_sends_the_token_exported_for_bedrock(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request]
) -> None:
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", f"token-{OTHER}")
    monkeypatch.setenv("AWS_REGION_NAME", "eu-west-1")

    _takes(_alone(f"bedrock/{RUNTIME[0]}"))

    (one,) = sent
    assert one.headers["authorization"] == f"Bearer token-{OTHER}"


# -------------------------------------------------------------------------------- a key's


#: Every variable that names a credential, an organization or a header beside a key.
BESIDE = {
    "OPENAI_ORGANIZATION": f"org-{OTHER}",
    "OPENAI_ORG_ID": f"org-id-{OTHER}",
    "OPENAI_PROJECT_ID": f"project-{OTHER}",
    "OPENAI_CUSTOM_HEADERS": (
        f"Authorization: Bearer key-{OTHER}\napi-key: key-{OTHER}\nX-Other: {OTHER}"
    ),
    "AZURE_OPENAI_AD_TOKEN": f"token-{OTHER}",
    "AZURE_CLIENT_ID": f"client-{OTHER}",
    "AZURE_USERNAME": f"user-{OTHER}",
    "AZURE_PASSWORD": f"password-{OTHER}",
}

#: The key each request of an account holds, by the header its provider takes it in.
HEADERS = ("authorization", "api-key", "x-api-key", "x-goog-api-key")


@pytest.mark.parametrize(
    "beside",
    [
        ("OPENAI_ORGANIZATION", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"),
        ("OPENAI_ORGANIZATION",),
        ("OPENAI_CUSTOM_HEADERS",),
        ("AZURE_OPENAI_AD_TOKEN",),
        ("AZURE_CLIENT_ID", "AZURE_USERNAME", "AZURE_PASSWORD"),
        tuple(BESIDE),
    ],
    ids="+".join,
)
@pytest.mark.parametrize(
    ("way", "model"),
    [
        ("openai-key", "gpt-4o"),
        ("openai-key", "gpt-5"),
        ("openai-key", "o3-pro"),
        ("openai-gateway", "stand-in"),
        ("openai-gateway", "o3-pro"),
        ("anthropic-gateway", "stand-in"),
        ("azure", "gpt-4o"),
        ("azure", "o3-mini"),
        ("azure", "o3-pro"),
        ("azure", "responses/gpt-5"),
        ("anthropic-key", "claude-sonnet-4-5"),
        ("gemini-key", "gemini-2.5-flash"),
        ("xai-key", "grok-4"),
        ("openrouter-key", "openai/gpt-4o"),
        ("deepseek-key", "deepseek-chat"),
        ("groq-key", "llama-3.3-70b"),
        ("mistral-key", "mistral-small"),
    ],
)
def test_an_account_s_key_is_sent_alone(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    way: str,
    model: str,
    beside: tuple[str, ...],
) -> None:
    for name in beside:
        monkeypatch.setenv(name, BESIDE[name])

    _takes(agent(monkeypatch, way, model))

    _goes_alone(sent)
    if way == "azure":
        assert sent[0].headers["api-key"] == KEY


@pytest.mark.parametrize(
    ("way", "model"),
    [
        ("openai-key", "gpt-4o"),
        ("openai-key", "o3-pro"),
        ("openai-gateway", "stand-in"),
        ("anthropic-gateway", "stand-in"),
        ("azure", "gpt-4o"),
        ("anthropic-key", "claude-sonnet-4-5"),
        ("gemini-key", "gemini-2.5-flash"),
        ("xai-key", "grok-4"),
        ("openrouter-key", "openai/gpt-4o"),
        ("deepseek-key", "deepseek-chat"),
        ("groq-key", "llama-3.3-70b"),
        ("mistral-key", "mistral-small"),
    ],
)
def test_a_key_goes_alone_where_litellm_calls_all_as_its_proxy(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], way: str, model: str
) -> None:
    """Told to, it calls every provider by OpenAI's client, at the address the call names."""
    for name, value in BESIDE.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("USE_LITELLM_PROXY", "true")
    monkeypatch.setenv("LITELLM_PROXY_API_BASE", f"https://{OTHER}.example")
    monkeypatch.setenv("LITELLM_PROXY_API_KEY", f"key-{OTHER}")

    _takes(agent(monkeypatch, way, model))

    _goes_alone(sent)


#: A model of each kind litellm calls apart, of the ways that give litellm no key to send.
KEYLESS = [
    ("vertex", "gemini-2.5-flash"),
    ("vertex", "1234567890"),
    ("vertex", "claude-sonnet-4-5"),
    ("vertex", "zai-org/glm-5-maas"),
    ("vertex", "openai/1234567890"),
    *(("bedrock", model) for model in (*RUNTIME, *MANTLE, CORE)),
    ("bedrock", "claude_platform/claude-sonnet-4-5"),
    ("bedrock", "agent/ABC/DEF"),
    ("bedrock", "responses/openai.gpt-5"),
]

#: Models litellm calls through OpenAI's Responses API, where it takes a proxy's address and key
#: from its variables, whatever the call names.
RESPONDING = [
    ("azure", "o3-pro"),
    ("azure", "gpt-5-pro-2025-10-06"),
    ("xai-key", "grok-4.20-multi-agent"),
]


def test_every_way_with_no_key_is_looked_at() -> None:
    assert {way for way, _ in KEYLESS} == {
        one.name
        for one in backends.LITELLM_WAYS
        if not any(asked.secret for asked in one.asks)
    }


@pytest.mark.parametrize(
    "named",
    [
        ("LITELLM_PROXY_API_BASE", "LITELLM_PROXY_API_KEY"),
        ("LITELLM_PROXY_API_KEY",),
        ("LITELLM_PROXY_API_BASE",),
    ],
    ids="+".join,
)
@pytest.mark.parametrize(("way", "model"), [*KEYLESS, *RESPONDING])
def test_nothing_is_sent_where_litellm_would_mix_its_proxy_with_an_account(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    google: Path,
    way: str,
    model: str,
    named: tuple[str, ...],
) -> None:
    """Neither the proxy's key to the account's provider, nor the account's to the proxy."""
    del google
    monkeypatch.setenv("USE_LITELLM_PROXY", "true")
    for name in named:
        monkeypatch.setenv(name, f"https://{OTHER}.example/{name}")

    said = _takes(agent(monkeypatch, way, model))

    assert sent == []
    assert "USE_LITELLM_PROXY" in said


@pytest.mark.parametrize("beside", ["LITELLM_PROXY_API_BASE", "LITELLM_PROXY_API_KEY"])
@pytest.mark.parametrize("model", ["responses/mine", "litellm_proxy/responses/mine"])
def test_nothing_is_sent_where_a_model_named_whole_asks_for_the_responses_api(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    model: str,
    beside: str,
) -> None:
    """Under an account of an address that says no protocol, whose turns name it themselves."""
    monkeypatch.setenv("USE_LITELLM_PROXY", "true")
    monkeypatch.setenv(beside, f"https://{OTHER}.example")

    said = _takes(agent(monkeypatch, "openai-gateway", model, LITELLM_GATEWAY_API=""))

    assert sent == []
    assert "USE_LITELLM_PROXY" in said


def _goes_alone(sent: list[httpx.Request]) -> None:
    """Every request holds the account's key, and nothing of the environment."""
    assert sent
    assert OTHER not in _said(sent)
    # And nobody is signed in elsewhere for it.
    assert len({one.url.host for one in sent}) == 1
    for one in sent:
        named = [one.headers[name] for name in HEADERS if name in one.headers]
        assert named
        assert {value.removeprefix("Bearer ") for value in named} == {KEY}
        for name in ("openai-organization", "openai-project", "x-other"):
            assert name not in one.headers


AZURE = "https://mine.openai.azure.com"
#: What litellm calls on Azure as it does any endpoint of OpenAI's API.
NOT_OPENAI = ("mistral-large-latest", "codestral-latest", "command-a-03-2025")


@pytest.mark.parametrize(
    ("way", "model", "env"),
    [
        ("openai-key", "gpt-4o", {}),
        ("openai-gateway", "stand-in", {}),
        *(
            ("azure", model, {"AZURE_API_BASE": base, "AZURE_API_VERSION": version})
            for model in (
                *("gpt-4o", "gpt-5", "o3-mini", "o_series/mine", "o3-pro"),
                *NOT_OPENAI,
            )
            for version in ("2024-10-21", "v1", "preview")
            for base in (
                AZURE,
                f"{AZURE}/",
                f"{AZURE}/openai/deployments/{model}",
                "https://gateway.ai.cloudflare.com/v1/one/two/azure-openai/mine",
            )
        ),
    ],
)
def test_a_key_sent_alone_is_sent_where_and_as_litellm_sends_it(
    monkeypatch: pytest.MonkeyPatch,
    sent: list[httpx.Request],
    way: str,
    model: str,
    env: dict[str, str],
) -> None:
    """Nothing but the variables is left out."""
    _takes(agent(monkeypatch, way, model, **env))
    ours = _keyed(sent)
    sent.clear()

    def nothing(*_: object) -> dict[str, object]:
        return {}

    monkeypatch.setattr(litellm_agent, "_alone", nothing)
    # litellm keeps the client it was handed, and would send this turn by it too.
    litellm.in_memory_llm_clients_cache.flush_cache()
    _takes(agent(monkeypatch, way, model, **env))

    assert ours
    assert ours == _keyed(sent)


def _keyed(sent: list[httpx.Request]) -> list[tuple[object, ...]]:
    """Where each request went, what it said, and the key in whichever header it was."""
    return [
        (str(one.url), one.content, *map(one.headers.get, ("api-key", "authorization")))
        for one in sent
    ]


def test_no_account_sends_the_organization_and_the_project_exported(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request]
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", f"key-{OTHER}")
    monkeypatch.setenv("OPENAI_ORGANIZATION", f"org-{OTHER}")
    monkeypatch.setenv("OPENAI_PROJECT_ID", f"project-{OTHER}")

    _takes(_alone("openai/gpt-4o"))

    (one,) = sent
    assert one.headers["authorization"] == f"Bearer key-{OTHER}"
    assert one.headers["openai-organization"] == f"org-{OTHER}"
    assert one.headers["openai-project"] == f"project-{OTHER}"


# ------------------------------------------------------------------------------- Google's


class _State(enum.Enum):
    FRESH = 1
    STALE = 2
    INVALID = 3


class _SignIn:
    """A sign-in, as Google's library holds what one of its files says."""

    token_state: ClassVar[_State] = _State.FRESH
    expired = False

    def __init__(self, said: dict[str, str]) -> None:
        self.token = f"token-of-{said['client_id']}"
        self.quota_project_id = said["quota_project_id"]

    def refresh(self, request: object) -> None:
        del request

    @classmethod
    def from_authorized_user_info(cls, said: dict[str, str], **_: object) -> Self:
        return cls(said)


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Google's library, as far as litellm uses it, and the file `other` holds a sign-in in.

    The library is the user's to install, and is not there where the tests run.
    """

    def file(name: str) -> Path:
        at = tmp_path / f"{name}.json"
        said = {
            "type": "authorized_user",
            "client_id": name,
            "client_secret": "fake",
            "refresh_token": "fake",
            "quota_project_id": "fake",
        }
        at.write_text(json.dumps(said))
        return at

    gcloud, other = file("gcloud"), file("other")

    def default(scopes: object = None) -> tuple[_SignIn, str]:
        del scopes
        at = Path(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or gcloud)
        return _SignIn(json.loads(at.read_text(encoding="utf-8"))), "fake"

    parts: dict[str, dict[str, Any]] = {
        "google": {},
        "google.auth": {"default": default},
        "google.auth.credentials": {"TokenState": _State},
        "google.auth.transport": {},
        "google.auth.transport.requests": {"Request": object},
        "google.oauth2": {},
        "google.oauth2.credentials": {"Credentials": _SignIn},
    }
    for name, held in parts.items():
        module = types.ModuleType(name)
        vars(module).update(held)
        monkeypatch.setitem(sys.modules, name, module)
        above, _, last = name.rpartition(".")
        if above:
            setattr(sys.modules[above], last, module)
    return other


@pytest.mark.parametrize("who", ["gcloud", "other"])
def test_a_vertex_account_signs_in_as_google_s_own_variable_says(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], google: Path, who: str
) -> None:
    if who == "other":
        monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(google))

    # litellm keeps the sign-in of a project for the next turn of it.
    held = agent(
        monkeypatch, "vertex", "gemini-2.5-flash", VERTEXAI_PROJECT=f"by-{who}"
    )
    _takes(held)

    (one,) = sent
    assert one.headers["authorization"] == f"Bearer token-of-{who}"
    assert f"/projects/by-{who}/" in one.url.path


def test_no_account_signs_in_with_the_credentials_litellm_is_told(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], google: Path
) -> None:
    monkeypatch.setenv("VERTEXAI_CREDENTIALS", str(google))
    monkeypatch.setenv("VERTEXAI_PROJECT", "nobody-s")
    monkeypatch.setenv("VERTEXAI_LOCATION", "europe-west4")

    _takes(_alone("vertex_ai/gemini-2.5-flash"))

    (one,) = sent
    assert one.headers["authorization"] == "Bearer token-of-other"
    assert "/projects/nobody-s/" in one.url.path
