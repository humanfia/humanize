"""`hmz.settings`: the one settings file, read forgivingly and written whole."""

from __future__ import annotations

import datetime
import os
import shutil
import tomllib
from pathlib import Path
from typing import Any

import pytest

from hmz.sdk._internal import settings
from hmz.sdk._internal.model.machines import SPELLING


@pytest.fixture(autouse=True)
def _no_file() -> None:
    """No config directory, rather than the settings file every test's home starts with."""
    shutil.rmtree(settings.where().parent, ignore_errors=True)


def _marked(held: dict[str, Any]) -> dict[str, Any]:
    """What a write writes: `held`, and how the file spells an `-e`."""
    return {**held, settings.SPELLED: SPELLING}


def test_where_is_settings_toml_in_the_home() -> None:
    assert (
        settings.where()
        == Path(os.environ["XDG_CONFIG_HOME"]) / "hmz" / "settings.toml"
    )


def test_a_missing_file_holds_nothing() -> None:
    assert not settings.where().exists()
    assert settings.reading() == {}
    assert settings.read() == {}


@pytest.mark.parametrize(
    ("written", "reading"),
    [
        ("", {}),
        ("# only a comment\n", {}),
        ('a = 1\nb = ["x", "y"]\n', {"a": 1, "b": ["x", "y"]}),
        ("a = [unclosed\n", None),
        ("just a string\n", None),
        ("a = 1\na = 2\n", None),
    ],
)
def test_reading_tells_unreadable_from_empty(
    written: str, reading: dict[str, Any] | None
) -> None:
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text(written, encoding="utf-8")
    assert settings.reading() == reading
    assert settings.read() == (reading or {})


def test_a_file_that_cannot_be_opened_reads_as_unreadable() -> None:
    settings.where().mkdir(parents=True)  # a directory where the file should be
    assert settings.reading() is None
    assert settings.read() == {}


def test_changes_writes_a_new_file_private() -> None:
    held = settings.changes(lambda held: held.update(a=1))
    assert held == _marked({"a": 1})
    at = settings.where()
    assert tomllib.loads(at.read_text(encoding="utf-8")) == _marked({"a": 1})
    assert at.stat().st_mode & 0o777 == 0o600


def test_changes_keeps_every_other_part_and_the_files_mode() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text('keep = "me"\nchange = 1\n', encoding="utf-8")
    at.chmod(0o640)

    def change(held: dict[str, Any]) -> None:
        held["change"] = 2
        held["new"] = "ü"

    assert settings.changes(change) == _marked({"keep": "me", "change": 2, "new": "ü"})
    assert settings.read() == _marked({"keep": "me", "change": 2, "new": "ü"})
    assert at.stat().st_mode & 0o777 == 0o640
    assert "ü" in at.read_text(encoding="utf-8")  # unicode written as itself


def test_changes_keeps_the_comments_beside_what_it_leaves() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text(
        '# mine\nkeep = "me" # and this\n\n[table]\n# inside\nx = 1\n', encoding="utf-8"
    )
    settings.changes(lambda held: held["table"].update(y=2))
    said = at.read_text(encoding="utf-8")
    assert "# mine" in said
    assert "# and this" in said
    assert "# inside" in said
    assert settings.read() == _marked({"keep": "me", "table": {"x": 1, "y": 2}})


def test_a_part_set_to_none_is_taken_out() -> None:
    settings.changes(lambda held: held.update(a=1, b={"c": 2, "d": 3}))
    held = settings.changes(lambda held: held.update(a=None, b={"c": None, "d": 3}))
    assert held == _marked({"b": {"d": 3}})
    assert settings.read() == _marked({"b": {"d": 3}})


