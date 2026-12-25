"""Black-box acceptance tests for `hmz machine` and deprecated `hmz runtime`.

Covers REQ-CLI-005, REQ-CLI-006, REQ-CLI-007, REQ-CLI-008, INV-CLI-003.
"""

from __future__ import annotations

import json
from typing import Any
from unittest import mock

import pytest

from hmz.cli import main, tree
from hmz.cli._internal.words import t
from hmz.sdk.families.runtimes import Checked, Discovered, Driver, Listed, Runtime

SCHEMAS: dict[str, dict[str, Any]] = {
    "ssh": {
        "properties": {
            "name": {"type": "string", "default": "", "readOnly": True},
            "host": {"type": "string", "default": ""},
            "port": {"type": "integer", "default": 0},
            "alias": {"type": "string", "default": ""},
            "made": {"type": "string", "default": "typed", "readOnly": True},
        }
    },
    "docker": {
        "properties": {
            "endpoint": {"type": "string", "default": "local"},
        }
    },
}


def _driver(id_: str) -> Driver:
    said = {"id": id_, "name": id_.title(), "source": "builtin"}
    return Driver(
        id_,
        id_.title(),
        f"A {id_} machine.",
        "builtin",
        SCHEMAS[id_],
        id_ == "ssh",
        said,
    )


def _listed(*machines: Any) -> Listed:
    return Listed({"host": "here", "cpus": 8}, machines)


def _box() -> Any:
    return Runtime(
        "ssh",
        "gpu-box",
        {"host": "gpu-box", "port": 22, "made": "typed"},
        "/srv/repo",
        ("docker:lab",),
    )


@pytest.fixture
def machines_client(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """Mock daemon client reached by `hmz machine` and `hmz runtime`."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    listed = _listed(_box())
    client.machines.list.return_value = listed
    client.machines.set.return_value = listed
    client.machines.remove.return_value = _listed()
    client.machines.drivers.return_value = (_driver("ssh"), _driver("docker"))
    client.machines.discover.return_value = (
        Discovered("gpu-box", {"alias": "gpu-box", "made": "imported"}, True),
        Discovered("lab-2", {"alias": "lab-2", "made": "imported"}, False),
    )
    client.runtimes = client.machines
    return client


def test_req_cli_005_machine_list_json_and_unknown_subcommand(
    machines_client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-005: `hmz machine list --json` emits `{local, machines}` with clean stderr."""
    assert main(["machine", "list", "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    payload = json.loads(captured.out)
    assert "local" in payload
    assert "machines" in payload
    assert len(payload["machines"]) == 1
    assert payload["machines"][0]["name"] == "gpu-box"
    machines_client.machines.list.assert_called()

    with pytest.raises(SystemExit) as raised:
        main(["machine", "bogus"])
    assert raised.value.code == 2
    assert capsys.readouterr().err


def test_req_cli_005_machine_check_unreachable_exits_1(
    machines_client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-005: `hmz machine check` exits 1 when `reached` is false."""
    said: dict[str, Any] = {"reached": False, "said": "offline"}
    machines_client.machines.check.return_value = Checked(
        False, "offline", 0.0, 0, (), (), said
    )
    assert main(["machine", "check", "ssh", "offline-box"]) == 1
    assert "reached" in capsys.readouterr().out


def test_req_cli_006_machine_add_auto_true_false_and_invalid(
    machines_client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-006: `hmz machine add` forwards `auto=true|false` and rejects non-booleans."""
    assert main(["machine", "add", "ssh", "gpu-box", "host=gpu-box", "auto=true"]) == 0
    assert capsys.readouterr().out == "Saved\n"
    _, kwargs = machines_client.machines.set.call_args
    assert kwargs["auto"] is True

    machines_client.machines.set.reset_mock()
    assert main(["machine", "add", "ssh", "gpu-box", "host=gpu-box", "auto=false"]) == 0
    _, kwargs = machines_client.machines.set.call_args
    assert kwargs["auto"] is False

    machines_client.machines.set.reset_mock()
    with pytest.raises(SystemExit) as raised:
        main(["machine", "add", "ssh", "gpu-box", "host=gpu-box", "auto=maybe"])
    assert raised.value.code == 2
    assert capsys.readouterr().err
    machines_client.machines.set.assert_not_called()


def test_req_cli_007_and_inv_cli_003_runtime_alias_deprecation_stream_isolation(
    machines_client: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-007 & INV-CLI-003: `hmz runtime` forwards to `hmz machine` and warns on stderr."""
    assert main(["runtime", "list"]) == 0
    captured = capsys.readouterr()
    assert "hmz machine" in captured.err
    assert "hmz machine" not in captured.out
    assert "gpu-box" in captured.out

    assert main(["runtime", "list", "--json"]) == 0
    captured = capsys.readouterr()
    assert "hmz machine" in captured.err
    assert "hmz machine" not in captured.out
    payload = json.loads(captured.out)
    assert "local" in payload
    assert "machines" in payload or "runtimes" in payload


def test_req_cli_008_env_commands_preserved_without_conflict() -> None:
    """REQ-CLI-008: `hmz env` remains registered alongside `hmz machine` without conflict."""
    cmds = tree.commands()
    assert "machine" in cmds
    assert "env" in cmds
    assert "runtime" in cmds
    machine_subs = {sub.name for sub in cmds["machine"].commands}
    env_subs = {sub.name for sub in cmds["env"].commands}
    assert {
        "list",
        "drivers",
        "show",
        "add",
        "rm",
        "check",
        "discover",
        "import",
    } <= machine_subs
    assert {"list", "rm"} <= env_subs


def test_machine_help_texts_within_thirty_words() -> None:
    """Architecture rule: every help text of `hmz machine` is <= 30 words."""
    for text in tree.commands()["machine"].texts():
        assert len(t(text).split()) <= 30, text
