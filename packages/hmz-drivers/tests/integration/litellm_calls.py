"""Turns of `LiteLLMAgent` under an account of each way, with litellm itself making the call.

A request to any host but this one is answered here, so that none leaves this machine and each
is known.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from hmz.drivers._internal.model.accounts import Provider
from hmz.harnessdrivers._engine import providers
from hmz.harnessdrivers.engine import litellm_params
from litellm_driver.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)

if TYPE_CHECKING:
    import pytest

#: What an account of each way is asked that is no key: the rest is answered with `KEY`.
ANSWERS = {
    "AWS_PROFILE": "mine",
    "AWS_REGION_NAME": "eu-west-1",
    "AZURE_API_BASE": "https://mine.openai.azure.com",
    "AZURE_API_VERSION": "2024-10-21",
    "LITELLM_GATEWAY_URL": "https://gateway.example/v1",
    "VERTEXAI_LOCATION": "europe-west4",
    "VERTEXAI_PROJECT": "mine",
}

KEY = "sk-of-the-account"


def refusing(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """The requests to any host but this one, each refused as a wrong key is."""
    asked: list[httpx.Request] = []
    reaches = httpx.HTTPTransport.handle_request

    def handle(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        if request.url.host == "127.0.0.1":
            return reaches(self, request)
        request.read()
        asked.append(request)
        return httpx.Response(401, json={"error": {"message": "no"}}, request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return asked


def account(way: str, **env: str) -> Provider:
    """An account of `way`, whose answers are fake."""
    held = next(one for one in litellm_params.LITELLM_WAYS if one.name == way)
    return Provider(
        cli="litellm",
        name="mine",
        way=way,
        env={
            **{one.env: ANSWERS.get(one.env, KEY) for one in held.asks},
            **dict(held.sets),
            **env,
        },
    )


def agent(
    monkeypatch: pytest.MonkeyPatch, way: str, model: str, **env: str
) -> LiteLLMAgent:
    """An agent under an account of `way`."""
    held = account(way, **env)

    def find(cli: str, name: str) -> Provider:
        del cli, name
        return held

    monkeypatch.setattr(providers, "find", find)
    return LiteLLMAgent(LiteLLMAgentConfig(model=model, effort="", provider="mine"))
