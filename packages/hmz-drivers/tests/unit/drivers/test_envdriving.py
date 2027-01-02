"""Env drivers as packages: their `hmz.toml`, where they are found, installing and removing one.

`uv` is stood in for: nothing here starts a process.
"""

from __future__ import annotations

import json
import subprocess
import tarfile
from typing import TYPE_CHECKING, Any

import pytest

from hmz.drivers import envdriving
from hmz.drivers._internal.places import cache, data
from hmz.drivers.envdriving import (
    drivers,
    finding,
    named,
)
from hmz.drivers.envdriving.loaded import loaded
from hmz.drivers.manifest import (
    EnvDriver,
    ManifestError,
    Ref,
    loads,
)

from .doubles_u10 import settle

if TYPE_CHECKING:
    from pathlib import Path


def _toml(
    id_: str = "toy",
    *,
    dependencies: tuple[str, ...] = (),
    python: str = "",
    object_: str = "toy_driver:Toy",
) -> str:
    deps = ", ".join(json.dumps(one) for one in dependencies)
    return (
        f'format = "0"\ntype = "env-driver"\nid = "{id_}"\nname = "Toy {id_}"\n'
        f"dependencies = [{deps}]\n"
        + (f'requires-python = "{python}"\n' if python else "")
        + f'\n[driver]\nobject = "{object_}"\nenv-mixins = ["image", "gpu"]\n'
        'pool = "accelerated"\nhere-default = true\n'
    )


