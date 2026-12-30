"""Harness drivers as packages: their `hmz.toml`, where they are found, loading, installing one.

Nothing here starts a process: a driver depending on nothing installs nothing.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

import pytest

from hmz.coganchor import harnessed
from hmz.places import cache, data
from hmz.runtime import harnessdriving
from hmz.runtime.envdriving import site
from hmz.runtime.flowing.manifest import (
    HarnessDriver,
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
from tests.support.daemon.doubles_u10 import settle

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
    assert isinstance(said, HarnessDriver)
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
    _package(finding.user() / "toy", "toy")
    _package(data() / "flowverses" / "team" / "harnessdrivers" / "toy", "toy")
    _package(finding.builtin() / "other", "other", aliases=("o",))

    held = found()
    assert [(one.id, one.origin) for one in held.harnesses] == [
        ("other", "builtin"),
        ("toy", "user"),
    ]
    assert [(one.id, one.origin) for one in held.shadowed] == [("toy", "flowverse")]
    assert held.find("o") is not None
    assert named("o") is not None
    assert set(described()) == {"other", "toy"}
    assert described()["other"].aliases == ("o",)
    assert described()["toy"].environment is False
    assert described()["toy"].reflective == frozenset({"mcp"})


def test_a_name_taken_by_a_nearer_driver_is_skipped(home: Path) -> None:
    _package(finding.user() / "toy", "toy", aliases=("same",))
    _package(
        data() / "flowverses" / "team" / "harnessdrivers" / "else",
        "else",
        aliases=("same",),
    )
    _package(finding.user() / "worse", "worse", aliases=("toy",))

    held = found()
    assert [one.id for one in held.harnesses] == ["toy"]
    assert len(held.skipped) == 2


def test_an_entry_that_cannot_be_read_is_skipped_with_why(home: Path) -> None:
    broken = finding.user() / "broken"
    broken.mkdir(parents=True)
    (broken / "hmz.toml").write_text('format = "0"\ntype = "harness-driver"\n')
    _package(finding.user() / "old", "old", extra='requires-python = "<3"')

    held = found()
    assert held.harnesses == ()
    assert len(held.skipped) == 2


def test_a_driver_is_loaded_made_and_kept(home: Path) -> None:
    _package(finding.user() / "toy", "toy", aliases=("t",))

    one = driven("toy")
    assert isinstance(one, harnessed.HarnessDriver)
    assert driven("toy") is one
    assert harnessed.driven("t") is one
    with pytest.raises(KeyError):
        driven("nobody")


def test_a_driver_saying_another_id_is_refused(home: Path) -> None:
    _package(finding.user() / "toy", "toy", profile=("other", ("other",)))
    with pytest.raises(ValueError, match="profile is called other"):
        driven("toy")
    assert harnessed.capable("toy", harnessed.HarnessDriver) is None


def test_a_driver_leaving_out_a_name_is_refused(home: Path) -> None:
    _package(
        finding.user() / "toy",
        "toy",
        aliases=("t",),
        profile=("toy", ("toy",)),
    )
    with pytest.raises(ValueError, match="leave out t"):
        driven("toy")


def test_what_is_no_driver_is_refused(home: Path) -> None:
    at = finding.user() / "toy"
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
    assert (data() / "harnessdrivers" / "toy" / RECORD).is_file()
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
    _package(home / ".hmz" / "harnessdrivers" / "toy", "toy")
    with pytest.raises(ValueError, match="no installed copy"):
        remove("toy")


def test_only_the_users_own_copy_is_removed(home: Path, tmp_path: Path) -> None:
    del home
    theirs = _package(data() / "flowverses" / "verse" / "harnessdrivers" / "toy", "toy")
    (theirs / RECORD).write_text('{"id": "toy", "verse": "verse"}')
    assert remove("toy") is False
    assert theirs.is_dir()

    install(str(_package(tmp_path / "elsewhere" / "toy", "toy")))
    assert remove("toy") is True
    assert remove("toy") is False
    assert theirs.is_dir()


def test_a_flowverses_copy_with_no_record_is_not_an_error_to_remove(home: Path) -> None:
    del home
    bare = _package(data() / "flowverses" / "verse" / "harnessdrivers" / "bare", "bare")
    assert remove("bare") is False
    assert bare.is_dir()


def test_what_a_driver_depends_on_is_installed_only_when_it_is_to_drive(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package(
        finding.user() / "toy",
        "toy",
        extra='dependencies = ["toy-sdk>=1"]',
    )
    installed: list[Path] = []

    def prepared(said: HarnessDriver) -> Path:
        held = site(said)
        assert held is not None
        installed.append(held)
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
    (directory,) = installed
    assert directory.is_relative_to(cache() / "harnessdrivers" / "toy")
    assert isinstance(driven("toy"), harnessed.HarnessDriver)


def _touched(at: Path) -> None:
    """Says an `hmz.toml` was written again, whatever the clock's grain."""
    toml = at / "hmz.toml"
    toml.write_text(toml.read_text() + "\n")
    stamp = toml.stat()
    os.utime(toml, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000))


