"""Black-box protocol tests for daemon `machines.*` convergence and `runtimes.*` compatibility.

Covers:
- REQ-DAEMON-006: Machine settings storage and opt-in auto flag
- REQ-DAEMON-007: Deprecated runtimes settings compatibility and auto-migration
- REQ-DAEMON-008: Machines JSON-RPC method family
- REQ-DAEMON-009: Deprecated runtimes JSON-RPC alias forwarding
- INV-DAEMON-004: Opt-in machine auto-selection default (PBT, >= 100 trials)
"""

from __future__ import annotations

import contextlib
import random
import socket
import string
import tomllib
from typing import TYPE_CHECKING, Any, Protocol, cast

import pytest
from jsonschema import Draft7Validator, ValidationError

from hmz.daemon._internal.places import config
from hmz.daemon._internal.rpc import (
    PROTOCOL,
    Call,
    Dispatcher,
    Peer,
    RpcError,
    admit,
    document,
    hello,
)
from hmz.daemon.methods import families as daemon_families

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


class _Shut(socket.socket):
    """A stream socket shut down before it is closed so closing wakes its reader."""

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.shutdown(socket.SHUT_RDWR)
        super().close()


def _hello(call: Call) -> dict[str, Any]:
    admit(call.params["protocol"])
    return {"protocol": PROTOCOL, "device": "local"}


@pytest.fixture
def client() -> Iterator[Peer]:
    """A client Peer connected to a Dispatcher serving daemon API `machines.*` and `runtimes.*`."""
    from hmz.daemon.api import machines, runtimes

    serving = Dispatcher()
    serving.register("session.hello", _hello)
    for family in (machines, runtimes):
        for name, handler in family.METHODS.items():
            serving.register(name, handler)
    daemon_end, client_end = socket.socketpair()
    daemon = Peer(_Shut(fileno=daemon_end.detach()), serving, name="daemon")
    there = Peer(client_end, Dispatcher(), name="client")
    hello(there, "test", "cli", timeout=5)
    yield there
    there.close()
    daemon.close()


def _call(client: Peer, method: str, **params: Any) -> Any:
    return client.call(method, params, timeout=30)


def _refused(client: Peer, code: int, method: str, **params: Any) -> str:
    with pytest.raises(RpcError) as refused:
        _call(client, method, **params)
    assert refused.value.code == code, refused.value.message
    return refused.value.message


class _Checks(Protocol):
    def iter_errors(self, instance: object) -> Iterator[ValidationError]: ...


def _conforms(method: str, said: Any) -> Any:
    """Validate an RPC response payload against protocol/daemon/openrpc.json."""
    held = document()
    schema = next(one for one in held["methods"] if one["name"] == method)["result"][
        "schema"
    ]
    if "$ref" in schema:
        schema = held["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    checking = cast(
        "_Checks",
        Draft7Validator({**schema, "components": held["components"]}),
    )
    errors = [one.message for one in checking.iter_errors(said)]
    assert errors == [], f"{method}: {errors}"
    return said


def _settings_file() -> Path:
    return config() / "settings.toml"


def _read_settings() -> dict[str, Any]:
    path = _settings_file()
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text(encoding="utf-8"))


# REQ-DAEMON-006
def test_req_daemon_006_save_machine_default_and_explicit_auto_and_reject_invalid(
    client: Peer,
) -> None:
    """REQ-DAEMON-006: machines.set persists under machines.<driver>.<name> with auto=False."""
    # Scenario 1: Saving a machine with default auto flag
    listed = _conforms(
        "machines.set",
        _call(
            client,
            "machines.set",
            driver="ssh",
            name="gpu-box",
            config={"host": "10.0.0.10", "user": "alice"},
        ),
    )
    gpu = next(m for m in listed["machines"] if m["name"] == "gpu-box")
    assert gpu["driver"] == "ssh"
    assert gpu["auto"] is False
    raw = _read_settings()
    assert "machines" in raw
    assert "gpu-box" in raw["machines"]["ssh"]
    assert raw["machines"]["ssh"]["gpu-box"].get("auto", False) is False

    # Scenario 2: Saving a machine with opt-in auto enabled
    updated = _conforms(
        "machines.set",
        _call(
            client,
            "machines.set",
            driver="ssh",
            name="gpu-box",
            config={"host": "10.0.0.10", "user": "alice"},
            auto=True,
            replace=True,
        ),
    )
    gpu_auto = next(m for m in updated["machines"] if m["name"] == "gpu-box")
    assert gpu_auto["auto"] is True
    raw_after = _read_settings()
    assert raw_after["machines"]["ssh"]["gpu-box"]["auto"] is True

    # Scenario 3: Rejecting invalid config/fallback without modifying settings.toml
    before_text = _settings_file().read_text(encoding="utf-8")
    _refused(
        client,
        400,
        "machines.set",
        driver="ssh",
        name="gpu-box",
        config={"host": "10.0.0.10"},
        fallback=["ssh:gpu-box"],
        replace=True,
    )
    _refused(
        client,
        400,
        "machines.set",
        driver="ssh",
        name="bad-box",
        config={"no_such_field": 123},
    )
    assert _settings_file().read_text(encoding="utf-8") == before_text


