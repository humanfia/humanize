"""Black-box acceptance tests for `--flow-env` and `-e` LocalEnv overrides on `hmz run`.

Covers REQ-CLI-009, REQ-CLI-010, INV-CLI-004.
"""

from __future__ import annotations

import random
import string
from types import SimpleNamespace
from unittest import mock

import pytest

import hmz.cli._internal.migration as _hmz_migration
import hmz.sdk
from hmz.cli import main, tree
from hmz.sdk.families.epics import Started
from hmz.sdk.lines import read as read_run_line


def _mock_attached() -> mock.MagicMock:
    attached = mock.MagicMock()
    attached.__enter__.return_value = attached
    attached.__exit__.return_value = None
    attached.start.return_value = Started(1, "", "/tmp/ws", "attempt-1")
    return attached


def _mock_streaming_runtime(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    running = mock.Mock()
    running.epic = None
    held = mock.Mock()

    def _read(argv: list[str]) -> object:
        return read_run_line(argv, None)

    held.read.side_effect = _read
    held.run.return_value = running
    monkeypatch.setattr(hmz.sdk, "Hmz", mock.Mock(return_value=held), raising=False)
    monkeypatch.setattr(_hmz_migration, "notice", mock.Mock())
    return held


def test_req_cli_009_flow_env_saved_machine_streaming(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-009: `hmz run -f demo --flow-env ssh@gpu-box/srv/work` forwards flow_env."""
    held = _mock_streaming_runtime(monkeypatch)
    assert (
        main(["run", "-f", "demo", "--flow-env", "ssh@gpu-box/srv/work", "run task"])
        == 0
    )
    assert capsys.readouterr().err == ""
    _, kwargs = held.run.call_args
    assert kwargs["flow_env"] == "ssh@gpu-box/srv/work"


def test_req_cli_009_flow_env_adhoc_address_streaming(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-009: `hmz run -f demo --flow-env ssh@[user@host:2222]/srv/work` forwards flow_env."""
    held = _mock_streaming_runtime(monkeypatch)
    spec = "ssh@[user@host:2222]/srv/work"
    assert main(["run", "-f", "demo", "--flow-env", spec, "run task"]) == 0
    assert capsys.readouterr().err == ""
    _, kwargs = held.run.call_args
    assert kwargs["flow_env"] == spec


def test_req_cli_009_flow_env_malformed_rejected_with_exit_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-009: malformed `--flow-env` exits 2 with stderr diagnostic and no start RPC."""
    held = _mock_streaming_runtime(monkeypatch)
    with pytest.raises(SystemExit) as raised:
        main(["run", "-f", "demo", "--flow-env", "://bad-spec", "run task"])
    assert raised.value.code == 2
    assert capsys.readouterr().err
    held.run.assert_not_called()


def test_req_cli_009_flow_env_start_subcommand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-009: `hmz run start --flow-env` validates and forwards flow_env to epic.start."""
    client = mock.Mock()
    attached = _mock_attached()
    client.epics.attach.return_value = attached
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))

    assert (
        main(
            [
                "run",
                "start",
                "demo",
                "run task",
                "--flow-env",
                "ssh@gpu-box/srv/work",
            ]
        )
        == 0
    )
    _, kwargs = attached.start.call_args
    assert kwargs["flow_env"] == "ssh@gpu-box/srv/work"

    attached.start.reset_mock()
    assert main(["run", "start", "demo", "run task", "--flow-env", "://bad-spec"]) == 2
    assert capsys.readouterr().err
    attached.start.assert_not_called()


