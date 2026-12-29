"""What an endpoint on this machine is asked for its models past: any proxy of the environment."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hmz.coganchor import backends, models
from tests.support.loopback import answering

if TYPE_CHECKING:
    import pytest


def test_an_endpoint_of_this_machine_is_asked_past_any_proxy(
    asking: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A proxy is handed the key of no endpoint on loopback, and is asked of every other."""
    for profile in backends.harnesses():
        if profile.endpoint:
            monkeypatch.delenv(profile.endpoint, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    said = {"data": [{"id": "one"}]}
    with answering(said) as served, answering(said) as proxy:
        for name in ("http_proxy", "HTTP_PROXY"):
            monkeypatch.setenv(name, proxy.address)
        for name in ("no_proxy", "NO_PROXY"):
            monkeypatch.delenv(name, raising=False)

        monkeypatch.setenv("ANTHROPIC_BASE_URL", served.address)
        assert [one.name for one in models.ask("claude")] == ["one"]
        assert served.heard == [("/v1/models", "Bearer sk-test")]
        assert proxy.heard == []

        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://gw.example")
        assert [one.name for one in models.ask("claude")] == ["one"]
        assert proxy.heard == [("http://gw.example/v1/models", "Bearer sk-test")]