def test_every_kind_of_value_comes_back_as_it_went() -> None:
    when = datetime.datetime(2024, 1, 2, 3, 4, 5, tzinfo=datetime.UTC)
    given = {
        "text": "a",
        "number": 7,
        "fraction": 0.5,
        "flag": False,
        "when": when,
        "list": ["a", 1],
        "rows": [{"name": "x", "under": {"deep": [1, 2]}}, {"name": "y"}],
        "nested": {"one": {"two": {"three": "four"}}},
        "empty": {},
        "none": [],
    }
    settings.changes(lambda held: held.update(given))
    held = settings.read()
    assert held == _marked(given)
    assert type(held["nested"]) is dict
    rows: list[object] = held["rows"]
    assert type(rows) is list
    assert type(rows[0]) is dict


def test_changes_reads_the_file_again_rather_than_an_earlier_reading() -> None:
    settings.changes(lambda held: held.update(first=1))
    settings.where().write_text("first = 1\nbetween = 2\n", encoding="utf-8")
    settings.changes(lambda held: held.update(last=3))
    assert settings.read() == _marked({"first": 1, "between": 2, "last": 3})


def test_changes_never_writes_over_a_file_it_cannot_read() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text("half = [edited\n", encoding="utf-8")
    with pytest.raises(OSError, match=r"settings\.toml cannot be read"):
        settings.changes(lambda held: held.update(a=1))
    assert at.read_text(encoding="utf-8") == "half = [edited\n"


def test_a_change_that_raises_leaves_the_file_as_it_was() -> None:
    settings.changes(lambda held: held.update(a=1))

    def change(held: dict[str, Any]) -> None:
        held["a"] = 2
        raise RuntimeError("halfway")

    with pytest.raises(RuntimeError, match="halfway"):
        settings.changes(change)
    assert settings.read() == _marked({"a": 1})


def test_a_change_toml_cannot_hold_is_refused() -> None:
    with pytest.raises(ValueError, match="Unable to convert"):
        settings.changes(lambda held: held.update(a=object()))
    assert settings.read() == {}


def _former(said: str) -> Path:
    at = settings.where().with_name("settings.yaml")
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(said, encoding="utf-8")
    return at


def test_a_yaml_file_from_before_is_left_in_place_by_reads_and_writes() -> None:
    former = _former("a: 1\n")
    assert settings.read() == {}
    assert not settings.where().exists()
    assert settings.changes(lambda held: held.update(b=2)) == _marked({"b": 2})
    assert former.read_text() == "a: 1\n"


def test_a_toml_file_wins_over_a_yaml_one_beside_it() -> None:
    former = _former("a: 1\n")
    settings.where().write_text("b = 2\n", encoding="utf-8")
    assert settings.read() == {"b": 2}
    assert former.exists()
    assert not former.with_name("settings.yaml.migrated").exists()


def test_a_change_of_type_alone_is_written() -> None:
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text("details = 1\nflags = [1, 0]\ncost = 20\n", encoding="utf-8")
    settings.changes(
        lambda held: held.update(details=True, flags=[True, False], cost=20.0)
    )
    held = settings.read()
    assert held == _marked({"details": True, "flags": [True, False], "cost": 20.0})
    assert type(held["details"]) is bool
    assert type(held["cost"]) is float


#: A file as an earlier release, or somebody, wrote it: an added CLI with a key one typo away
#: and a host written alone, and environments spelled before an `@` was a provider's alone,
#: beside the machines saved then.
_EARLIER = """
[clis.mine]
command = ["mine", "--acp"]
host = "api.mine"

[workspaces."/work".flows.ralph.envs]
box = "ssh@gpu/x"
saved = "ssh@lab/x"
here = "local@/x"

[machines.ssh.lab]
host = "lab.example.test"
"""

#: What it is read as, and written as: fixed, against the machines it holds.
_FIXED = {
    "clis": {"mine": {"command": ["mine", "--acp"], "hosts": ["api.mine"]}},
    "workspaces": {
        "/work": {
            "flows": {
                "ralph": {
                    "envs": {
                        "box": "ssh@[gpu]/x",
                        "saved": "ssh@lab/x",
                        "here": "local/x",
                    }
                }
            }
        }
    },
    "machines": {"ssh": {"lab": {"host": "lab.example.test"}}},
}


