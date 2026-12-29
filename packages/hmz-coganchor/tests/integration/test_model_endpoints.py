"""What an endpoint on this machine is asked for its models past: any proxy of the environment."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from tests.support.loopback import answering

if TYPE_CHECKING:
    from pathlib import Path

#: Asks in a process of its own, which the proxy is named to before it starts, as it is to a
#: daemon.
_ASKS = """
import json
from hmz.coganchor import models

print(json.dumps([one.name for one in models.ask("claude")]))
"""


def _asked(tmp_path: Path, endpoint: str, proxy: str) -> list[str]:
    """The models an account of `endpoint` is said to have, `proxy` exported."""
    done = subprocess.run(
        [sys.executable, "-c", _ASKS],
        env={
            "PATH": str(tmp_path),  # no CLI to ask instead
            "PYTHONPATH": os.pathsep.join(sys.path),
            "HOME": str(tmp_path),
            "XDG_RUNTIME_DIR": str(tmp_path),
            "ANTHROPIC_API_KEY": "sk-test",
            "ANTHROPIC_BASE_URL": endpoint,
            "HTTP_PROXY": proxy,
            "http_proxy": proxy,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    said: list[str] = json.loads(done.stdout)
    return said


@pytest.mark.parametrize("host", ["127.0.0.1", "127.1", "0.0.0.0"])  # noqa: S104 -- called, not bound
def test_an_endpoint_of_this_machine_is_asked_past_any_proxy(
    tmp_path: Path, host: str
) -> None:
    """The proxy is handed no key of it."""
    ours, others = ({"data": [{"id": one}]} for one in ("one", "of-the-proxy"))
    with answering(ours) as served, answering(others) as proxy:
        endpoint = served.address.replace("127.0.0.1", host)

        assert _asked(tmp_path, endpoint, proxy.address) == ["one"]

    assert served.heard == [("/v1/models", "Bearer sk-test")]
    assert proxy.heard == []


def test_an_endpoint_elsewhere_is_asked_through_the_proxy(tmp_path: Path) -> None:
    with answering({"data": [{"id": "one"}]}) as proxy:
        assert _asked(tmp_path, "http://gw.example", proxy.address) == ["one"]

    assert proxy.heard == [("http://gw.example/v1/models", "Bearer sk-test")]
