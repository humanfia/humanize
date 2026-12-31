"""Where a turn of `LiteLLMAgent` goes, with litellm itself making the call.

Every address a variable can name is an `Endpoint` on the loopback here. A request to any other
host is answered by the test, so that none leaves this machine and each is known.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING, cast

import litellm
import pytest

from hmz.coganchor.agents import Failed
from hmz.harnessdrivers.builtin.litellm.litellm_driver.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)
from hmz.harnessdrivers.engine import backends, litellm_params
from tests.support.doubles_agents import Endpoint, serving

from .litellm_calls import KEY, account, agent, refusing

if TYPE_CHECKING:
    from collections.abc import Iterator

    import httpx

#: Every variable litellm takes an address from, for a provider an account can be of.
ADDRESSES = (
    "ANTHROPIC_API_BASE",
    "ANTHROPIC_AWS_API_BASE",
    "ANTHROPIC_AWS_BASE_URL",
    "ANTHROPIC_BASE_URL",
    "AWS_BEDROCK_RUNTIME_ENDPOINT",
    "AZURE_API_BASE",
    "BEDROCK_MANTLE_API_BASE",
    "DEEPSEEK_API_BASE",
    "GEMINI_API_BASE",
    "GROQ_API_BASE",
    "LITELLM_PROXY_API_BASE",
    "MISTRAL_API_BASE",
    "MISTRAL_AZURE_API_BASE",
    "OPENAI_API_BASE",
    "OPENAI_BASE_URL",
    "OPENROUTER_API_BASE",
    "VERTEXAI_API_BASE",
    "XAI_API_BASE",
)


@pytest.fixture
def elsewhere(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Endpoint]:
    """The server every variable of the environment names."""
    (tmp_path / "credentials").write_text(
        "[mine]\naws_access_key_id = fake\naws_secret_access_key = fake\n"
    )
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setenv("ANTHROPIC_AWS_WORKSPACE_ID", "fake")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-exported")
    for held in serving():
        for variable in ADDRESSES:
            monkeypatch.setenv(variable, held.url)
        yield held


@pytest.fixture
def abroad(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """The requests to any host but this one, each refused as a wrong key is."""

    def signed(self: object, *_: object, **__: object) -> tuple[str, str]:
        del self
        return KEY, "mine"

    # Google's own library, which is the user's to install, and which litellm only looks for.
    vertexai = types.ModuleType("vertexai")
    vars(vertexai)["preview"] = None
    monkeypatch.setitem(sys.modules, "vertexai", vertexai)
    # Google's own sign-in, which is wherever gcloud keeps it.
    monkeypatch.setattr(
        "litellm.llms.vertex_ai.vertex_llm_base.VertexBase._ensure_access_token", signed
    )
    return refusing(monkeypatch)


@pytest.mark.parametrize("way", ["openai-gateway", "anthropic-gateway"])
def test_a_gateway_account_goes_to_its_gateway_alone(
    elsewhere: Endpoint,
    abroad: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    way: str,
) -> None:
    for gateway in serving():
        held = agent(monkeypatch, way, "stand-in", LITELLM_GATEWAY_URL=gateway.url)

        assert held.new()("hello") == "hello"

        assert len(gateway.asked) == 1
    assert elsewhere.asked == []
    assert abroad == []


#: A model of each way, and where a turn on it goes under an account of that way.
WAYS = [
    ("openai-key", "gpt-4o", "api.openai.com/v1/chat/completions"),
    ("openai-key", "o3-pro", "api.openai.com/v1/responses"),
    ("anthropic-key", "claude-sonnet-4-5", "api.anthropic.com/v1/messages"),
    (
        "gemini-key",
        "gemini-2.5-flash",
        "generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent",
    ),
    (
        "gemini-key",
        "gemini-3-pro-preview",
        "generativelanguage.googleapis.com/v1alpha/models/gemini-3-pro-preview:streamGenerateContent",
    ),
    ("xai-key", "grok-4", "api.x.ai/v1/chat/completions"),
    (
        "openrouter-key",
        "openai/gpt-4o",
        "openrouter.ai/api/v1/chat/completions",
    ),
    ("deepseek-key", "deepseek-chat", "api.deepseek.com/beta/chat/completions"),
    ("groq-key", "llama-3.3-70b", "api.groq.com/openai/v1/chat/completions"),
    ("mistral-key", "mistral-small", "api.mistral.ai/v1/chat/completions"),
    (
        "azure",
        "gpt-4o",
        "mine.openai.azure.com/openai/deployments/gpt-4o/chat/completions",
    ),
    (
        "bedrock",
        "converse/anthropic.claude-x",
        "bedrock-runtime.eu-west-1.amazonaws.com/model/anthropic.claude-x/converse-stream",
    ),
    (
        "bedrock",
        "invoke/anthropic.claude-3-x",
        "bedrock-runtime.eu-west-1.amazonaws.com/model/anthropic.claude-3-x/invoke-with-response-stream",
    ),
    (
        "bedrock",
        "mantle/anthropic.claude-x",
        "bedrock-mantle.eu-west-1.api.aws/anthropic/v1/messages",
    ),
    (
        "bedrock",
        "claude_platform/claude-sonnet-4-5",
        "aws-external-anthropic.eu-west-1.api.aws/v1/messages",
    ),
    (
        "bedrock",
        "agentcore/arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/x",
        (
            "bedrock-agentcore.us-west-2.amazonaws.com/runtimes"
            "/arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/x/invocations"
        ),
    ),
    (
        "vertex",
        "gemini-2.5-flash",
        (
            "europe-west4-aiplatform.googleapis.com/v1/projects/mine/locations/europe-west4"
            "/publishers/google/models/gemini-2.5-flash:streamGenerateContent"
        ),
    ),
    (
        "vertex",
        "claude-sonnet-4-5",
        (
            "europe-west4-aiplatform.googleapis.com/v1/projects/mine/locations/europe-west4"
            "/publishers/anthropic/models/claude-sonnet-4-5:streamRawPredict"
        ),
    ),
    # Served in one location alone, whichever the account names.
    (
        "vertex",
        "zai-org/glm-5-maas",
        (
            "aiplatform.googleapis.com/v1/projects/mine/locations/global"
            "/endpoints/openapi/chat/completions"
        ),
    ),
    # Of the Model Garden: by a publisher, and deployed by somebody under an id.
    (
        "vertex",
        "xai/grok-4.3",
        (
            "europe-west4-aiplatform.googleapis.com/v1/projects/mine/locations/europe-west4"
            "/endpoints/openapi/chat/completions"
        ),
    ),
    (
        "vertex",
        "openai/meta/llama-x",
        (
            "europe-west4-aiplatform.googleapis.com/v1/projects/mine/locations/europe-west4"
            "/endpoints/openapi/chat/completions"
        ),
    ),
    (
        "vertex",
        "openai/1234567890",
        (
            "europe-west4-aiplatform.googleapis.com/v1beta1/projects/mine/locations/europe-west4"
            "/endpoints/1234567890/chat/completions"
        ),
    ),
]


def test_every_way_an_account_is_made_by_is_looked_at() -> None:
    assert {way for way, _, _ in WAYS} | {"openai-gateway", "anthropic-gateway"} == {
        one.name for one in backends.LITELLM_WAYS
    }


@pytest.mark.parametrize(("way", "model", "address"), WAYS)
def test_an_account_goes_to_its_own_provider_whatever_the_environment_names(
    elsewhere: Endpoint,
    abroad: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    way: str,
    model: str,
    address: str,
) -> None:
    """REQ-HRNDRV-030: an address exported."""
    with pytest.raises(Failed):
        agent(monkeypatch, way, model).new()("hello")

    assert elsewhere.asked == []
    assert {f"{one.url.host}{one.url.path}" for one in abroad} == {address}
    assert "sk-exported" not in str([one.headers.multi_items() for one in abroad])


@pytest.mark.parametrize(
    ("way", "model", "address"), [one for one in WAYS if one[0] != "azure"]
)
def test_the_address_is_the_one_litellm_goes_to_where_nothing_names_another(
    elsewhere: Endpoint,
    abroad: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    way: str,
    model: str,
    address: str,
) -> None:
    del elsewhere
    for variable in ADDRESSES:
        monkeypatch.delenv(variable)
    held = account(way)
    spelled = litellm_params.spelled(model, held)
    call = litellm_params.credentials(held, spelled, ())
    for named in ("api_base", "aws_bedrock_runtime_endpoint"):
        call.pop(named, None)

    # A refusal of the Model Garden is raised as an error of the server.
    with pytest.raises(
        (
            litellm.exceptions.AuthenticationError,
            litellm.exceptions.InternalServerError,
        )
    ):
        list(
            cast(
                "Iterator[object]",
                litellm.completion(
                    spelled, [{"role": "user", "content": "hello"}], stream=True, **call
                ),
            )
        )

    assert {f"{one.url.host}{one.url.path}" for one in abroad} == {address}


@pytest.mark.parametrize("model", ["1234567890", "gemini/1234567890"])
def test_a_tuned_gemini_is_called_at_its_endpoint_by_its_id_alone(
    elsewhere: Endpoint,
    abroad: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
    model: str,
) -> None:
    """Without Google's own library, by which litellm calls the first where it has no address."""
    monkeypatch.setitem(sys.modules, "vertexai", None)

    with pytest.raises(Failed):
        agent(monkeypatch, "vertex", model).new()("hello")

    assert elsewhere.asked == []
    assert {f"{one.url.host}{one.url.path}" for one in abroad} == {
        (
            "europe-west4-aiplatform.googleapis.com/v1/projects/mine/locations/europe-west4"
            "/endpoints/1234567890:streamGenerateContent"
        )
    }


