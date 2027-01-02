"""`hmz machine`: machines listed, shown, written a field at a time, checked and imported."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from hmz.cli import main, tree
from hmz.cli._internal.words import t
from hmz.sdk import Refused
from hmz.sdk.families.machines import (
    Checked,
    Discovered,
    Driver,
    Listed,
    MachineRecord,
)

if TYPE_CHECKING:
    from collections.abc import Callable

#: The schema of each driver's `Config`, as `machines.drivers` answers it.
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


def _listed(*machines: MachineRecord) -> Listed:
    return Listed({"host": "here", "cpus": 8}, machines)


BOX = MachineRecord(
    "ssh",
    "box",
    {"host": "h", "port": 22, "options": {"A": "b"}, "made": "typed"},
    "/srv",
    ("docker:lab",),
)


def _one(machine: MachineRecord) -> dict[str, Any]:
    return {
        "driver": machine.driver,
        "name": machine.name,
        "config": machine.config,
        "workdir": machine.workdir,
        "fallback": list(machine.fallback),
        "auto": bool(getattr(machine, "auto", False)),
    }


@pytest.fixture
def machines(monkeypatch: pytest.MonkeyPatch) -> mock.Mock:
    """The machines family of the client the command reaches."""
    client = mock.Mock()
    monkeypatch.setattr(tree, "reach", mock.Mock(return_value=client))
    client.machines.list.return_value = _listed(BOX)
    client.machines.set.return_value = _listed(BOX)
    client.machines.drivers.return_value = (_driver("ssh"), _driver("docker"))
    return client.machines


def test_the_machines_are_listed_under_this_machine(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["machine", "list"]) == 0
    assert capsys.readouterr().out == "local  here\nssh    box   typed\n"

    assert main(["machine", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "local": {"host": "here", "cpus": 8},
        "machines": [_one(BOX)],
    }
    del machines


def test_the_drivers_are_listed_as_the_daemon_finds_them(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["machine", "drivers"]) == 0
    assert capsys.readouterr().out == (
        f"ssh     builtin  A ssh machine.     {t('discovers')}\n"
        "docker  builtin  A docker machine.\n"
    )

    assert main(["machine", "drivers", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "env_drivers": [_driver("ssh").said, _driver("docker").said]
    }
    del machines


def test_a_machine_is_shown_as_the_lines_add_takes(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["machine", "show", "ssh", "box"]) == 0
    assert capsys.readouterr().out == (
        'host=h\nport=22\noptions={"A": "b"}\nalias=\nmade=typed\n'
        'workdir=/srv\nfallback=["docker:lab"]\nauto=false\n'
    )

    assert main(["machine", "show", "docker", "--json"]) == 0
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
    del machines


def test_showing_what_is_not_there_is_refused(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["machine", "show", "ssh", "far"]) == 1
    assert "There is no ssh machine called far." in capsys.readouterr().err

    assert main(["machine", "show", "vm", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {
            "code": 400,
            "message": "vm is not a runtime driver; the drivers are ssh, docker.",
        }
    }
    del machines


def test_a_field_is_read_as_its_schema_types_it(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    line = ["machine", "add", "ssh", "new"]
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
    machines.set.assert_called_once_with(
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


def test_many_values_are_given_as_json_or_cleared(machines: mock.Mock) -> None:
    line = ["machine", "add", "docker", "lab", 'gpus=["0", "1"]', "cpus=1.5"]
    line += ["endpoint=", "tty=true", "--json"]

    assert main(line) == 0

    machines.set.assert_called_once_with(
        "docker",
        "lab",
        {"gpus": ["0", "1"], "cpus": 1.5, "endpoint": "", "tty": True},
        workdir="",
        fallback=[],
        replace=False,
        workspace=mock.ANY,
    )

    machines.set.reset_mock()
    assert main(["machine", "add", "ssh", "x", "port=many"]) == 0
    machines.set.assert_called_once_with(
        "ssh",
        "x",
        {"port": "many"},
        workdir="",
        fallback=[],
        replace=False,
        workspace=mock.ANY,
    )


def test_a_machine_of_a_driver_there_is_none_of_is_refused(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["machine", "add", "vm", "x", "a=b"]) == 1
    assert "vm is not a runtime driver" in capsys.readouterr().err
    machines.set.assert_not_called()


def test_what_the_config_refuses_is_said_in_its_words(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.set.side_effect = Refused("x: invalid port 99999", code=400)

    assert main(["machine", "add", "ssh", "x", "port=99999"]) == 1
    assert "invalid port 99999" in capsys.readouterr().err


def test_replacing_keeps_what_the_line_does_not_set(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    line = ["machine", "add", "ssh", "box", "--replace", "port=23", "options="]
    line += ["--json"]

    assert main(line) == 0

    machines.set.assert_called_once_with(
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


def test_a_machine_is_written_to_every_daemon_named(
    machines: mock.Mock,
    capsys: pytest.CaptureFixture[str],
    conforms: Callable[[Any, str], None],
) -> None:
    line = ["machine", "add", "ssh", "box", "--replace", "port=23"]
    line += ["-t", "lab", "-t", "gpu"]

    assert main(line) == 0

    assert capsys.readouterr().out == "lab: Saved\ngpu: Saved\n"
    assert machines.set.call_count == 2
    assert main([*line, "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    conforms(said, "targets")
    assert [(one["target"], one["ok"]) for one in said["targets"]] == [
        ("lab", True),
        ("gpu", True),
    ]
    assert said["targets"][0]["machines"][0]["name"] == "box"


def test_a_field_that_names_no_value_is_a_line_that_cannot_be_read(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        main(["machine", "add", "ssh", "box", "host"])

    assert raised.value.code == tree.UNREAD
    assert "host is not FIELD=VALUE." in capsys.readouterr().err
    machines.set.assert_not_called()


def test_a_machine_is_removed(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.remove.return_value = _listed()

    assert main(["machine", "rm", "ssh", "box"]) == 0
    assert capsys.readouterr().out == "Removed\n"
    machines.remove.assert_called_once_with("ssh", "box")

    assert main(["machine", "rm", "ssh", "box", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"machines": []}


def test_a_check_prints_what_was_answered_and_ends_1_where_nothing_was(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    said: dict[str, Any] = {"reached": True, "said": "", "cpus": 8.0, "gpus": ["0"]}
    machines.check.return_value = Checked(True, "", 8.0, 0, ("0",), (), said)

    assert main(["machine", "check", "ssh", "box"]) == 0
    assert capsys.readouterr().out == (
        'reached  true\nsaid\ncpus     8.0\ngpus     ["0"]\n'
    )
    machines.check.assert_called_once_with("ssh", "box", workspace=mock.ANY)

    said = {"reached": False, "said": "no route"}
    machines.check.return_value = Checked(False, "no route", 0.0, 0, (), (), said)

    assert main(["machine", "check", "ssh", "box", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == said


FOUND = (
    Discovered("box", {"alias": "box", "port": 0, "made": "imported"}, True),
    Discovered("b-x", {"alias": "b.x", "made": "imported"}, False),
)


def test_what_a_driver_finds_is_listed(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.discover.return_value = FOUND

    assert main(["machine", "discover", "ssh"]) == 0
    assert capsys.readouterr().out == (
        f"box  alias=box  {t('Saved')}\nb-x  alias=b.x\n"
    )
    machines.discover.assert_called_once_with("ssh", None, mock.ANY)

    assert main(["machine", "discover", "ssh", "--source", "/etc/cfg", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "found": [
            {"name": one.name, "config": one.config, "saved": one.saved}
            for one in FOUND
        ]
    }
    machines.discover.assert_called_with("ssh", "/etc/cfg", mock.ANY)


def test_importing_saves_what_was_found_and_not_yet_saved(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.discover.return_value = FOUND
    machines.list.return_value = _listed(
        MachineRecord("ssh", "box", {"made": "imported"}, "/w", ("docker:x",))
    )

    assert main(["machine", "import", "ssh"]) == 0

    assert capsys.readouterr().out == "Imported\n"
    machines.set.assert_called_once_with(
        "ssh",
        "b-x",
        FOUND[1].config,
        workdir="",
        fallback=(),
        replace=False,
        workspace=mock.ANY,
    )

    # Asked to update, one imported before is written again, keeping what is its own.
    machines.set.reset_mock()
    assert main(["machine", "import", "ssh", "box", "--update"]) == 0
    machines.set.assert_called_once_with(
        "ssh",
        "box",
        FOUND[0].config,
        workdir="/w",
        fallback=("docker:x",),
        replace=True,
        workspace=mock.ANY,
    )


def test_a_host_is_imported_by_its_alias_too(machines: mock.Mock) -> None:
    machines.discover.return_value = FOUND
    machines.list.return_value = _listed()

    assert main(["machine", "import", "ssh", "b.x"]) == 0

    machines.set.assert_called_once_with(
        "ssh",
        "b-x",
        FOUND[1].config,
        workdir="",
        fallback=(),
        replace=False,
        workspace=mock.ANY,
    )


@pytest.mark.parametrize("made", [{"made": "typed"}, {}])
def test_an_import_never_writes_over_a_machine_not_said_to_be_imported(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str], made: dict[str, str]
) -> None:
    machines.discover.return_value = FOUND
    typed = MachineRecord("ssh", "box", {"host": "h", **made})
    machines.list.return_value = _listed(typed)

    # `box` is typed in, as is one that does not say: named, refused; not named, passed over.
    assert main(["machine", "import", "ssh", "box", "--update"]) == 1
    assert "box was typed in" in capsys.readouterr().err
    machines.set.assert_not_called()

    assert main(["machine", "import", "ssh", "--update"]) == 0
    assert "box was typed in" in capsys.readouterr().err
    machines.set.assert_called_once_with(
        "ssh",
        "b-x",
        FOUND[1].config,
        workdir="",
        fallback=(),
        replace=False,
        workspace=mock.ANY,
    )


#: Two hosts of one name, as importing them makes it, and one that no name can be made of.
ALIKE = (
    Discovered("a-b", {"alias": "a.b", "made": "imported"}, False),
    Discovered("a-b", {"alias": "a-b", "made": "imported"}, False),
    Discovered("", {"alias": "...", "made": "imported"}, False),
    Discovered("box", {"alias": "box", "made": "imported"}, True),
)


def test_what_an_import_does_not_take_is_said_with_why(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.discover.return_value = ALIKE
    machines.list.return_value = _listed(
        MachineRecord("ssh", "box", {"alias": "box", "made": "imported"})
    )

    assert main(["machine", "import", "ssh"]) == 0

    said = capsys.readouterr()
    assert said.out == "Imported\n"
    assert said.err.splitlines() == [
        f"hmz machine import: {why}"
        for why in (
            "a-b was not imported: a.b is found under the same name, a-b.",
            "... was not imported: no name can be made of it.",
            "box was not imported: it is saved already, and --update refreshes it.",
        )
    ]
    (one,) = machines.set.call_args_list
    assert one.args == ("ssh", "a-b", ALIKE[0].config)

    for quiet in ("--json", "--quiet"):
        assert main(["machine", "import", "ssh", quiet]) == 0
        assert capsys.readouterr().err == ""


@pytest.mark.parametrize("named", [["box", "..."], ["box", "a.b", "a-b"]])
def test_an_import_of_what_cannot_be_taken_saves_nothing(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str], named: list[str]
) -> None:
    machines.discover.return_value = ALIKE
    machines.list.return_value = _listed()

    assert main(["machine", "import", "ssh", *named]) == 1

    assert "was not imported" in capsys.readouterr().err
    machines.set.assert_not_called()


def test_a_host_is_imported_by_its_own_alias_before_anothers_name(
    machines: mock.Mock,
) -> None:
    machines.discover.return_value = ALIKE
    machines.list.return_value = _listed()

    assert main(["machine", "import", "ssh", "a-b"]) == 0

    (one,) = machines.set.call_args_list
    assert one.args == ("ssh", "a-b", ALIKE[1].config)


def test_an_import_does_not_advise_an_update_that_would_take_another_host(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.discover.return_value = ALIKE
    machines.list.return_value = _listed(MachineRecord("ssh", "a-b", ALIKE[1].config))

    assert main(["machine", "import", "ssh", "a.b"]) == 0

    assert capsys.readouterr().err == (
        "hmz machine import: a.b was not imported: a-b is saved already, from a-b.\n"
    )
    machines.set.assert_not_called()


def test_a_machine_is_refreshed_from_the_host_it_was_imported_from(
    machines: mock.Mock,
) -> None:
    """And not from another that is found under its name before it."""
    machines.discover.return_value = ALIKE
    machines.list.return_value = _listed(MachineRecord("ssh", "a-b", ALIKE[1].config))

    assert main(["machine", "import", "ssh", "--update"]) == 0

    written = [one.args for one in machines.set.call_args_list]
    assert written == [
        ("ssh", "a-b", ALIKE[1].config),
        ("ssh", "box", ALIKE[3].config),
    ]


def test_importing_what_was_not_found_is_refused(
    machines: mock.Mock, capsys: pytest.CaptureFixture[str]
) -> None:
    machines.discover.return_value = FOUND

    assert main(["machine", "import", "ssh", "far", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "error": {"code": 400, "message": "The ssh driver found no far."}
    }
    machines.set.assert_not_called()


def test_no_text_of_its_help_is_longer_than_thirty_words() -> None:
    """A declared command's help is short enough to read."""
    for text in tree.commands()["machine"].texts():
        assert len(t(text).split()) <= 30, text
