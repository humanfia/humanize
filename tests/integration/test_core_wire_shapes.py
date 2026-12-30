"""What the Python workers and driver hosts know of where text and JSON stand is the contracts'."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]


def _script() -> ModuleType:
    at = ROOT / "packages/hmz-flowrt/scripts/wire_shapes.py"
    spec = importlib.util.spec_from_file_location("wire_shapes", at)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_copy_is_what_it_is_written_from() -> None:
    script = _script()

    # The shapes of each contract, and the codec that the processes of drivers hold their own of.
    assert len(script.copies()) == 3
    assert script.stale() == [], (
        "a copy of a contract's shapes, or of the codec, is stale: "
        "run `uv run python packages/hmz-flowrt/scripts/wire_shapes.py`"
    )
    assert script.main(["wire_shapes.py", "--check"]) == 0
