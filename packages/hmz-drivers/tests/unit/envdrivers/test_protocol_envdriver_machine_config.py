"""Black-box protocol tests for envdriver machine config changes.

Covers:
- REQ-ENVDRV-003: OpenRequest machine field with runtime input alias
- REQ-ENVDRV-004: Removal of Sandbox.placement_harness
- INV-ENVDRV-002: OpenRequest alias normalization and JSON round-trip (PBT, >= 100 trials)
"""

from __future__ import annotations

import json
import random
import string
from typing import Any

import pydantic
import pytest

from hmz.envdrivers import OpenRequest, Resources, Sandbox


# REQ-ENVDRV-003
def test_req_envdrv_003_open_request_machine_field_and_runtime_alias() -> None:
    """REQ-ENVDRV-003: OpenRequest exposes machine, accepts runtime alias, serializes machine."""
    # Scenario 1: Constructing and serializing OpenRequest with machine
    req = OpenRequest(name="run-1-box", machine="gpu-box", role="box", workdir="/work")
    assert req.machine == "gpu-box"
    dumped = json.loads(req.model_dump_json())
    assert dumped["machine"] == "gpu-box"
    assert "runtime" not in dumped

    # Scenario 2: Validating legacy OpenRequest input using runtime alias
    legacy_payload = {
        "name": "run-2-box",
        "runtime": "gpu-box",
        "role": "box",
        "workdir": "/work",
    }
    from_dict = OpenRequest.model_validate(legacy_payload)
    assert from_dict.machine == "gpu-box"
    from_json = OpenRequest.model_validate_json(json.dumps(legacy_payload))
    assert from_json.machine == "gpu-box"
    open_req_cls: Any = OpenRequest
    from_kw = open_req_cls(
        name="run-3-box", runtime="gpu-box", role="box", workdir="/work"
    )
    assert from_kw.machine == "gpu-box"

    # Scenario 3: Rejecting OpenRequest missing both machine and runtime
    with pytest.raises(pydantic.ValidationError):
        OpenRequest.model_validate(
            {"name": "run-4-box", "role": "box", "workdir": "/work"}
        )


# REQ-ENVDRV-004
def test_req_envdrv_004_sandbox_placement_harness_removed() -> None:
    """REQ-ENVDRV-004: Sandbox omits placement_harness from fields, schema, and output."""
    # Scenario 1: Inspecting Sandbox fields and JSON schema
    assert "placement_harness" not in Sandbox.model_fields
    assert "placement_harness" not in Sandbox.model_json_schema()["properties"]

    # Scenario 2: Serializing a Sandbox instance
    sandbox = Sandbox(
        handle="h-1",
        target="local",
        workdir="/work",
        resources=Resources(cpu_count=2),
    )
    dumped_dict = sandbox.model_dump()
    dumped_json = sandbox.model_dump_json()
    assert "placement_harness" not in dumped_dict
    assert "placement_harness" not in json.loads(dumped_json)


# INV-ENVDRV-002
def test_inv_envdrv_002_open_request_alias_normalization_and_roundtrip_pbt() -> None:
    """INV-ENVDRV-002 (PBT, 120 trials): machine and runtime inputs normalize and round-trip."""
    rng = random.Random(20261224)  # noqa: S311
    ident_chars = string.ascii_lowercase + string.digits + "-_"

    for trial in range(120):
        name = "req-" + "".join(rng.choices(ident_chars, k=rng.randint(1, 12)))
        machine_val = "".join(rng.choices(ident_chars, k=rng.randint(0, 14)))
        role = "".join(rng.choices(ident_chars, k=rng.randint(0, 10)))
        workdir = rng.choice(["/work", "/srv/app", "~/proj", f"/tmp/w{trial}"])
        cpu_count = rng.randint(0, 64)
        memory = rng.randint(0, 64 * 1024**3)
        gpu_count = rng.randint(0, 8)
        gpu_memory = rng.randint(0, 80 * 1024**3)
        image = rng.choice(["", "ubuntu:24.04", f"repo/img:{trial}"])
        needs = ["ptrace"] if rng.random() < 0.3 else []
        labels = {f"k{i}": f"v{rng.randint(0, 99)}" for i in range(rng.randint(0, 3))}

        common = {
            "name": name,
            "role": role,
            "workdir": workdir,
            "cpu_count": cpu_count,
            "memory": memory,
            "gpu_count": gpu_count,
            "gpu_memory": gpu_memory,
            "image": image,
            "needs": needs,
            "labels": labels,
        }
        via_machine = OpenRequest.model_validate({**common, "machine": machine_val})
        via_runtime = OpenRequest.model_validate({**common, "runtime": machine_val})

        assert via_machine == via_runtime, f"trial {trial}: normalization diverged"
        assert via_machine.machine == machine_val

        serialized = via_runtime.model_dump_json()
        parsed = json.loads(serialized)
        assert "runtime" not in parsed
        assert parsed["machine"] == machine_val

        roundtripped = OpenRequest.model_validate_json(serialized)
        assert roundtripped == via_machine
        assert roundtripped.machine == machine_val
