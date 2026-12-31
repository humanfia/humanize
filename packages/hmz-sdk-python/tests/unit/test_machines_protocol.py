"""Black-box acceptance tests for `hmz.sdk.Machines` and `Hmz.machines`.

Covers REQ-SDK-004, REQ-SDK-005.
"""

from __future__ import annotations

from typing import Any
from unittest import mock

import pytest

import hmz.sdk
from hmz.sdk import Client, Hmz


def test_req_sdk_004_machines_exported_and_cached() -> None:
    """REQ-SDK-004: `Machines` is in `hmz.sdk.__all__` and `Hmz.machines` is cached."""
    assert "Machines" in hmz.sdk.__all__
    from hmz.sdk import Machines

    client = Hmz()
    first = client.machines
    second = client.machines
    assert isinstance(first, Machines)
    assert first is second


def test_req_sdk_005_machines_rpc_methods(monkeypatch: pytest.MonkeyPatch) -> None:
    """REQ-SDK-005: `Machines` invokes `machines.*` JSON-RPC methods with `auto` support."""
    from hmz.sdk import Machines

    raw = mock.Mock(spec=["call", "heard"])
    stored: list[dict[str, Any]] = []

    def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        idem: str | None = None,
        seconds: float | None = None,
    ) -> Any:
        params = params or {}
        if method == "machines.drivers":
            return {
                "env_drivers": [
                    {
                        "id": "ssh",
                        "name": "SSH",
                        "description": "SSH host",
                        "source": "builtin",
                        "schema": {
                            "properties": {"host": {"type": "string", "default": ""}}
                        },
                        "discovers": True,
                    }
                ]
            }
        if method == "machines.set":
            entry = {
                "driver": params["driver"],
                "name": params["name"],
                "config": dict(params.get("config", {})),
                "workdir": params.get("workdir", ""),
                "fallback": list(params.get("fallback", [])),
                "auto": bool(params.get("auto", False)),
            }
            stored[:] = [
                one
                for one in stored
                if not (
                    one["driver"] == entry["driver"] and one["name"] == entry["name"]
                )
            ]
            stored.append(entry)
            return {"local": {"host": "here"}, "machines": list(stored)}
        if method == "machines.list":
            return {"local": {"host": "here"}, "machines": list(stored)}
        if method == "machines.check":
            return {
                "reached": True,
                "said": "ok",
                "home": "/home/u",
                "cpus": 4.0,
                "memory": 8192,
                "gpus": [],
                "usable": None,
                "gpu_memory": 0,
                "runtimes": [],
                "version": "",
                "short": [],
                "nodes": [],
            }
        if method == "machines.discover":
            return {
                "found": [{"name": "box", "config": {"host": "box"}, "saved": False}]
            }
        if method == "machines.remove":
            stored[:] = [
                one
                for one in stored
                if not (
                    one["driver"] == params["driver"] and one["name"] == params["name"]
                )
            ]
            return {"local": {"host": "here"}, "machines": list(stored)}
        raise AssertionError(f"Unexpected RPC method: {method}")

    raw.call.side_effect = fake_call

    from contextlib import contextmanager

    @contextmanager
    def fake_session() -> Any:
        yield raw

    monkeypatch.setattr("hmz.sdk.machines._session", fake_session)

    machines = Machines()
    drivers = machines.drivers()
    assert len(drivers) == 1
    assert drivers[0].id == "ssh"

    rec = machines.new("ssh", "gpu-box", {"host": "gpu-box"}, auto=True)
    assert rec.auto is True
    saved = machines.set(rec)
    assert saved.name == "gpu-box"
    assert saved.auto is True

    listed = machines.list()
    assert len(listed) == 1
    assert listed[0].auto is True

    checked = machines.check(saved)
    assert checked.reached is True

    found = machines.discover("ssh")
    assert len(found) == 1
    assert found[0].name == "box"

    assert machines.remove("ssh", "gpu-box") is True
    assert machines.list() == []

    called_methods = [call.args[0] for call in raw.call.call_args_list]
    for expected in (
        "machines.drivers",
        "machines.set",
        "machines.list",
        "machines.check",
        "machines.discover",
        "machines.remove",
    ):
        assert expected in called_methods


@pytest.mark.parametrize("held", [hmz.sdk, Hmz(), Client(mock.Mock())])
def test_machines_go_by_no_earlier_name(held: object) -> None:
    """`runtimes` and `Runtimes` name nothing of the package, of `Hmz` or of a client."""
    for name in ("runtimes", "Runtimes"):
        assert name not in dir(held)
        with pytest.raises(AttributeError):
            getattr(held, name)
