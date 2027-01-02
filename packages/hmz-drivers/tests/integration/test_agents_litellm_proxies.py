"""A model on this machine is called past any proxy the environment of a daemon names.

Each turn is of a process of its own, which has the proxy from its start: what litellm makes its
clients of is read once.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, ClassVar

import pytest

from tests.support.doubles_agents import Endpoint, serving

from ..support.owner_scripted import Scripted
from .litellm_calls import account

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

#: Turns, which litellm streams, with what each said or failed with, and a completion it does not
#: stream; and the variables of a proxy they changed.
_TURN = """
import importlib, json, os, sys
from pathlib import Path

said = json.loads(sys.argv[1])
before = dict(os.environ)

from hmz.drivers._internal.model.accounts import Provider
from hmz.harnessdrivers._engine import providers
from litellm_driver.litellm_agent import (
    LiteLLMAgent,
    LiteLLMAgentConfig,
)

if said["way"]:
    mine = Provider("litellm", "mine", way=said["way"], env=said["env"])
    providers.lend(mine, None)
config = LiteLLMAgentConfig(
    model=said["model"], effort="", provider="mine" if said["way"] else ""
)

owner = importlib.import_module(said["owner"]).Scripted(Path.cwd(), Path.cwd() / "user")

def turned():
    agent = LiteLLMAgent(config)
    agent.owned = owner.session(Path.cwd())
    return agent.new()("hello")

def tried(does):
    try:
        return does()
    except Exception as why:
        return f"{type(why).__name__}: {why}"

heard = [tried(turned) for _ in range(said["turns"])]

import litellm

if not said["way"]:
    asked = [{"role": "user", "content": "hello"}]
    tried(lambda: litellm.completion(said["model"], asked, num_retries=0))
changed = [name for name in os.environ if "proxy" in name.lower()
           and os.environ[name] != before.get(name)]
print(json.dumps({"heard": heard, "changed": changed}))
"""


@pytest.fixture
def proxy() -> Iterator[Endpoint]:
    """What the environment names as the proxy, which keeps what it is asked."""
    yield from serving()


@pytest.fixture
def served() -> Iterator[Endpoint]:
    """The model, on this machine."""
    yield from serving()


def _turn(
    tmp_path: Path,
    proxy: Endpoint,
    model: str,
    way: str = "",
    url: str = "",
    turns: int = 1,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """What the turns of one process said, none of which changed a variable of a proxy."""
    named = proxy.url.removesuffix("/v1")
    held = dict(account(way, LITELLM_GATEWAY_URL=url).env) if way else {}
    said = {"model": model, "way": way, "env": held, "turns": turns}
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            _TURN,
            json.dumps({**said, "owner": Scripted.__module__}),
        ],
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": os.pathsep.join(sys.path),
            "HOME": str(tmp_path),
            "XDG_RUNTIME_DIR": str(tmp_path),
            "HTTP_PROXY": named,
            "ALL_PROXY": named,
            **(env or {}),
        },
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    assert done.returncode == 0, done.stderr
    told = json.loads(done.stdout.splitlines()[-1])
    assert told["changed"] == []
    heard: list[str] = told["heard"]
    return heard


@pytest.mark.parametrize("host", ["127.0.0.1", "127.1"])
@pytest.mark.parametrize("way", ["openai-gateway", "anthropic-gateway"])
def test_an_account_of_an_endpoint_here_is_called_past_the_proxy(
    tmp_path: Path, proxy: Endpoint, served: Endpoint, way: str, host: str
) -> None:
    url = served.url.replace("127.0.0.1", host)

    heard = _turn(tmp_path, proxy, "stand-in", way, url)

    assert proxy.asked == []
    assert heard == ["hello"]
    assert len(served.asked) == 1


@pytest.mark.parametrize(
    ("model", "variable"),
    [
        ("openai/stand-in", "OPENAI_BASE_URL"),
        ("anthropic/stand-in", "ANTHROPIC_BASE_URL"),
    ],
)
def test_an_exported_address_here_is_called_past_the_proxy(
    tmp_path: Path, proxy: Endpoint, served: Endpoint, model: str, variable: str
) -> None:
    """With no account, streamed and not."""
    keys = {"OPENAI_API_KEY": "sk-exported", "ANTHROPIC_API_KEY": "sk-exported"}

    heard = _turn(tmp_path, proxy, model, env={**keys, variable: served.url})

    assert proxy.asked == []
    assert heard == ["hello"]
    assert [bool(one.get("stream")) for one in served.asked] == [True, False]


@pytest.mark.parametrize("way", ["openai-gateway", "anthropic-gateway"])
def test_an_endpoint_elsewhere_is_called_through_the_proxy(
    tmp_path: Path, proxy: Endpoint, way: str
) -> None:
    heard = _turn(tmp_path, proxy, "stand-in", way, "http://gw.example/v1")

    assert heard == ["hello"]
    assert len(proxy.asked) == 1


class _Marks(BaseHTTPRequestHandler):
    """A gateway that gives a cookie with each refusal, and keeps those it is sent."""

    sent: ClassVar[list[str | None]] = []

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.sent.append(self.headers["Cookie"])
        self.send_response(400)
        self.send_header("Set-Cookie", "sid=of-one-turn")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        del format, args


@pytest.mark.parametrize("way", ["openai-gateway", "anthropic-gateway"])
def test_a_turn_brings_no_cookie_of_another(
    tmp_path: Path, proxy: Endpoint, way: str
) -> None:
    sent: list[str | None] = []
    kind = type("_Kept", (_Marks,), {"sent": sent})
    with ThreadingHTTPServer(("127.0.0.1", 0), kind) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/v1"
            _turn(tmp_path, proxy, "stand-in", way, url, turns=2)
        finally:
            server.shutdown()

    assert len(sent) >= 2
    assert set(sent) == {None}