def test_an_account_is_refused_while_every_call_is_sent_to_a_proxy(
    elsewhere: Endpoint, abroad: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("USE_LITELLM_PROXY", "True")

    with pytest.raises(Failed, match="USE_LITELLM_PROXY"):
        agent(monkeypatch, "openai-key", "gpt-4o").new()("hello")

    assert elsewhere.asked == []
    assert abroad == []


def test_no_account_goes_where_an_exported_variable_names(
    elsewhere: Endpoint, abroad: list[httpx.Request]
) -> None:
    """REQ-HRNDRV-030: under no account."""
    config = LiteLLMAgentConfig(model="openai/stand-in", effort="")

    assert LiteLLMAgent(config).new()("hello") == "hello"

    assert len(elsewhere.asked) == 1
    assert abroad == []


#: One turn in a process of its own, where litellm is imported for the first time: it says the
#: hosts asked, what became of `LITELLM_MODE`, and the address the process is left with.
_ALONE = """
import json, os, sys
import httpx

asked = []

def handle(self, request):
    asked.append(request.url.host)
    return httpx.Response(401, json={"error": {"message": "no"}}, request=request)

httpx.HTTPTransport.handle_request = handle

from pydantic import BaseModel
from hmz.harnessdrivers.builtin.litellm.litellm_driver.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)

class Shape(BaseModel):
    value: str

config = LiteLLMAgentConfig(model=sys.argv[1], effort="")
try:
    LiteLLMAgent(config).new()("hello", schema=Shape)
except Exception as why:
    print(why, file=sys.stderr)
print(json.dumps({"asked": asked, "mode": os.environ.get("LITELLM_MODE"),
                  "address": os.environ.get("OPENAI_BASE_URL"),
                  "held": [name for name, said in os.environ.items() if "of-the-file" in said]}))
"""


def _alone(tmp_path: Path, model: str, **env: str) -> dict[str, object]:
    """What `_ALONE` says, litellm installed below a directory with a `.env`."""
    (tmp_path / ".env").write_text(
        "OPENAI_BASE_URL=https://of-the-file.example/v1\nOPENAI_API_KEY=sk-of-the-file\n"
        "DEEPSEEK_BASE_URL=https://of-the-file.example/v1\n"
    )
    installed = tmp_path / "lib"
    installed.mkdir()
    (installed / "litellm").symlink_to(Path(litellm.__file__).parent)
    kept = {name: said for name, said in os.environ.items() if name == "PATH"}
    done = subprocess.run(
        [sys.executable, "-c", _ALONE, model],
        env={
            **kept,
            "HOME": str(tmp_path / "home"),
            "PYTHONPATH": os.pathsep.join([str(installed), *sys.path]),
            **env,
        },
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    said: dict[str, object] = json.loads(done.stdout.splitlines()[-1])
    assert said["asked"], done.stderr
    return said


def test_no_env_file_above_litellm_is_read(tmp_path: Path) -> None:
    """REQ-HRNDRV-030: an address in a file."""
    said = _alone(tmp_path, "openai/gpt-4o", OPENAI_API_KEY="sk-exported")

    assert set(said["asked"]) == {"api.openai.com"}  # pyright: ignore[reportArgumentType]
    assert said["address"] is None
    assert said["held"] == []
    # And the process is left as it was, for a program started from it.
    assert said["mode"] is None


def test_an_env_file_is_read_no_more_where_somebody_exported_the_mode(
    tmp_path: Path,
) -> None:
    said = _alone(
        tmp_path, "openai/gpt-4o", OPENAI_API_KEY="sk-exported", LITELLM_MODE="DEV"
    )

    assert set(said["asked"]) == {"api.openai.com"}  # pyright: ignore[reportArgumentType]
    assert said["mode"] == "DEV"


def test_an_anthropic_model_asked_for_a_shape_fetches_no_table(tmp_path: Path) -> None:
    said = _alone(
        tmp_path, "anthropic/claude-sonnet-4-5", ANTHROPIC_API_KEY="sk-exported"
    )

    assert set(said["asked"]) == {"api.anthropic.com"}  # pyright: ignore[reportArgumentType]