# REQ-DAEMON-007
def test_req_daemon_007_legacy_runtimes_read_and_auto_migration(
    client: Peer,
) -> None:
    """REQ-DAEMON-007: legacy runtimes table is read as machines and migrated on write."""
    path = _settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'spelling = 2\n\n[runtimes.ssh.lab]\nhost = "10.0.0.2"\nuser = "bob"\n',
        encoding="utf-8",
    )

    # Scenario 1: Reading legacy runtimes table transparently
    listed = _conforms("machines.list", _call(client, "machines.list"))
    lab = next(m for m in listed["machines"] if m["name"] == "lab")
    assert lab["driver"] == "ssh"
    assert lab["auto"] is False
    assert lab["config"]["host"] == "10.0.0.2"

    # Scenario 2: Auto-migrating runtimes to machines on write
    _conforms(
        "machines.set",
        _call(
            client,
            "machines.set",
            driver="ssh",
            name="gpu-box",
            config={"host": "10.0.0.10"},
        ),
    )
    raw = _read_settings()
    assert "runtimes" not in raw
    assert "lab" in raw["machines"]["ssh"]
    assert "gpu-box" in raw["machines"]["ssh"]


# REQ-DAEMON-008
def test_req_daemon_008_machines_rpc_family(client: Peer, tmp_path: Path) -> None:
    """REQ-DAEMON-008: machines.* methods are registered and conform to openrpc.json."""
    # Registered in daemon api catalog
    registered = daemon_families()
    assert "machines.list" in registered
    assert "machines.drivers" in registered
    assert "machines.set" in registered
    assert "machines.remove" in registered
    assert "machines.check" in registered
    assert "machines.discover" in registered

    # machines.drivers conforms
    drivers = _conforms("machines.drivers", _call(client, "machines.drivers"))
    assert any(d["id"] == "ssh" for d in drivers["env_drivers"])

    # Scenario 1: Removing an unknown machine returns 404
    _refused(client, 404, "machines.remove", driver="ssh", name="missing")

    # Scenario 2: Checking an unreachable machine returns MachineCheck with reached: false
    _call(
        client,
        "machines.set",
        driver="ssh",
        name="offline",
        config={"host": "127.0.0.1", "port": 1},
    )
    checked = _conforms(
        "machines.check",
        _call(client, "machines.check", driver="ssh", name="offline"),
    )
    assert checked["reached"] is False

    # Scenario 3: Discovering machines from a valid SSH config source path
    ssh_cfg = tmp_path / "ssh_config"
    ssh_cfg.write_text(
        "Host offline\n  HostName 10.0.0.99\n\nHost fresh-node\n  HostName 10.0.0.100\n",
        encoding="utf-8",
    )
    discovered = _conforms(
        "machines.discover",
        _call(client, "machines.discover", driver="ssh", source=str(ssh_cfg)),
    )
    by_name = {entry["name"]: entry for entry in discovered["found"]}
    assert "offline" in by_name
    assert by_name["offline"]["saved"] is True
    assert "fresh-node" in by_name
    assert by_name["fresh-node"]["saved"] is False


# REQ-DAEMON-009
def test_req_daemon_009_deprecated_runtimes_alias_forwarding(
    client: Peer, tmp_path: Path
) -> None:
    """REQ-DAEMON-009: deprecated runtimes.* forwards to machines.* with compatibility shapes."""
    # Scenario 1: Listing via deprecated runtimes.list sees machines saved via machines.set
    _call(
        client,
        "machines.set",
        driver="ssh",
        name="gpu-box",
        config={"host": "10.0.0.10"},
        auto=True,
    )
    legacy_listed = _conforms("runtimes.list", _call(client, "runtimes.list"))
    assert any(r["name"] == "gpu-box" for r in legacy_listed["runtimes"])

    # Scenario 2: Writing via deprecated runtimes.set persists under machines.ssh.legacy-box
    legacy_set = _conforms(
        "runtimes.set",
        _call(
            client,
            "runtimes.set",
            driver="ssh",
            name="legacy-box",
            config={"host": "10.0.0.11"},
        ),
    )
    assert any(r["name"] == "legacy-box" for r in legacy_set["runtimes"])
    raw = _read_settings()
    assert "legacy-box" in raw["machines"]["ssh"]
    assert "runtimes" not in raw

    # drivers, check, discover, remove aliases also forward cleanly
    _conforms("runtimes.drivers", _call(client, "runtimes.drivers"))
    ssh_cfg = tmp_path / "ssh_config"
    ssh_cfg.write_text("Host legacy-box\n  HostName 10.0.0.11\n", encoding="utf-8")
    disc = _conforms(
        "runtimes.discover",
        _call(client, "runtimes.discover", driver="ssh", source=str(ssh_cfg)),
    )
    assert disc["found"][0]["saved"] is True
    removed = _conforms(
        "runtimes.remove",
        _call(client, "runtimes.remove", driver="ssh", name="legacy-box"),
    )
    assert all(r["name"] != "legacy-box" for r in removed["runtimes"])


# INV-DAEMON-004
def test_inv_daemon_004_opt_in_auto_default_pbt() -> None:
    """INV-DAEMON-004 (PBT, 120 trials): omitted/non-true auto never opts into auto-selection."""
    from hmz.daemon._internal.settings import machines_in

    rng = random.Random(20261224)  # noqa: S311
    alphabet = string.ascii_lowercase + string.digits
    path = _settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)

    for trial in range(120):
        name = "m" + "".join(rng.choices(alphabet, k=6))
        host = f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
        table = rng.choice(["machines", "runtimes"])
        mode = rng.choice(["omitted", "false", "true", "str_true", "int_one"])
        lines = ["spelling = 2", "", f"[{table}.ssh.{name}]", f'host = "{host}"']
        if mode == "false":
            lines.append("auto = false")
        elif mode == "true":
            lines.append("auto = true")
        elif mode == "str_true":
            lines.append('auto = "true"')
        elif mode == "int_one":
            lines.append("auto = 1")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        machines_section = machines_in()
        entry = machines_section["ssh"][name]
        expected_auto = mode == "true"
        assert entry.get("auto", False) is expected_auto, (
            f"trial {trial} ({table}, mode={mode}): got {entry!r}"
        )