def test_a_driver_edited_after_it_loaded_is_driven_as_it_was_until_a_restart(
    home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    at = _package(finding.user() / "toy", "toy")
    first = driven("toy")
    made = first.agent
    (at / "toy_driver.py").write_text(
        _MODULE.format(cls="Toy", id_="toy", aliases=("toy",)) + "\nEDITED = True\n"
    )
    _touched(at)

    with caplog.at_level("WARNING"):
        again = driven("toy")
        driven("toy")

    # What was made of it keeps being of the classes it was made of.
    assert again is first
    assert again.agent is made
    assert not getattr(sys.modules["toy_driver"], "EDITED", False)
    assert [one.message for one in caplog.records].count(
        f"the harness driver toy ({at.absolute()}) changed after it was loaded: it is "
        "driven as it was until Humanize is restarted"
    ) == 1


def test_a_builtin_driver_is_never_loaded_again(
    home: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    del home
    at = _package(tmp_path / "builtin" / "toy", "toy")
    first = driven("toy")
    _touched(at)

    with caplog.at_level("WARNING"):
        assert driven("toy") is first
    assert not caplog.records


def test_a_driver_that_will_not_load_hides_none_of_its_id_behind_it(
    home: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _package(tmp_path / "builtin" / "toy", "toy")
    near = _package(finding.user() / "toy", "toy")
    (near / "toy_driver.py").write_text("raise RuntimeError('broken')\n")
    assert described()["toy"].origin == "user"

    with caplog.at_level("WARNING"):
        one = driven("toy")
        assert driven("toy") is one

    assert isinstance(one, harnessed.HarnessDriver)
    assert harnessed.capable("toy", harnessed.HarnessDriver) is one
    # Said once, with why, and what the registry says of the id is the one driven.
    said = [each.message for each in caplog.records]
    assert len(said) == 1
    assert "will not load, and builtin's of it" in said[0]
    assert "RuntimeError: broken" in said[0]
    assert described()["toy"].origin == "builtin"
    assert harnessed.find("toy") == described()["toy"]
    # The same table while nothing changes, which whatever keeps what it made of it relies on.
    assert described() is described()


def test_a_driver_whose_dependencies_are_not_installed_is_not_passed_over(
    home: Path, tmp_path: Path
) -> None:
    _package(tmp_path / "builtin" / "toy", "toy")
    _package(
        finding.user() / "toy",
        "toy",
        extra='dependencies = ["six"]',
    )

    with pytest.raises(OSError, match="not installed"):
        driven("toy")
    assert described()["toy"].origin == "user"


def test_what_signs_a_dependency_that_is_not_installed_is_not_shown(home: Path) -> None:
    at = "h.example/d-1-py3-none-any.whl"
    depends = f'["six", "d @ https://me:hun@ter2@{at}"]'
    _package(finding.user() / "toy", "toy", extra=f"dependencies = {depends}")

    with pytest.raises(OSError, match="not installed") as refused:
        driven("toy")

    assert f"depends on six, d @ https://***@{at}, which are" in str(refused.value)


def test_a_driver_that_will_not_load_with_none_behind_it_says_why(home: Path) -> None:
    near = _package(finding.user() / "toy", "toy")
    (near / "toy_driver.py").write_text("raise RuntimeError('broken')\n")

    with pytest.raises(ValueError, match="RuntimeError: broken"):
        driven("toy")
    assert described()["toy"].origin == "user"


def test_a_driver_that_will_not_load_is_not_tried_again_until_edited(
    home: Path,
) -> None:
    at = _package(finding.user() / "toy", "toy")
    (at / "toy_driver.py").write_text("raise RuntimeError('broken')\n")
    with pytest.raises(ValueError, match="RuntimeError: broken"):
        driven("toy")
    (at / "toy_driver.py").write_text(
        _MODULE.format(cls="Toy", id_="toy", aliases=("toy",))
    )
    with pytest.raises(ValueError, match="RuntimeError: broken"):
        driven("toy")
    _touched(at)
    assert isinstance(driven("toy"), harnessed.HarnessDriver)


def test_what_signs_in_to_a_repository_that_holds_no_driver_is_not_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "hmz.runtime.flowing.loading.pinned",
        lambda *_, **__: tmp_path,  # pyright: ignore[reportUnknownLambdaType]
    )
    (tmp_path / "hmz.toml").write_text('format = "0"\ntype = "nothing"\n')
    with pytest.raises(ValueError, match="holds no") as failed:
        harnessdriving.install("git+https://me:TOKEN@h.test/r")
    assert "TOKEN" not in str(failed.value)
