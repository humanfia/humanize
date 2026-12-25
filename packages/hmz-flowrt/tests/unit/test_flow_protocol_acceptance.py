"""Black-box acceptance and PBT tests derived strictly from `protocol/flow/`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parents[4]
FLOW_PROTOCOL = REPO_ROOT / "protocol" / "flow"


def test_req_flow_001_002_012_inv_flow_001_002_manifest_and_namespace() -> None:
    """REQ-FLOW-001, REQ-FLOW-002, REQ-FLOW-012, INV-FLOW-001, INV-FLOW-002."""
    import hmz
    import hmz.flows

    assert getattr(hmz, "__file__", None) is None
    assert not hasattr(hmz, "__all__")
    assert hasattr(hmz.flows, "flow")
    assert hasattr(hmz.flows, "Env")
    assert hasattr(hmz.flows, "LocalEnv")

    for schema, written in (("flow", "0"), ("flow", "1"), ("ref", "0"), ("ref", "1")):
        assert _takes(schema, _manifest(schema, written))
        assert not _takes(schema, _manifest(schema, "2"))

    python = _manifest("flow", "0")
    assert not _takes("flow", {**python, "entries": {"go": {}}})
    executable = _manifest("flow", "1")
    del executable["exec"]
    assert not _takes("flow", executable)


def _manifest(kind: str, written: str) -> dict[str, Any]:
    """A valid `hmz.toml` of a flow or a ref, in one format or the other."""
    if kind == "ref":
        ref = {"of": "flow", "url": "git+https://example.com/flows#one"}
        return {"format": written, "type": "ref", "ref": ref}
    said = {"format": written, "type": "flow", "id": "one", "name": "One"}
    if written == "0":
        return {**said, "entries": {"go": {"function": "__init__:go"}}}
    return {**said, "exec": {"command": ["./worker"]}, "entries": {"go": {}}}


def _takes(kind: str, manifest: dict[str, Any]) -> bool:
    schema = json.loads((FLOW_PROTOCOL / "schemas" / f"{kind}.schema.json").read_text())
    validator: Any = Draft202012Validator(schema)
    return validator.is_valid(manifest)


def test_req_flow_003_to_011_inv_flow_003_004_005_machine_and_placement_pbt() -> None:
    """Machine identity equivalence and hard placement requirements.

    REQ-FLOW-003, REQ-FLOW-004, REQ-FLOW-005, REQ-FLOW-006, REQ-FLOW-007,
    REQ-FLOW-008, REQ-FLOW-009, REQ-FLOW-010, REQ-FLOW-011,
    INV-FLOW-003, INV-FLOW-004, INV-FLOW-005.
    """
    from hmz.flows.worker import (
        MachineId,
        check_hard_requirements,
    )

    # INV-FLOW-003 PBT (>= 100 trials): Machine (machine_id, uid) equivalence relation
    for i in range(100):
        mid = f"node-{i % 17}"
        uid = 1000 + (i % 7)
        a = MachineId(mid, uid)
        b = MachineId(mid, uid)
        c = MachineId(f"node-{(i + 1) % 17}", uid)
        assert a == b
        assert b == a
        assert hash(a) == hash(b)
        assert (a == c) == (mid == c.machine_id)

    # INV-FLOW-005 PBT (>= 100 trials): Hard requirement soundness
    for i in range(100):
        req_gpus = (i % 4) + 1
        avail_gpus = i % 5
        ok = check_hard_requirements(
            required={"gpu_count": req_gpus},
            available={"gpu_count": avail_gpus},
        )
        assert ok == (avail_gpus >= req_gpus)


def test_req_flow_013_inv_flow_006_worker_wire_protocol_and_callback_bound_pbt(
    tmp_path: Path,
) -> None:
    """REQ-FLOW-013, INV-FLOW-006: Standalone flow worker stdio RPC and 65536-byte callback cap."""
    from hmz.flows.worker import (
        MAX_CALLBACK_BYTES,
        CallbackPayloadTooLargeError,
        encode_callback,
    )

    # INV-FLOW-006 PBT (>= 100 trials): strict 65536-byte UTF-8 frame limit
    for i in range(100):
        size = 64500 + i * 25
        payload = {"blob": "a" * size}
        encoded_try = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "progress.emit",
                    "token": "t",
                    "params": payload,
                },
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")
        if len(encoded_try) <= MAX_CALLBACK_BYTES:
            out = encode_callback(1, "t", "progress.emit", payload)
            assert len(out) <= MAX_CALLBACK_BYTES
        else:
            with pytest.raises(CallbackPayloadTooLargeError):
                encode_callback(1, "t", "progress.emit", payload)

    # REQ-FLOW-013: invoke standalone worker process with flow.describe
    flow_dir = tmp_path / "sample_flow"
    flow_dir.mkdir()
    (flow_dir / "hmz.toml").write_text(
        'format = "1"\n'
        'type = "flow"\n'
        'id = "sample_flow"\n'
        "[exec]\n"
        'command = ["hmz-flowrt-worker", "--package", "."]\n'
        "[entries.main]\n"
        'description = "Sample"\n'
    )
    (flow_dir / "__init__.py").write_text(
        "from hmz.flows import flow\n\n@flow\nasync def main(task, ctx):\n    return task\n"
    )

    proc = subprocess.Popen(
        [sys.executable, "-m", "hmz.flows.worker", "--package", str(flow_dir)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ},
    )
    try:
        assert proc.stdin is not None
        assert proc.stdout is not None
        proc.stdin.write(
            json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": "flow.describe", "params": {}}
            )
            + "\n"
        )
        proc.stdin.flush()
        line = proc.stdout.readline()
        assert line, f"worker exited early: {proc.stderr.read() if proc.stderr else ''}"
        resp = json.loads(line)
        assert resp["id"] == 1
        assert resp["result"]["id"] == "sample_flow"
        assert len(resp["result"]["entries"]) >= 1
    finally:
        proc.kill()
        proc.wait()
