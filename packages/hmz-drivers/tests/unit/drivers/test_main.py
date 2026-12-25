"""The process a driver runs in, up to the driver: its hello, its pipes and its end.

REQ-HRNDRV-008, REQ-HRNDRV-009, REQ-HRNDRV-022, REQ-ENVDRV-007 and REQ-ENVDRV-008.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from pathlib import Path

KINDS = ("harness-driver", "env-driver")


def hello(root: Path, **changed: Any) -> dict[str, Any]:
    plugin = {"id": "one", "root": str(root), "format": "0", "object": "one:One"}
    owner = {"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"}
    return {"protocol": "1", "owner": owner, "plugin": plugin, **changed}


def package(root: Path, kind: str) -> Path:
    (root / "hmz.toml").write_text(f'format = "0"\ntype = "{kind}"\nid = "one"\n')
    return root


def told(*calls: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """What a process answers to calls sent at once, whose input ends after them."""
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        for n, (method, params) in enumerate(calls)
    ]
    ran = subprocess.run(
        [sys.executable, "-Pm", "hmz.drivers"],
        input="".join(f"{line}\n" for line in lines),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return sorted(map(json.loads, ran.stdout.splitlines()), key=lambda one: one["id"])


def kind(answer: dict[str, Any]) -> str:
    return answer["error"]["data"]["kind"]


@pytest.mark.parametrize("of", KINDS)
def test_nothing_is_served_before_the_hello(tmp_path: Path, of: str) -> None:
    said = hello(package(tmp_path, of))

    first, opened, second, unknown = told(
        ("driver.info", {}),
        ("driver.hello", said),
        ("driver.hello", said),
        ("no.such", {}),
    )

    assert kind(first) == "InvalidRequest"
    assert opened["result"] == {"protocol": "1"}
    assert kind(second) == "InvalidRequest"
    assert unknown["error"]["code"] == -32601
    assert kind(unknown) == "MethodNotFound"


def test_a_hello_that_is_refused_may_be_said_again(tmp_path: Path) -> None:
    root = package(tmp_path, "env-driver")
    plugin = hello(root)["plugin"]

    *refused, opened = told(
        ("driver.hello", hello(root, protocol="2")),
        ("driver.hello", hello(root, more=1)),
        (
            "driver.hello",
            hello(root, owner={"pid": 0, "started": "2026-01-01T00:00:00Z"}),
        ),
        ("driver.hello", hello(root, plugin={**plugin, "format": "2"})),
        ("driver.hello", hello(root, plugin={**plugin, "root": "there"})),
        ("driver.hello", hello(root, plugin={**plugin, "root": str(root / "none")})),
        ("driver.hello", hello(root)),
    )

    assert refused[0]["error"]["code"] == 426
    assert [kind(one) for one in refused] == [
        "ProtocolMismatch",
        *["InvalidParams"] * 5,
    ]
    assert opened["result"] == {"protocol": "1"}


def test_an_end_with_nothing_said_is_no_failure() -> None:
    assert told() == []


def test_the_conversation_is_kept_from_what_runs_in_it() -> None:
    script = """
import os, subprocess, sys
from hmz.drivers.__main__ import _pipes
reads, writes = _pipes()
print("printed", flush=True)
said = subprocess.run(["cat"], stdout=subprocess.PIPE, check=True).stdout
subprocess.run(["echo", "echoed"], check=True)
writes.write(reads.readline() + b"cat read %d" % len(said))
writes.flush()
"""
    ran = subprocess.run(
        [sys.executable, "-Pc", script],
        input="one\ntwo\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    assert ran.stdout == "one\ncat read 0"
    assert ran.stderr == "printed\nechoed\n"
