"""What the Python workers and driver hosts know of where text and JSON stand is the contracts'."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import hmz.envdrivers
import hmz.flows
from hmz.drivers.harnessdriving.faults import FAULTS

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


#: The errors a driver of environments raises, of its own.
ENVS = ("EnvError", "EnvUnavailable", "EnvConnectionError", "ResourceUnmet")

#: The kinds the process of a harness driver answers a failure with that is no fault of a turn's.
OTHERS = ("HarnessNotInstalled", "SessionError", "UnsupportedOperation")


@pytest.mark.parametrize("kind", sorted({*FAULTS.values(), *OTHERS, *ENVS}))
def test_every_kind_a_driver_s_process_fails_with_is_an_error_a_flow_catches(
    kind: str,
) -> None:
    """REQ-ENVDRV-026, REQ-HRNDRV-010: it crosses the wire by its name alone."""
    assert issubclass(getattr(hmz.flows, kind), Exception)


@pytest.mark.parametrize("kind", ENVS)
def test_an_error_of_a_driver_of_environments_stands_as_the_one_of_a_flow(
    kind: str,
) -> None:
    """REQ-ENVDRV-026: whoever tells them apart by what they are does so alike."""
    own, flows = getattr(hmz.envdrivers, kind), getattr(hmz.flows, kind)
    assert own is not flows
    for one in (*ENVS, "ConnectionError"):
        within = getattr(hmz.envdrivers, one, ConnectionError)
        said = getattr(hmz.flows, one, ConnectionError)
        assert issubclass(own, within) == issubclass(flows, said), one
