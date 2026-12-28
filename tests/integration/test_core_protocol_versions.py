"""Every place a protocol's version is stated says the version its owner speaks.

The daemon, the coganchor controller and the coganchor node channel each say their protocol's
version once, and `.github/scripts/protocol_versions.py` writes it wherever else it is stated --
the protocol documents, the page's client, the docs. Held here to be what that writes now: a
version moved without its copies is a document that describes another protocol than the one served.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]


def _script() -> ModuleType:
    at = ROOT / ".github/scripts/protocol_versions.py"
    spec = importlib.util.spec_from_file_location("protocol_versions", at)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_copy_of_a_protocol_version_is_its_owners() -> None:
    script = _script()

    assert script.stale() == [], (
        "a protocol version is stale: "
        "run `uv run python .github/scripts/protocol_versions.py`"
    )
    assert script.main(["protocol_versions.py", "--check"]) == 0