def test_req_cli_010_override_local_env_role_via_e(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-010: `-e local=ssh@gpu-box/srv/work` forwards LocalEnv override without error."""
    client = mock.Mock()
    attached = _mock_attached()
    client.epics.attach.return_value = attached
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))

    assert (
        main(
            [
                "run",
                "start",
                "demo",
                "run task",
                "-e",
                "local=ssh@gpu-box/srv/work",
            ]
        )
        == 0
    )
    _, kwargs = attached.start.call_args
    assert kwargs["envs"] == {"local": "ssh@gpu-box/srv/work"}
    assert capsys.readouterr().err == ""


def test_req_cli_010_reject_duplicate_local_env_bindings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-CLI-010: duplicate `-e local=...` bindings exit 2 with stderr diagnostic."""
    held = _mock_streaming_runtime(monkeypatch)
    with pytest.raises(SystemExit) as raised:
        main(
            [
                "run",
                "-f",
                "demo",
                "-e",
                "local=ssh@box1/a",
                "-e",
                "local=ssh@box2/b",
                "run task",
            ]
        )
    assert raised.value.code == 2
    assert capsys.readouterr().err
    held.run.assert_not_called()

    client = mock.Mock()
    attached = _mock_attached()
    client.epics.attach.return_value = attached
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    assert (
        main(
            [
                "run",
                "start",
                "demo",
                "run task",
                "-e",
                "local=ssh@box1/a",
                "-e",
                "local=ssh@box2/b",
            ]
        )
        == 2
    )
    assert capsys.readouterr().err
    attached.start.assert_not_called()


def _accepts_flow_env(spec: str) -> bool:
    try:
        line = read_run_line(["-f", "demo", "--flow-env", spec, "task"], None)
    except SystemExit:
        return False
    return line.flow_env == spec


def _accepts_env_role(spec: str, monkeypatch: pytest.MonkeyPatch) -> bool:
    # Stub out daemon `flows.parse` so we test purely CLI/SDK local grammar validation.
    fake_client = mock.MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.__exit__.return_value = None
    fake_client.flows.parse.return_value = SimpleNamespace(agents=(), envs=())
    monkeypatch.setattr(
        "hmz.sdk.client.Client.local",
        mock.Mock(return_value=fake_client),
        raising=False,
    )
    try:
        read_run_line(["-f", "demo", "-e", f"work={spec}", "task"], None)
    except SystemExit:
        return False
    return True


def _gen_spec(rng: random.Random, valid: bool) -> str:
    drivers = ("local", "ssh", "docker", "swarm", "apple-container", "slurm")
    if valid:
        driver = rng.choice(drivers)
        form = rng.choice(("bare", "machine", "host"))
        workdir = (
            ""
            if rng.random() < 0.35
            else "/"
            + "/".join(
                "".join(rng.choices(string.ascii_lowercase + string.digits, k=4))
                for _ in range(rng.randint(1, 3))
            )
        )
        if form == "bare":
            return f"{driver}{workdir}"
        if form == "machine":
            machine = "m-" + "".join(
                rng.choices(string.ascii_lowercase + string.digits, k=4)
            )
            return f"{driver}@{machine}{workdir}"
        login = "" if rng.random() < 0.4 else "user@"
        port = "" if rng.random() < 0.4 else f":{rng.randint(1, 65535)}"
        host = f"{login}host-{rng.randint(1, 99)}.example{port}"
        return f"{driver}@[{host}]{workdir}"

    bad_forms = (
        "://bad-spec",
        "SSH@gpu-box/srv",
        "123driver@box",
        "ssh@/srv",
        "ssh@[]/srv",
        "ssh@[unclosed/srv",
        "ssh@box/has space",
        "ssh@[host:999999]/srv",
        "ssh@box:bad",
        "@box/srv",
        "/only/path",
        "ssh@[host]relative",
    )
    return rng.choice(bad_forms)


def test_inv_cli_004_unified_env_spec_grammar_consistency_pbt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-CLI-004: PBT (>=100 trials) verifying `--flow-env SPEC` matches `-e ROLE=SPEC`."""
    rng = random.Random(20261224)  # noqa: S311 -- deterministic PBT seed
    for idx in range(120):
        valid = idx % 2 == 0
        spec = _gen_spec(rng, valid=valid)
        flow_ok = _accepts_flow_env(spec)
        env_ok = _accepts_env_role(spec, monkeypatch)
        assert flow_ok == valid, f"trial {idx}: flow_env expected {valid} for {spec!r}"
        assert flow_ok == env_ok, (
            f"trial {idx}: grammar mismatch for {spec!r}: "
            f"--flow-env={flow_ok} vs -e={env_ok}"
        )
