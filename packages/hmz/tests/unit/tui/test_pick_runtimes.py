"""A saved machine on the runtimes page: what nobody touched is written back as it was."""

from __future__ import annotations

from typing import Any

import pytest

from hmz.tui.pick import runtimes
from hmz.tui.pick.calls import LOCAL_DAEMON
from hmz.tui.pick.runtimes import (
    Runtiming,
    _runtime_of,
    _sets_runtime,
)


def _schema(**properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties}


def _box(config: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
    """A machine, as `machines.list` answers it."""
    return {
        "driver": "toy",
        "name": "box",
        "config": config or {},
        "workdir": "/srv",
        "fallback": ["ssh:spare"],
        "auto": True,
        **fields,
    }


def _form(said: dict[str, Any], schema: dict[str, Any] | None = None) -> Runtiming:
    one = _runtime_of(said)
    assert one is not None
    return Runtiming({"id": "toy", "schema": schema}, one, daemon=LOCAL_DAEMON)


def _saved(form: Runtiming, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What saving a form sends of the machine, as `machines.list` would answer it."""
    sent: dict[str, Any] = {}

    def rpc(_daemon: str, method: str, params: dict[str, Any], **_kept: Any) -> None:
        assert method == "machines.set"
        sent.update(params)

    monkeypatch.setattr(runtimes, "_rpc", rpc)
    made = form._made()  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    _sets_runtime(LOCAL_DAEMON, made, replace=True)
    assert sent.pop("replace") is True
    sent.pop("workspace")
    return {"auto": False, **sent}


def _types(form: Runtiming, row: str, said: str) -> None:
    form._typed_in[row] = said  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize("auto", [True, False])
def test_a_machine_edited_stays_open_to_automatic_selection_or_not(
    auto: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema = _schema(image={"type": "string", "default": ""})
    form = _form(_box({"image": "a"}, auto=auto), schema)
    _types(form, "image", "b")
    assert _saved(form, monkeypatch) == _box({"image": "b"}, auto=auto)
