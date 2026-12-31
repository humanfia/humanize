"""A saved machine on the runtimes page: what nobody touched is written back as it was."""

from __future__ import annotations

from typing import Any

import pytest

from hmz.sdk.frontend import MachineRecord
from hmz.tui.pick import machines, runtimes
from hmz.tui.pick.calls import LOCAL_DAEMON
from hmz.tui.pick.runtimes import (
    Found,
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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param({"type": "array", "items": {"type": "string"}}, value, id=name)
        for name, value in (("comma", ["a,b", "c"]), ("empty-word", ["", "a"]))
    ]
    + [
        pytest.param({"type": "number", "default": 0.0}, 1234567.25, id="precise"),
        pytest.param({"type": "string", "default": "ubuntu"}, "", id="emptied"),
        pytest.param({"type": "string", "default": ""}, " a ", id="spaces"),
        pytest.param({"type": ["boolean", "null"], "default": None}, None, id="unsaid"),
        pytest.param({"type": ["string", "null"], "default": None}, None, id="none"),
        *(
            pytest.param(
                {"type": "object", "additionalProperties": {"type": "string"}},
                value,
                id=name,
            )
            for name, value in (("valueless", {"A": ""}), ("pairs", {"A": "1, b=2"}))
        ),
    ],
)
def test_a_field_nobody_touched_is_written_back_as_it_was_saved(
    field: dict[str, Any], value: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """However its row draws it, which not every value can be read back from."""
    schema = _schema(held=field, image={"type": "string", "default": ""})
    form = _form(_box({"held": value, "image": "a"}), schema)
    _types(form, "image", "b")
    assert _saved(form, monkeypatch) == _box({"held": value, "image": "b"})


def test_a_switch_nobody_set_is_off_once_off_is_picked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Though its row says off either way."""
    schema = _schema(fast={"type": ["boolean", "null"], "default": None})
    form = _form(_box({"fast": None}), schema)
    monkeypatch.setattr(form, "_fill", lambda: None)
    form.dropped("fast", form.choices("fast")[1])
    assert _saved(form, monkeypatch) == _box({"fast": False})


def test_a_field_no_row_asks_is_written_back_as_it_was_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One the driver keeps to itself, and one its schema does not name."""
    schema = _schema(
        made={"type": "string", "readOnly": True}, image={"type": "string"}
    )
    form = _form(_box({"made": "imported", "odd": [1], "image": "a"}), schema)
    _types(form, "image", "b")
    kept = {"made": "imported", "odd": [1], "image": "b"}
    assert _saved(form, monkeypatch) == _box(kept)


def test_a_field_blanked_is_what_it_is_where_nothing_is_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    schema = _schema(
        image={"type": "string", "default": "ubuntu"}, host={"type": "string"}
    )
    form = _form(_box({"image": "a", "host": "b"}), schema)
    _types(form, "image", "")
    _types(form, "host", "")
    assert _saved(form, monkeypatch) == _box({"image": "ubuntu"})


async def test_an_import_over_a_machine_keeps_what_its_driver_does_not_find(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Where it works, what it falls back to and whether it may be picked are Humanize's own."""
    sent: list[dict[str, Any]] = []

    def rpc(_daemon: str, _method: str, params: dict[str, Any], **_kept: Any) -> None:
        sent.append(params)

    monkeypatch.setattr(runtimes, "_rpc", rpc)
    page = machines.Machines()
    page._target = LOCAL_DAEMON  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    there = _runtime_of(_box({"host": "old", "made": "imported"}))
    assert there is not None
    page._saved_machines = [there]  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    found = [
        ({"name": "box", "config": {"host": "new", "made": "imported"}}, True),
        ({"name": "other", "config": {"host": "o"}}, False),
    ]
    made = await page._imports(  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        Found("toy", "", tuple(found))
    )
    assert made == [
        MachineRecord(
            driver="toy",
            name="box",
            config={"host": "new", "made": "imported"},
            workdir="/srv",
            fallback=("ssh:spare",),
            auto=True,
        ),
        MachineRecord(driver="toy", name="other", config={"host": "o"}),
    ]
    assert [(one["name"], one["replace"], one.get("auto", False)) for one in sent] == [
        ("box", True, True),
        ("other", False, False),
    ]
