"""`hmz runtime`: runtimes listed, shown, written a field at a time, checked and imported."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.cli import main, tree
from hmz.cli._internal.words import t
from hmz.sdk import Refused
from hmz.sdk.families.runtimes import Checked, Discovered, Driver, Listed, Runtime

if TYPE_CHECKING:
    from collections.abc import Callable

#: The schema of each driver's `Config`, as `runtimes.drivers` answers it.
SCHEMAS: dict[str, dict[str, Any]] = {
    "ssh": {
        "properties": {
            "name": {"type": "string", "default": "", "readOnly": True},
            "host": {"type": "string", "default": ""},
            "port": {"type": "integer", "default": 0},
            "options": {"type": "object", "default": {}},
            "alias": {"type": "string", "default": ""},
            "made": {"type": "string", "default": "typed", "readOnly": True},
        }
    },
    "docker": {
        "properties": {
            "endpoint": {"type": "string", "default": "local"},
            "cpus": {"type": "number", "default": 0.0},
            "gpus": {"type": "array", "default": []},
            "tty": {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
        }
    },
}


def _driver(id_: str) -> Driver:
    said = {"id": id_, "name": id_.title(), "source": "builtin"}
    return Driver(
        id_,
        id_.title(),
        f"A {id_} machine.",
        "builtin",
        SCHEMAS[id_],
        id_ == "ssh",
        said,
    )


def _listed(*runtimes: Runtime) -> Listed:
    return Listed({"host": "here", "cpus": 8}, runtimes)


BOX = Runtime(
    "ssh",
    "box",
    {"host": "h", "port": 22, "options": {"A": "b"}, "made": "typed"},
    "/srv",
    ("docker:lab",),
)


def _one(runtime: Runtime) -> dict[str, Any]:
    return {
        "driver": runtime.driver,
        "name": runtime.name,
        "config": runtime.config,
        "workdir": runtime.workdir,
        "fallback": list(runtime.fallback),
        "auto": bool(getattr(runtime, "auto", False)),
    }


@pytest.fixture
def runtimes(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The machines family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    client.machines.list.return_value = _listed(BOX)
    client.machines.set.return_value = _listed(BOX)
    client.machines.drivers.return_value = (_driver("ssh"), _driver("docker"))
    client.runtimes = client.machines
    return client.machines


def test_the_runtimes_are_listed_under_this_machine(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["runtime", "list"]) == 0
    assert capsys.readouterr().out == "local  here\nssh    box   typed\n"

    assert main(["runtime", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "local": {"host": "here", "cpus": 8},
        "machines": [_one(BOX)],
    }
    del runtimes


def test_the_drivers_are_listed_as_the_daemon_finds_them(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["runtime", "drivers"]) == 0
    assert capsys.readouterr().out == (
        f"ssh     builtin  A ssh machine.     {t('discovers')}\n"
        "docker  builtin  A docker machine.\n"
    )

    assert main(["runtime", "drivers", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "env_drivers": [_driver("ssh").said, _driver("docker").said]
    }
    del runtimes


def test_a_runtime_is_shown_as_the_lines_add_takes(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["runtime", "show", "ssh", "box"]) == 0
    assert capsys.readouterr().out == (
        'host=h\nport=22\noptions={"A": "b"}\nalias=\nmade=typed\n'
        'workdir=/srv\nfallback=["docker:lab"]\nauto=false\n'
    )

    assert main(["runtime", "show", "docker", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "driver": "docker",
        "name": None,
        "fields": {
            "endpoint": "local",
            "cpus": 0.0,
            "gpus": [],
            "tty": None,
            "workdir": "",
            "fallback": [],
            "auto": False,
        },
    }
    del runtimes


def test_showing_what_is_not_there_is_refused(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["runtime", "show", "ssh", "far"]) == 1
    assert "There is no ssh machine called far." in capsys.readouterr().err

    assert main(["runtime", "show", "vm", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {
            "code": 400,
            "message": "vm is not a runtime driver; the drivers are ssh, docker.",
        }
    }
    del runtimes


def test_a_field_is_read_as_its_schema_types_it(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    line = ["runtime", "add", "ssh", "new"]
    line += [
        "host=10.0.0.7",
        "port=2222",
        "options=Compression=yes",
        "options=ProxyJump=a=b",
        "workdir=/srv/x",
        "fallback=docker:lab",
        "fallback=slurm:hpc",
        "unknown=7",
    ]

    assert main(line) == 0

    assert capsys.readouterr().out == "Saved\n"
    runtimes.set.assert_called_once_with(
        "ssh",
        "new",
        {
            "host": "10.0.0.7",
            "port": 2222,
            "options": {"Compression": "yes", "ProxyJump": "a=b"},
            "unknown": "7",
        },
        workdir="/srv/x",
        fallback=["docker:lab", "slurm:hpc"],
        replace=False,
        workspace=mock.ANY,
    )


def test_many_values_are_given_as_json_or_cleared(runtimes: mock.Mock) -> None:
    line = ["runtime", "add", "docker", "lab", 'gpus=["0", "1"]', "cpus=1.5"]
    line += ["endpoint=", "tty=true", "--json"]

    assert main(line) == 0

    runtimes.set.assert_called_once_with(
        "docker",
        "lab",
        {"gpus": ["0", "1"], "cpus": 1.5, "endpoint": "", "tty": True},
        workdir="",
        fallback=[],
        replace=False,
        workspace=mock.ANY,
    )

    runtimes.set.reset_mock()
    assert main(["runtime", "add", "ssh", "x", "port=many"]) == 0
    runtimes.set.assert_called_once_with(
        "ssh",
        "x",
        {"port": "many"},
        workdir="",
        fallback=[],
        replace=False,
        workspace=mock.ANY,
    )


def test_a_runtime_of_a_driver_there_is_none_of_is_refused(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["runtime", "add", "vm", "x", "a=b"]) == 1
    assert "vm is not a runtime driver" in capsys.readouterr().err
    runtimes.set.assert_not_called()


def test_what_the_config_refuses_is_said_in_its_words(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runtimes.set.side_effect = Refused("x: invalid port 99999", code=400)

    assert main(["runtime", "add", "ssh", "x", "port=99999"]) == 1
    assert "invalid port 99999" in capsys.readouterr().err


def test_replacing_keeps_what_the_line_does_not_set(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    line = ["runtime", "add", "ssh", "box", "--replace", "port=23", "options="]
    line += ["--json"]

    assert main(line) == 0

    runtimes.set.assert_called_once_with(
        "ssh",
        "box",
        {"host": "h", "port": 23, "options": {}, "made": "typed"},
        workdir="/srv",
        fallback=["docker:lab"],
        auto=False,
        replace=True,
        workspace=mock.ANY,
    )
    assert json.loads(capsys.readouterr().out) == {"machines": [_one(BOX)]}


def test_a_runtime_is_written_to_every_daemon_named(
    runtimes: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    conforms: Callable[[Any, str], None],
) -> None:
    """REQ-CLI-003."""
    line = ["runtime", "add", "ssh", "box", "--replace", "port=23"]
    line += ["-t", "lab", "-t", "gpu"]

    assert main(line) == 0

    assert capsys.readouterr().out == "lab: Saved\ngpu: Saved\n"
    assert runtimes.set.call_count == 2
    assert main([*line, "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    conforms(said, "targets")
    assert [(one["target"], one["ok"]) for one in said["targets"]] == [
        ("lab", True),
        ("gpu", True),
    ]
    assert said["targets"][0]["machines"][0]["name"] == "box"


def test_a_field_that_names_no_value_is_a_line_that_cannot_be_read(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["runtime", "add", "ssh", "box", "host"])

    assert raised.value.code == tree.UNREAD
    assert "host is not FIELD=VALUE." in capsys.readouterr().err
    runtimes.set.assert_not_called()


def test_a_runtime_is_removed(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runtimes.remove.return_value = _listed()

    assert main(["runtime", "rm", "ssh", "box"]) == 0
    assert capsys.readouterr().out == "Removed\n"
    runtimes.remove.assert_called_once_with("ssh", "box")

    assert main(["runtime", "rm", "ssh", "box", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"machines": []}


def test_a_check_prints_what_was_answered_and_ends_1_where_nothing_was(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    said: dict[str, Any] = {"reached": True, "said": "", "cpus": 8.0, "gpus": ["0"]}
    runtimes.check.return_value = Checked(True, "", 8.0, 0, ("0",), (), said)

    assert main(["runtime", "check", "ssh", "box"]) == 0
    assert capsys.readouterr().out == (
        'reached  true\nsaid\ncpus     8.0\ngpus     ["0"]\n'
    )
    runtimes.check.assert_called_once_with("ssh", "box", workspace=mock.ANY)

    said = {"reached": False, "said": "no route"}
    runtimes.check.return_value = Checked(False, "no route", 0.0, 0, (), (), said)

    assert main(["runtime", "check", "ssh", "box", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == said


FOUND = (
    Discovered("box", {"alias": "box", "port": 0, "made": "imported"}, True),
    Discovered("b-x", {"alias": "b.x", "made": "imported"}, False),
)


def test_what_a_driver_finds_is_listed(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runtimes.discover.return_value = FOUND

    assert main(["runtime", "discover", "ssh"]) == 0
    assert capsys.readouterr().out == (
        f"box  alias=box  {t('Saved')}\nb-x  alias=b.x\n"
    )
    runtimes.discover.assert_called_once_with("ssh", None, mock.ANY)

    assert main(["runtime", "discover", "ssh", "--source", "/etc/cfg", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "found": [
            {"name": one.name, "config": one.config, "saved": one.saved}
            for one in FOUND
        ]
    }
    runtimes.discover.assert_called_with("ssh", "/etc/cfg", mock.ANY)


def test_importing_saves_what_was_found_and_not_yet_saved(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runtimes.discover.return_value = FOUND
    runtimes.list.return_value = _listed(
        Runtime("ssh", "box", {"made": "imported"}, "/w", ("docker:x",))
    )

    assert main(["runtime", "import", "ssh"]) == 0

    assert capsys.readouterr().out == "Imported\n"
    runtimes.set.assert_called_once_with(
        "ssh",
        "b-x",
        FOUND[1].config,
        workdir="",
        fallback=(),
        replace=False,
        workspace=mock.ANY,
    )

    # Asked to update, one imported before is written again, keeping what is its own.
    runtimes.set.reset_mock()
    assert main(["runtime", "import", "ssh", "box", "--update"]) == 0
    runtimes.set.assert_called_once_with(
        "ssh",
        "box",
        FOUND[0].config,
        workdir="/w",
        fallback=("docker:x",),
        replace=True,
        workspace=mock.ANY,
    )


def test_a_host_is_imported_by_its_alias_too(runtimes: mock.Mock) -> None:
    runtimes.discover.return_value = FOUND
    runtimes.list.return_value = _listed()

    assert main(["runtime", "import", "ssh", "b.x"]) == 0

    runtimes.set.assert_called_once_with(
        "ssh",
        "b-x",
        FOUND[1].config,
        workdir="",
        fallback=(),
        replace=False,
        workspace=mock.ANY,
    )


def test_an_import_never_writes_over_a_runtime_typed_in(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runtimes.discover.return_value = FOUND

    # `box` is typed in: named, refused; not named, passed over.
    assert main(["runtime", "import", "ssh", "box", "--update"]) == 1
    assert "box was typed in" in capsys.readouterr().err
    runtimes.set.assert_not_called()

    assert main(["runtime", "import", "ssh", "--update"]) == 0
    runtimes.set.assert_called_once_with(
        "ssh",
        "b-x",
        FOUND[1].config,
        workdir="",
        fallback=(),
        replace=False,
        workspace=mock.ANY,
    )


def test_importing_what_was_not_found_is_refused(
    runtimes: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    runtimes.discover.return_value = FOUND

    assert main(["runtime", "import", "ssh", "far", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 400, "message": "The ssh driver found no far."}
    }
    runtimes.set.assert_not_called()


def test_no_text_of_its_help_is_longer_than_thirty_words() -> None:
    """A declared command's help is short enough to read."""
    for text in tree.commands()["runtime"].texts():
        assert len(t(text).split()) <= 30, text
