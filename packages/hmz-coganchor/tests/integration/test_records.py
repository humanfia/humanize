"""The records a machine's `coganchor` processes leave for whoever looks for them."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from jsonschema import Draft202012Validator

from hmz.coganchor import binary

if TYPE_CHECKING:
    from collections.abc import Iterator

SCHEMAS = Path(__file__).resolve().parents[4] / "protocol" / "coganchor" / "schemas"

#: Each record, by whose it is: what starts that, and where its record is written.
STARTED = {
    "controller": ("controller", "--socket", "{at}/c.sock", "--record", "{at}/r.json"),
    "cog": ("attach", "cog"),
    "anchor": ("attach", "anchor"),
    "node": ("attach", "node"),
}


@pytest.fixture
def runtime(tmp_path: Path) -> Iterator[Path]:
    """A runtime directory of the test's own, everything recorded in it stopped after."""
    yield tmp_path
    for record in (*tmp_path.glob("hmz/*.json"), *tmp_path.glob("r.json")):
        os.kill(json.loads(record.read_text())["pid"], signal.SIGTERM)


@pytest.mark.parametrize("kind", STARTED)
def test_a_record_is_as_its_schema_states(runtime: Path, kind: str) -> None:
    """INV-COGANCHOR-001."""
    schema: dict[str, Any] = json.loads(
        (SCHEMAS / f"{kind}-record.schema.json").read_text()
    )
    held: Any = Draft202012Validator(schema)
    record = runtime / ("r.json" if kind == "controller" else f"hmz/{kind}.json")
    began = time.time()
    started = subprocess.Popen(
        [str(binary.here()), *(one.format(at=runtime) for one in STARTED[kind])],
        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime)},
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert started.stdin is not None
    if kind == "controller":
        # It reads its secrets to the end of its standard input before it does anything.
        started.stdin.close()
    try:
        while not record.exists():
            assert time.time() < began + 30, f"no {record.name} was written"
            time.sleep(0.02)
        said = json.loads(record.read_text())
        held.validate(said)
        assert record.stat().st_mode & 0o777 == 0o600
        # What it says is so: a process that runs, started just now, behind that socket.
        os.kill(said["pid"], 0)
        assert began - 5 < said["started"] < time.time() + 5
        while not Path(said["socket"]).is_socket():
            assert time.time() < began + 30, "its socket was never bound"
            time.sleep(0.02)
        assert Path(said["socket"]).is_absolute()
    finally:
        started.stdin.close()
        started.terminate()
        started.wait(30)
