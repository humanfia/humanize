"""Harness drivers as packages: their `hmz.toml`, where they are found, loading, installing one.

Nothing here starts a process: a driver depending on nothing installs nothing.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

import pytest

from hmz import data
from hmz.coganchor import harnessed
from hmz.runtime import harnessdriving
from hmz.runtime.backending import site
from hmz.runtime.flowing.manifest import (
    HarnessDriverManifest,
    ManifestError,
    Ref,
    loads,
)
from hmz.runtime.harnessdriving import (
    RECORD,
    described,
    driven,
    finding,
    forget,
    found,
    install,
    named,
    remove,
)
from tests.unit.runtime.flowing.doubles_u10 import settle

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: A driver module: what `object` names, made with no arguments.
_MODULE = """
from types import SimpleNamespace


class {cls}:
    profile = SimpleNamespace(name="{id_}", aliases={aliases!r})
    agent = object
    config = object
"""


def _toml(
    id_: str = "toy",
    *,
    aliases: tuple[str, ...] = (),
    module: str = "",
    mixins: tuple[str, ...] = ("fork",),
    extra: str = "",
) -> str:
    names = ", ".join(f'"{one}"' for one in aliases)
    held = ", ".join(f'"{one}"' for one in mixins)
    module = module or f"{id_.replace('-', '_')}_driver"
    return (
        f'format = "0"\ntype = "harness-driver"\nid = "{id_}"\nname = "Toy {id_}"\n'
        f'{extra}\n[driver]\nobject = "{module}:Toy"\naliases = [{names}]\n'
        f'agent-mixins = [{held}]\nreflective = ["mcp"]\nenvironment = false\n'
    )


def _package(
    at: Path,
    id_: str = "toy",
    *,
    aliases: tuple[str, ...] = (),
    profile: tuple[str, tuple[str, ...]] | None = None,
    extra: str = "",
) -> Path:
    """Writes a driver into `at`: its `hmz.toml`, and a module whose `Toy` is the driver."""
    at.mkdir(parents=True, exist_ok=True)
    module = f"{id_.replace('-', '_')}_driver"
    (at / "hmz.toml").write_text(_toml(id_, aliases=aliases, extra=extra))
    name, names = profile or (id_, (id_, *aliases))
    (at / f"{module}.py").write_text(_MODULE.format(cls="Toy", id_=name, aliases=names))
    return at


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """A project and a home of the test's own, Humanize's own drivers in `builtin/`."""
    project = settle(monkeypatch, tmp_path)
    builtin = tmp_path / "builtin"
    builtin.mkdir()
    monkeypatch.setattr(finding, "builtin", lambda: builtin)
    forget()
    before = set(sys.modules)
    yield project
    forget()
    for one in set(sys.modules) - before:
        if one.endswith("_driver"):
            del sys.modules[one]


def test_a_manifest_reads_its_driver_table() -> None:
    said = loads(_toml("toy", aliases=("t",)))
    assert isinstance(said, HarnessDriverManifest)
    assert said.names == ("toy", "t")
    assert said.driver.agent_mixins == ("fork",)
    assert said.driver.reflective == ("mcp",)
    assert said.driver.environment is False
    assert said.driver.module == "toy_driver"


@pytest.mark.parametrize(
    ("toml", "says"),
    [
        (_toml("Toy"), "not a harness id"),
        (_toml("toy", mixins=("flying",)), "not an agent mixin"),
        (_toml("toy", aliases=("toy",)), "its id already"),
        (_toml("toy", aliases=("a", "a")), "twice"),
    ],
)
def test_a_manifest_refuses_what_is_no_driver(toml: str, says: str) -> None:
    with pytest.raises(ManifestError, match=says):
        loads(toml)


def test_drivers_are_found_nearest_first(home: Path) -> None:
    _package(home / ".hmz" / "harness-drivers" / "toy", "toy")
    _package(data() / "harness-drivers" / "toy", "toy")
    _package(finding.builtin() / "other", "other", aliases=("o",))

    held = found()
    assert [(one.id, one.origin) for one in held.harnesses] == [
        ("other", "builtin"),
        ("toy", "local"),
    ]
    assert [(one.id, one.origin) for one in held.shadowed] == [("toy", "user")]
    assert held.find("o") is not None
    assert named("o") is not None
    assert set(described()) == {"other", "toy"}
    assert described()["other"].aliases == ("o",)
    assert described()["toy"].environment is False
    assert described()["toy"].reflective == frozenset({"mcp"})


def test_a_name_taken_by_a_nearer_driver_is_skipped(home: Path) -> None:
    _package(home / ".hmz" / "harness-drivers" / "toy", "toy", aliases=("same",))
    _package(data() / "harness-drivers" / "else", "else", aliases=("same",))
    _package(home / ".hmz" / "harness-drivers" / "worse", "worse", aliases=("toy",))

    held = found()
    assert [one.id for one in held.harnesses] == ["toy"]
    assert len(held.skipped) == 2


def test_an_entry_that_cannot_be_read_is_skipped_with_why(home: Path) -> None:
    broken = home / ".hmz" / "harness-drivers" / "broken"
    broken.mkdir(parents=True)
    (broken / "hmz.toml").write_text('format = "0"\ntype = "harness-driver"\n')
    _package(
        home / ".hmz" / "harness-drivers" / "old", "old", extra='requires-python = "<3"'
    )

    held = found()
    assert held.harnesses == ()
    assert len(held.skipped) == 2


def test_a_driver_is_loaded_made_and_kept(home: Path) -> None:
    _package(home / ".hmz" / "harness-drivers" / "toy", "toy", aliases=("t",))

    one = driven("toy")
    assert isinstance(one, harnessed.HarnessDriver)
    assert driven("toy") is one
    assert harnessed.driven("t") is one
    with pytest.raises(KeyError):
        driven("nobody")


def test_a_driver_saying_another_id_is_refused(home: Path) -> None:
    _package(
        home / ".hmz" / "harness-drivers" / "toy", "toy", profile=("other", ("other",))
    )
    with pytest.raises(ValueError, match="profile is called other"):
        driven("toy")
    assert harnessed.capable("toy", harnessed.HarnessDriver) is None


def test_a_driver_leaving_out_a_name_is_refused(home: Path) -> None:
    _package(
        home / ".hmz" / "harness-drivers" / "toy",
        "toy",
        aliases=("t",),
        profile=("toy", ("toy",)),
    )
    with pytest.raises(ValueError, match="leave out t"):
        driven("toy")


def test_what_is_no_driver_is_refused(home: Path) -> None:
    at = home / ".hmz" / "harness-drivers" / "toy"
    _package(at, "toy")
    (at / "toy_driver.py").write_text("class Toy:\n    pass\n")
    with pytest.raises(ValueError, match="no harness driver"):
        driven("toy")


def test_this_registry_is_coganchors(home: Path) -> None:
    del home
    assert isinstance(harnessed.registry(), harnessdriving.Registry)


def test_a_driver_is_installed_from_a_path_and_removed(
    home: Path, tmp_path: Path
) -> None:
    del home
    source = _package(tmp_path / "elsewhere" / "toy", "toy")

    got = install(str(source))
    assert (got.id, got.origin) == ("toy", "user")
    assert (data() / "harness-drivers" / "toy" / RECORD).is_file()
    assert found().find("toy") is not None
    assert remove("toy") is True
    assert found().find("toy") is None
    assert remove("toy") is False


def _ref(at: Path, of: str, url: str) -> Path:
    at.mkdir(parents=True, exist_ok=True)
    (at / "hmz.toml").write_text(
        f'format = "0"\ntype = "ref"\n\n[ref]\nof = "{of}"\nurl = "{url}"\n'
    )
    return at


def test_a_ref_to_a_driver_is_read_by_what_it_stands_for() -> None:
    said = loads(
        'format = "0"\ntype = "ref"\n[ref]\nof = "harness-driver"\nurl = "../x"\n'
    )
    assert isinstance(said, Ref)
    assert said.of == "harness-driver"


def test_a_ref_to_a_driver_is_followed_once_when_installed(
    home: Path, tmp_path: Path
) -> None:
    del home
    _package(tmp_path / "elsewhere" / "toy", "toy")
    ref = _ref(tmp_path / "pointer", "harness-driver", "../elsewhere/toy")

    got = install(str(ref))
    assert got.id == "toy"
    assert found().find("toy") is not None


def test_a_ref_to_anything_else_is_no_driver(home: Path, tmp_path: Path) -> None:
    del home
    ref = _ref(tmp_path / "pointer", "flow", "../elsewhere/flow")
    with pytest.raises(ValueError, match="ref to a flow"):
        install(str(ref))


def test_a_ref_reaching_what_it_does_not_say_is_refused(
    home: Path, tmp_path: Path
) -> None:
    del home
    other = tmp_path / "elsewhere" / "flowish"
    other.mkdir(parents=True)
    (other / "hmz.toml").write_text(
        'format = "0"\ntype = "flowverse"\nname = "v"\nflows = "flows"\n'
    )
    ref = _ref(tmp_path / "pointer", "harness-driver", "../elsewhere/flowish")
    with pytest.raises(ValueError, match="not the harness-driver"):
        install(str(ref))


def test_a_flowverse_driver_is_not_installed(home: Path) -> None:
    del home
    with pytest.raises(ValueError, match="flowverses do not list"):
        install("@verse/toy")


def test_a_project_driver_is_not_removed(home: Path) -> None:
    _package(home / ".hmz" / "harness-drivers" / "toy", "toy")
    with pytest.raises(ValueError, match="this project's"):
        remove("toy")


def test_what_a_driver_depends_on_is_installed_only_when_it_is_to_drive(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package(
        home / ".hmz" / "harness-drivers" / "toy",
        "toy",
        extra='dependencies = ["toy-sdk>=1"]',
    )
    installed: list[str] = []

    def prepared(said: HarnessDriverManifest, under: str) -> Path:
        installed.append(f"{said.id} {under}")
        held = site(said, under)
        assert held is not None
        held.mkdir(parents=True)
        return held

    monkeypatch.setattr(
        sys.modules["hmz.runtime.harnessdriving.loaded"], "prepared", prepared
    )
    with pytest.raises(OSError, match="not installed"):
        driven("toy")
    assert harnessed.capable("toy", harnessed.HarnessDriver) is None
    assert installed == []

    assert isinstance(driven("toy", prepare=True), harnessed.HarnessDriver)
    assert installed == ["toy harness-drivers"]
    assert isinstance(driven("toy"), harnessed.HarnessDriver)


def test_a_driver_edited_is_loaded_afresh(home: Path) -> None:
    at = _package(home / ".hmz" / "harness-drivers" / "toy", "toy")
    first = driven("toy")
    (at / "toy_driver.py").write_text(
        _MODULE.format(cls="Toy", id_="toy", aliases=("toy",)) + "\nEDITED = True\n"
    )
    toml = at / "hmz.toml"
    toml.write_text(toml.read_text() + "\n")
    stamp = toml.stat()
    os.utime(toml, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000))

    again = driven("toy")
    assert again is not first
    assert getattr(sys.modules["toy_driver"], "EDITED", False)


def test_a_driver_that_will_not_load_is_not_tried_again_until_edited(
    home: Path,
) -> None:
    at = _package(home / ".hmz" / "harness-drivers" / "toy", "toy")
    (at / "toy_driver.py").write_text("raise RuntimeError('broken')\n")
    with pytest.raises(ValueError, match="RuntimeError: broken"):
        driven("toy")
    (at / "toy_driver.py").write_text(
        _MODULE.format(cls="Toy", id_="toy", aliases=("toy",))
    )
    with pytest.raises(ValueError, match="RuntimeError: broken"):
        driven("toy")
