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


def test_every_copy_of_the_shapes_is_its_contracts() -> None:
    script = _script()

    assert script.stale() == [], (
        "a contract's shapes are stale: "
        "run `uv run python packages/hmz-flowrt/scripts/wire_shapes.py`"
    )
    assert script.main(["wire_shapes.py", "--check"]) == 0
