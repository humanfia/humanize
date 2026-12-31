"""What an env driver is asked to open a machine with, and the sandbox it answers."""

from __future__ import annotations

import json
import random
import string
from typing import Any

import pydantic
import pytest

from hmz.envdrivers import OpenRequest, Resources, Sandbox

LEAST: dict[str, Any] = {"name": "run-1-box", "role": "box", "workdir": "/work"}


def test_a_request_names_its_machine() -> None:
    made = OpenRequest(**LEAST, machine="gpu-box")
    assert made.machine == "gpu-box"
    assert json.loads(made.model_dump_json())["machine"] == "gpu-box"
    assert OpenRequest.model_validate({**LEAST, "machine": "gpu-box"}) == made


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({}, "machine"),
        ({"runtime": "gpu-box"}, "runtime"),
        ({"machine": "gpu-box", "runtime": "gpu-box"}, "runtime"),
        ({"machine": "gpu-box", "placement": "a"}, "placement"),
        ({"machine": 1}, "machine"),
    ],
)
def test_a_request_of_other_fields_is_refused(said: dict[str, Any], why: str) -> None:
    with pytest.raises(pydantic.ValidationError, match=why):
        OpenRequest.model_validate({**LEAST, **said})
    with pytest.raises(pydantic.ValidationError, match=why):
        OpenRequest.model_validate_json(json.dumps({**LEAST, **said}))
    with pytest.raises(pydantic.ValidationError, match=why):
        OpenRequest(**LEAST, **said)


def test_a_request_is_written_as_it_was_read() -> None:
    rng = random.Random(20261224)  # noqa: S311
    letters = string.ascii_lowercase + string.digits + "-_"

    def word(least: int, most: int) -> str:
        return "".join(rng.choices(letters, k=rng.randint(least, most)))

    for trial in range(120):
        said = {
            "name": "req-" + word(1, 12),
            "machine": word(0, 14),
            "role": word(0, 10),
            "workdir": rng.choice(["/work", "/srv/app", "~/proj", f"/tmp/w{trial}"]),
            "cpu_count": rng.randint(0, 64),
            "memory": rng.randint(0, 64 * 1024**3),
            "gpu_count": rng.randint(0, 8),
            "gpu_memory": rng.randint(0, 80 * 1024**3),
            "image": rng.choice(["", "ubuntu:24.04", f"repo/img:{trial}"]),
            "needs": ["ptrace"] if rng.random() < 0.3 else [],
            "labels": {f"k{i}": word(0, 3) for i in range(rng.randint(0, 3))},
        }
        read = OpenRequest.model_validate(said)
        written = read.model_dump_json()

        assert json.loads(written) == said
        assert OpenRequest.model_validate_json(written) == read


def test_a_sandbox_says_nothing_of_where_a_harness_is_placed() -> None:
    assert "placement_harness" not in Sandbox.model_fields
    assert "placement_harness" not in Sandbox.model_json_schema()["properties"]
    made = Sandbox(
        handle="h-1",
        target="local",
        workdir="/work",
        resources=Resources(cpu_count=2),
    )
    assert "placement_harness" not in made.model_dump()
    assert "placement_harness" not in json.loads(made.model_dump_json())