def _package(at: Path, id_: str = "toy", **said: Any) -> Path:
    """Writes a driver package into `at`: its `hmz.toml` and its module."""
    at.mkdir(parents=True, exist_ok=True)
    (at / "hmz.toml").write_text(_toml(id_, **said))
    (at / "toy_driver.py").write_text("class Toy:\n    pass\n")
    return at


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A project and a home of the test's own, Humanize's own drivers in `builtin/`."""
    project = settle(monkeypatch, tmp_path)
    builtin = tmp_path / "builtin"
    builtin.mkdir()
    monkeypatch.setattr(finding, "builtin", lambda: builtin)
    return project


class Uv:
    """`uv pip install --target`, stood in for: it writes a module per requirement."""

    def __init__(self) -> None:
        self.argv: list[list[str]] = []
        self.fails = False

    def __call__(self, argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        self.argv.append(argv)
        if self.fails:
            return subprocess.CompletedProcess(argv, 1, "", "error: no such package\n")
        target = argv[argv.index("--target") + 1]
        from pathlib import Path

        Path(target).mkdir(parents=True)
        for one in argv[argv.index(target) + 1 :]:
            (Path(target) / f"{one.split('=')[0].split('>')[0]}.py").write_text("")
        return subprocess.CompletedProcess(argv, 0, "", "")


# ----------------------------------------------------------------------------- hmz.toml


def test_an_env_driver_reads_with_its_driver_and_dependencies() -> None:
    said = loads(
        _toml(dependencies=("six>=1.16", "e2b; python_version>'3.0'"), python=">=3.12")
    )

    assert isinstance(said, EnvDriver)
    assert (said.id, said.name) == ("toy", "Toy toy")
    assert said.driver.object == "toy_driver:Toy"
    assert (said.driver.module, said.driver.attr) == ("toy_driver", "Toy")
    assert said.driver.env_mixins == ("image", "gpu")
    assert said.driver.pool == "accelerated"
    assert said.driver.here_default
    assert said.dependencies == ("six>=1.16", "e2b; python_version>'3.0'")
    assert said.requires_python == ">=3.12"
    assert said.runs_on("3.14.0")
    assert not said.runs_on("3.11.9")


@pytest.mark.parametrize(
    ("requirement", "accepted"),
    [
        ("toy-sdk>=1.2", True),
        ("toy-sdk @ https://example.org/toy.whl", True),
        ("toy-sdk @ git+https://example.org/toy.git@main", True),
        ("toy-sdk @ file:///src/toy", False),
        ("toy-sdk @ FILE://host/share/toy", False),
        ("toy-sdk @ git+file://host/src/toy", False),
        ("toy-sdk @ /src/toy", False),
        ("toy-sdk @ ./toy", False),
        ("toy-sdk @ ../toy", False),
        ("toy-sdk @ ~/toy", False),
        (r"toy-sdk @ C:\src\toy", False),
        ("toy-sdk @ //host/share/toy", False),
        ("toy-sdk @ https:///toy", False),
    ],
)
def test_driver_requirements_exclude_local_sources(
    requirement: str, accepted: bool
) -> None:
    text = _toml(dependencies=(requirement,))
    if accepted:
        manifest = loads(text)
        assert isinstance(manifest, EnvDriver)
        assert manifest.dependencies == (requirement,)
    else:
        with pytest.raises(ManifestError, match="local dependency"):
            loads(text)


def test_a_driver_says_what_it_takes_in_brackets() -> None:
    said = loads(_toml() + "address = '[a-z]+(:[0-9]+)?'\n")

    assert isinstance(said, EnvDriver)
    assert said.driver.address == "[a-z]+(:[0-9]+)?"


def test_a_driver_says_little_and_is_given_the_rest() -> None:
    said = loads(
        'format = "0"\ntype = "env-driver"\nid = "apple-container"\nname = "A"\n'
        '[driver]\nobject = "a:B"\n'
    )

    assert isinstance(said, EnvDriver)
    assert said.driver.env_mixins == ()
    assert said.driver.pool == "none"
    assert not said.driver.here_default
    assert said.driver.address is None
    assert said.dependencies == ()
    assert said.requires_python is None
    assert said.runs_on("3.0")


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (_toml("Toy"), "is not an env driver id"),
        (_toml("toy_box"), "is not an env driver id"),
        (_toml(object_="toy"), "is not <module>:<object>"),
        (_toml(dependencies=("not a requirement!",)), "is no PEP 508 requirement"),
        (_toml(python="three"), "is no PEP 440 version specifier"),
        (_toml().replace('"image", "gpu"', '"GPU"'), "is not an env mixin"),
        (_toml().replace('"image", "gpu"', '"gpu", "gpu"'), "names a mixin twice"),
        (_toml().replace('"accelerated"', '"quantum"'), "pool"),
        (_toml().replace('[driver]\nobject = "toy_driver:Toy"\n', ""), "driver"),
        (_toml() + "address = '[a-'\n", "is no regular expression"),
    ],
)
def test_a_driver_said_wrong_is_refused_saying_why(text: str, why: str) -> None:
    with pytest.raises(ManifestError, match=why):
        loads(text)


def test_a_ref_to_an_env_driver_holds_a_url() -> None:
    said = loads(
        'format = "0"\ntype = "ref"\n[ref]\nof = "env-driver"\nurl = "../toy"\n'
    )

    assert isinstance(said, Ref)
    assert said.of == "env-driver"
    assert said.source.kind == "path"


@pytest.mark.parametrize(
    ("depends", "shown"),
    [
        ("https://me:hun@ter2@h.example/d.whl y", "https://***@h.example/d.whl y"),
        ("file://me:hunter2@h.example/d.whl", "file://***@h.example/d.whl"),
    ],
)
def test_what_signs_a_dependency_that_is_refused_is_not_shown(
    depends: str, shown: str
) -> None:
    with pytest.raises(ManifestError) as refused:
        loads(_toml(dependencies=(f"dep @ {depends}",)))

    assert f"'dep @ {shown}'" in str(refused.value)
    assert "hun" not in str(refused.value)
    assert "ter2" not in str(refused.value)


def test_what_signs_a_dependency_that_is_not_installed_is_not_shown(home: Path) -> None:
    del home
    at = "h.example/d-1-py3-none-any.whl"
    depends = ("six", f"d @ https://me:hun@ter2@{at}")
    _package(finding.user() / "toy", dependencies=depends)
    (toy,) = drivers().drivers

    with pytest.raises(OSError, match="not installed") as refused:
        loaded(toy, prepare=False)

    assert f"depends on six, d @ https://***@{at}, which are" in str(refused.value)


# ----------------------------------------------------------------------------- finding


def test_each_id_is_answered_by_the_nearest_place(home: Path, tmp_path: Path) -> None:
    _package(finding.builtin() / "toy")
    _package(finding.builtin() / "docker", "docker")
    _package(data() / "envdrivers" / "toy")
    _package(home / ".hmz" / "envdrivers" / "mine", "toy")

    found = drivers()

    assert [(one.id, one.origin) for one in found.drivers] == [
        ("docker", "builtin"),
        ("toy", "user"),
    ]
    assert [one.origin for one in found.shadowed] == ["builtin"]
    assert found.skipped == ()
    toy = named("toy")
    assert toy is not None
    assert toy.root == finding.user() / "toy"
    assert toy.installed is None
    assert named("nothing") is None


def test_a_driver_left_under_flowverses_is_no_driver(home: Path) -> None:
    del home
    left = data() / "flowverses" / "team" / "envdrivers"
    _package(left / "e2b", "e2b")
    _package(left / "toy")
    (left / "toy" / finding.RECORD).write_text(
        json.dumps({"id": "toy", "verse": "team"})
    )

    found = drivers()

    assert found == envdriving.Found()
    assert named("e2b") is None
    assert finding.places("env-driver", finding.builtin()) == [
        ("user", finding.user()),
        ("builtin", finding.builtin()),
    ]
    assert finding.installed("toy") == []


def test_an_installed_driver_is_the_user_s_alone(home: Path) -> None:
    del home
    mine = _package(finding.user() / "toy")
    (mine / finding.RECORD).write_text(json.dumps({"id": "toy", "url": "./toy"}))

    (toy,) = drivers().drivers

    assert finding.installed("toy") == [mine]
    assert toy.installed == finding.Installed(id="toy", url="./toy")


def test_no_place_need_be_there(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del home
    monkeypatch.setattr(finding, "builtin", lambda: tmp_path / "gone")

    assert drivers() == envdriving.Found()


def test_what_cannot_be_taken_is_skipped_with_why(home: Path) -> None:
    mine = finding.user()
    _package(mine / "a")
    _package(mine / "b")
    _package(mine / "old", "old", python="<3.0")
    (mine / "broken").mkdir()
    (mine / "broken" / "hmz.toml").write_text("not toml")
    (mine / "flow").mkdir()
    (mine / "flow" / "hmz.toml").write_text(
        'format = "0"\ntype = "flow"\nid = "f"\nname = "f"\n'
        '[entries.f]\nfunction = "__init__:f"\n'
    )

    found = drivers()

    assert [one.at for one in found.drivers] == [mine / "a"]
    whys = {one.at.name: one.why for one in found.skipped}
    assert set(whys) == {"b", "old", "broken", "flow"}
    assert "is an env driver called toy already" in whys["b"]
    assert "runs on Python <3.0" in whys["old"]
    assert "is not TOML" in whys["broken"]
    assert "a flow is not taken here" in whys["flow"]


def test_a_driver_may_be_an_archive(home: Path, tmp_path: Path) -> None:
    packed = _package(tmp_path / "toy")
    archive = finding.user() / "toy.tar.gz"
    archive.parent.mkdir(parents=True)
    with tarfile.open(archive, "w:gz") as writing:
        writing.add(packed, arcname="toy")

    toy = named("toy")

    assert toy is not None
    assert toy.at == archive
    assert (toy.root / "toy_driver.py").is_file()
    assert toy.root.is_relative_to(cache())


# ----------------------------------------------------------------------------- installing


def test_a_skipped_entry_claims_no_id(home: Path) -> None:
    mine = finding.user()
    _package(mine / "a-old", python="<3.0")
    _package(mine / "b-new")

    toy = named("toy")

    assert toy is not None
    assert toy.at == mine / "b-new"
