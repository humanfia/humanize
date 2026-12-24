"""`hmz.sdk`: what a tool outside Humanize reaches it through, each name where it is written."""

from __future__ import annotations

import pytest

import hmz.model
import hmz.model.asks
import hmz.sdk
import hmz.sdk.accounts
import hmz.sdk.envdrivers
import hmz.sdk.epics
import hmz.sdk.flows
import hmz.sdk.harnessdrivers
import hmz.sdk.nous
import hmz.sdk.running
import hmz.sdk.runtimes


@pytest.mark.parametrize(
    ("name", "layer"),
    [
        ("Accounts", hmz.sdk.accounts),
        ("Ask", hmz.model.asks),
        ("Epics", hmz.sdk.epics),
        ("NousBook", hmz.sdk.nous),
        ("Flows", hmz.sdk.flows),
        ("Flowverses", hmz.sdk.flows),
        ("Hmz", hmz.sdk.running),
        ("Refused", hmz.model),
        ("Run", hmz.sdk.running),
        ("Runtimes", hmz.sdk.runtimes),
        ("EnvDrivers", hmz.sdk.envdrivers),
        ("HarnessDrivers", hmz.sdk.harnessdrivers),
    ],
)
def test_each_name_is_the_object_its_layer_holds(name: str, layer: object) -> None:
    assert getattr(hmz.sdk, name) is getattr(layer, name)


def test_all_is_exactly_the_thirteen_names() -> None:
    assert hmz.sdk.__all__ == [
        "Accounts",
        "Ask",
        "EnvDrivers",
        "Epics",
        "Flows",
        "Flowverses",
        "HarnessDrivers",
        "Hmz",
        "Machines",
        "NousBook",
        "Refused",
        "Run",
        "Runtimes",
    ]


def test_the_sdk_offers_no_fakes() -> None:
    with pytest.raises(AttributeError, match="no attribute 'fakes'"):
        getattr(hmz.sdk, "fakes")  # noqa: B009
    with pytest.raises(ModuleNotFoundError):
        __import__("hmz.sdk.fakes")
    with pytest.raises(ModuleNotFoundError):
        __import__("hmz.sdk.faking")


def test_the_sdk_has_no_daemon_or_runtime_references() -> None:
    from pathlib import Path

    root = Path(hmz.sdk.__file__).parent
    for path in sorted(root.rglob("*.py")):
        source = path.read_text("utf-8")
        assert "hmz.daemon" not in source, f"{path} references hmz.daemon"
        # Docstrings in flows.py/daemons.py may mention runtime concepts; ensure no imports or
        # string handoffs to hmz.runtime exist in executable code.
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                assert "hmz.runtime" not in stripped, f"{path}: {stripped}"
                assert "hmz.daemon" not in stripped, f"{path}: {stripped}"
            assert '"hmz.runtime' not in stripped, f"{path}: {stripped}"
            assert "'hmz.runtime" not in stripped, f"{path}: {stripped}"
            assert '"hmz.daemon' not in stripped, f"{path}: {stripped}"
            assert "'hmz.daemon" not in stripped, f"{path}: {stripped}"


def test_the_sdk_offers_no_host() -> None:
    assert not hasattr(hmz.sdk.Hmz, "host")
    with pytest.raises(AttributeError):
        getattr(hmz.sdk, "Host")  # noqa: B009


def test_everything_in_all_is_there() -> None:
    assert sorted(hmz.sdk.__all__) == hmz.sdk.__all__
    for name in hmz.sdk.__all__:
        assert getattr(hmz.sdk, name) is not None


def test_from_import_takes_every_name() -> None:
    namespace: dict[str, object] = {}
    exec("from hmz.sdk import *", namespace)  # noqa: S102
    assert set(hmz.sdk.__all__) <= set(namespace)


@pytest.mark.parametrize(
    "name",
    [
        "Nothing",
        "_WRITTEN_NOT",
        "daemons_",
        "Host",
        "Client",
        "Daemons",
        "Daemon",
        "Link",
    ],
)
def test_a_name_nobody_has_is_an_attribute_error(name: str) -> None:
    with pytest.raises(AttributeError, match=f"no attribute {name!r}"):
        getattr(hmz.sdk, name)