@pytest.mark.parametrize("marked", ["", "spelling = 1\n", 'spelling = "2"\n'])
def test_a_file_is_read_fixed_and_left_as_it_is_until_a_write_writes_it_fixed(
    marked: str, caplog: pytest.LogCaptureFixture
) -> None:
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text(marked + _EARLIER, encoding="utf-8")

    read = settings.read()
    read.pop(settings.SPELLED, None)
    assert read == _FIXED
    assert at.read_text(encoding="utf-8") == marked + _EARLIER

    with caplog.at_level("INFO", logger="hmz.sdk._internal.settings"):
        settings.changes(lambda held: held.update(details=True))
    assert tomllib.loads(at.read_text(encoding="utf-8")) == _marked(
        {**_FIXED, "details": True}
    )
    assert "clis.mine: 'host' renamed to 'hosts'" in caplog.text


def test_an_environment_is_respelled_against_the_machines_before_a_write_changes_them() -> (
    None
):
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text(_EARLIER, encoding="utf-8")

    # Kept before a machine `gpu` was saved: the host `gpu`, whatever is saved now.
    settings.changes(
        lambda held: held["machines"]["ssh"].update(gpu={"host": "gpu.example.test"})
    )

    envs = settings.read()["workspaces"]["/work"]["flows"]["ralph"]["envs"]
    assert envs["box"] == "ssh@[gpu]/x"


def test_the_table_of_earlier_releases_names_no_machine_and_is_kept() -> None:
    """settings.schema.json: a key it does not name is kept, and `runtimes` is one."""
    earlier = '[runtimes.ssh.gpu]  # there\nhost   = "gpu.example.test"\n\n'
    at = settings.where()
    at.parent.mkdir(parents=True)
    at.write_text(earlier + _EARLIER, encoding="utf-8")

    lab = {"host": "lab.example.test", "auto": False}
    assert settings.machines_in() == {"ssh": {"lab": lab}}

    settings.changes(lambda held: held.update(details=True))

    assert earlier in at.read_text(encoding="utf-8")
    envs = settings.read()["workspaces"]["/work"]["flows"]["ralph"]["envs"]
    assert (envs["box"], envs["saved"]) == ("ssh@[gpu]/x", "ssh@lab/x")


def test_a_yaml_file_is_converted_fixed_as_toml_holds_its_keys() -> None:
    # `on` and `123` are keys YAML reads as a boolean and a number, which TOML names a
    # runtime by as text: an `-e` naming either is the runtime saved under it.
    said = settings.from_yaml(
        "runtimes:\n  ssh:\n    on:\n      host: one.example.test\n"
        "    123:\n      host: two.example.test\n"
        "workspaces:\n  /x:\n    flows:\n      build:\n        envs:\n"
        "          one: ssh@on/x\n          two: ssh@123/x\n          host: ssh@gpu/x\n"
    )

    held = tomllib.loads(said)
    assert held["workspaces"]["/x"]["flows"]["build"]["envs"] == {
        "one": "ssh@on/x",
        "two": "ssh@123/x",
        "host": "ssh@[gpu]/x",
    }
    assert held[settings.SPELLED] == SPELLING


def test_a_yaml_file_has_its_machines_where_they_are_read_once_converted() -> None:
    said = settings.from_yaml(
        "machines: {ssh: {box: {host: now}}}\n"
        "runtimes: {ssh: {box: {host: was}, gpu: {host: g}}, slurm: {hpc: {host: h}}}\n"
    )

    held = tomllib.loads(said)
    assert "runtimes" not in held
    assert held["machines"] == {
        "ssh": {"box": {"host": "now"}, "gpu": {"host": "g"}},
        "slurm": {"hpc": {"host": "h"}},
    }
    assert settings.from_yaml("runtimes: 1\n") == "runtimes = 1\nspelling = 2\n"
