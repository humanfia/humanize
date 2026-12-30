"""Env drivers as packages: their `hmz.toml`, where they are found, installing and removing one.

`uv` is stood in for: nothing here starts a process.
"""

from __future__ import annotations

import json
import subprocess
import tarfile
from typing import TYPE_CHECKING, Any

import pytest

from hmz.places import cache, data
from hmz.runtime import envdriving
from hmz.runtime.envdriving import (
    RECORD,
    drivers,
    finding,
    install,
    installing,
    named,
    prepared,
    remove,
    site,
)
from hmz.runtime.envdriving.loaded import loaded
from hmz.runtime.flowing import verses
from hmz.runtime.flowing.index import fetched, index
from hmz.runtime.flowing.manifest import (
    EnvDriver,
    ManifestError,
    Ref,
    loads,
)
from tests.support.daemon.doubles_u10 import ref, settle, verse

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


@pytest.fixture
def uv(monkeypatch: pytest.MonkeyPatch) -> Uv:
    held = Uv()
    monkeypatch.setattr(subprocess, "run", held)

    def which(_: str) -> str:
        return "/bin/uv"

    monkeypatch.setattr(installing.shutil, "which", which)
    return held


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


# ----------------------------------------------------------------------------- finding


def test_each_id_is_answered_by_the_nearest_place(home: Path, tmp_path: Path) -> None:
    _package(finding.builtin() / "toy")
    _package(finding.builtin() / "docker", "docker")
    _package(data() / "flowverses" / "team" / "envdrivers" / "toy")
    _package(data() / "flowverses" / "team" / "envdrivers" / "e2b", "e2b")
    _package(data() / "envdrivers" / "toy")
    _package(home / ".hmz" / "envdrivers" / "mine", "toy")

    found = drivers()

    assert [(one.id, one.origin) for one in found.drivers] == [
        ("docker", "builtin"),
        ("e2b", "flowverse"),
        ("toy", "user"),
    ]
    assert found.find("e2b") is not None
    assert found.drivers[1].verse == "team"
    assert [one.origin for one in found.shadowed] == ["flowverse", "builtin"]
    assert found.skipped == ()
    toy = named("toy")
    assert toy is not None
    assert toy.root == finding.user() / "toy"
    assert toy.installed is None
    assert named("nothing") is None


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


def test_a_directory_is_installed_into_the_users_drivers_with_its_record(
    home: Path, tmp_path: Path, uv: Uv
) -> None:
    del home
    source = _package(tmp_path / "toy")
    (source / "__pycache__").mkdir()

    one = install(str(source))

    assert (one.id, one.origin) == ("toy", "user")
    assert one.at == data() / "envdrivers" / "toy"
    assert (one.at / "toy_driver.py").is_file()
    assert not (one.at / "__pycache__").exists()
    assert one.installed == envdriving.Installed(id="toy", url=str(source))
    assert (one.at / RECORD).is_file()
    assert site(one) is None
    assert prepared(one) is None
    assert uv.argv == []


def test_user_storage_can_move_but_a_driver_cannot_link_back_to_the_workspace(
    home: Path, tmp_path: Path
) -> None:
    storage = tmp_path / "storage"
    storage.mkdir()
    data().parent.mkdir(parents=True, exist_ok=True)
    data().symlink_to(storage, target_is_directory=True)
    mine = home / ".hmz" / "envdrivers"
    source = _package(mine / "toy")
    copy = install(str(source))
    linked = finding.user() / "linked"
    linked.symlink_to(_package(mine / "linked", "linked"), target_is_directory=True)

    found = drivers()
    assert found.drivers == (copy,)
    assert copy.root.samefile(storage / "envdrivers" / "toy")
    assert [one.at for one in found.skipped] == [linked]


def test_a_link_cannot_turn_an_install_into_a_live_workspace_reference(
    home: Path, tmp_path: Path
) -> None:
    source = _package(home / ".hmz" / "envdrivers" / "toy")
    copy = install(str(source))
    link = source / "helpers"
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        install(str(source))
    assert named("toy") == copy
    # An older installation may already have preserved such a link.
    (copy.root / "helpers").symlink_to(source, target_is_directory=True)
    assert named("toy") is None


def test_what_a_driver_depends_on_is_installed_once_for_this_python(
    home: Path, tmp_path: Path, uv: Uv
) -> None:
    del home
    source = _package(tmp_path / "toy", dependencies=("six",))

    one = install(str(source))
    at = site(one)

    assert at is not None
    assert at.is_relative_to(cache() / "envdrivers" / "toy")
    assert at.name == "site"
    assert (at / "six.py").is_file()
    (argv,) = uv.argv
    assert argv[1:4] == ["pip", "install", "--quiet"]
    assert argv[-1] == "six"
    assert prepared(one) == at
    install(str(source))
    assert len(uv.argv) == 1
    other = loads(_toml(dependencies=("six", "attrs")))
    assert isinstance(other, EnvDriver)
    assert site(other) != at


def test_req_daemon_071_a_dependency_naming_a_variable_is_used_only_where_it_is_installed(
    home: Path, uv: Uv
) -> None:
    del home
    said = loads(
        _toml(dependencies=("six", "dep @ https://h.example/${HOME}/dep-1.zip"))
    )
    assert isinstance(said, EnvDriver)
    at = site(said)
    assert at is not None

    with pytest.raises(OSError, match="may name no variable of the environment"):
        prepared(said)
    assert uv.argv == []

    at.mkdir(parents=True)
    assert prepared(said) == at


def test_what_signs_a_dependency_that_is_not_installed_is_not_shown(home: Path) -> None:
    del home
    at = "h.example/d-1-py3-none-any.whl"
    depends = ("six", f"d @ https://me:hun@ter2@{at}")
    _package(finding.user() / "toy", dependencies=depends)
    (toy,) = drivers().drivers

    with pytest.raises(OSError, match="not installed") as refused:
        loaded(toy, prepare=False)

    assert f"depends on six, d @ https://***@{at}, which are" in str(refused.value)


def test_a_failed_dependency_install_installs_nothing(
    home: Path, tmp_path: Path, uv: Uv
) -> None:
    del home
    uv.fails = True
    source = _package(tmp_path / "toy", dependencies=("nothing-at-all",))

    with pytest.raises(OSError, match="no such package"):
        install(str(source))

    assert named("toy") is None
    assert not list((cache() / "envdrivers" / "toy").iterdir())


def test_no_uv_is_said(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    del home

    def which(_: str) -> None:
        return None

    monkeypatch.setattr(installing.shutil, "which", which)
    signed = "dep @ git+https://me:hunter2@h.example/dep"
    source = _package(tmp_path / "toy", dependencies=("six", signed))

    with pytest.raises(OSError, match="takes uv, which is not on PATH") as why:
        install(str(source))
    assert "dep @ git+https://***@h.example/dep" in str(why.value)
    assert "hunter2" not in str(why.value)


def test_an_archive_and_a_ref_are_installed_too(home: Path, tmp_path: Path) -> None:
    del home
    packed = _package(tmp_path / "toy")
    archive = tmp_path / "toy.tgz"
    with tarfile.open(archive, "w:gz") as writing:
        writing.add(packed, arcname="toy")
    pointing = ref(tmp_path / "pointing", "../toy", "env-driver")

    assert install(str(archive)).installed == envdriving.Installed(
        id="toy", url=str(archive)
    )
    assert install(str(pointing)).at == data() / "envdrivers" / "toy"


@pytest.mark.parametrize(
    ("said", "version", "why"),
    [
        ("{tmp}/nowhere", "", "neither a directory nor an archive"),
        ("{tmp}/flow", "", "holds no env driver: its hmz.toml is a flow"),
        ("{tmp}/to-flow", "", "is a flow, not the env-driver its ref says"),
        ("{tmp}/to-ref", "", "a ref is followed once, never on to another"),
        ("{tmp}/of-flow", "", "holds no env driver: its hmz.toml is a ref to a flow"),
        ("{tmp}/old", "", "runs on Python <3.0"),
        ("{tmp}/toy", "v1", "a version is named only for a driver a flowverse lists"),
        ("@team", "", "is not @<flowverse>/<driver>"),
        ("ftp://x/y", "", "is not git"),
    ],
)
def test_install_refuses(
    home: Path, tmp_path: Path, said: str, version: str, why: str
) -> None:
    del home
    _package(tmp_path / "toy")
    _package(tmp_path / "old", "old", python="<3.0")
    (tmp_path / "flow").mkdir()
    (tmp_path / "flow" / "hmz.toml").write_text(
        'format = "0"\ntype = "flow"\nid = "f"\nname = "f"\n'
        '[entries.f]\nfunction = "__init__:f"\n'
    )
    ref(tmp_path / "to-flow", "../flow", "env-driver")
    ref(tmp_path / "to-ref", "../to-flow", "env-driver")
    ref(tmp_path / "of-flow", "../toy", "flow")

    with pytest.raises(ValueError, match=why):
        install(said.format(tmp=tmp_path), version)


@pytest.fixture
def team(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A flowverse called `team` holding the driver `toy` and a flow, read where it is."""
    del home

    def tags(_url: str, *, theirs: bool) -> list[tuple[str, str]]:
        assert not theirs, "a ref of a directory of the user's own is the user's"
        return []

    monkeypatch.setattr(verses, "tags", tags)
    root = verse(tmp_path / "team")
    _package(root / "flows" / "envdrivers" / "toy")
    ref(data() / "flows" / "team", str(root))
    return root


def test_a_flowverse_lists_its_drivers_apart_from_its_flows(team: Path) -> None:
    listed = index("team")

    assert listed.flows == ()
    assert [(one.id, one.kind, one.path) for one in listed.drivers] == [
        ("toy", "env-driver", "flows/envdrivers/toy")
    ]
    assert listed.driver("toy") is not None
    got = fetched("team", "toy", driver=True)
    assert (got.at, got.version) == (team / "flows" / "envdrivers" / "toy", "current")
    with pytest.raises(ValueError, match="lists no flow called toy"):
        fetched("team", "toy")


def test_a_driver_of_a_flowverse_is_installed_beside_it(team: Path) -> None:
    del team
    one = install("@team/toy")

    assert (one.origin, one.verse) == ("flowverse", "team")
    assert one.at == data() / "flowverses" / "team" / "envdrivers" / "toy"
    assert one.installed is not None
    assert (one.installed.verse, one.installed.version) == ("team", "current")
    assert remove("@other/toy") is False
    assert remove("@team/toy") is True
    assert named("toy") is None


def test_remove_takes_the_nearest_installed_copy(
    home: Path, tmp_path: Path, uv: Uv
) -> None:
    del uv
    _package(finding.builtin() / "docker", "docker")
    _package(home / ".hmz" / "envdrivers" / "mine", "mine")
    install(str(_package(tmp_path / "toy")))

    assert remove("toy") is True
    assert remove("toy") is False
    assert named("toy") is None
    with pytest.raises(ValueError, match="built into Humanize"):
        remove("docker")
    with pytest.raises(ValueError, match="no installed copy"):
        remove("mine")


def test_a_skipped_entry_claims_no_id(home: Path) -> None:
    mine = finding.user()
    _package(mine / "a-old", python="<3.0")
    _package(mine / "b-new")

    toy = named("toy")

    assert toy is not None
    assert toy.at == mine / "b-new"


def test_an_install_that_no_longer_runs_is_still_removed(
    home: Path, tmp_path: Path
) -> None:
    del home
    install(str(_package(tmp_path / "toy")))
    (data() / "envdrivers" / "toy" / "hmz.toml").write_text(_toml(python="<3.0"))
    assert named("toy") is None

    assert remove("toy") is True
    assert not (data() / "envdrivers" / "toy").exists()
    with pytest.raises(ValueError, match="is not @<flowverse>/<driver>"):
        remove("@/toy")


def test_what_signs_in_to_a_repository_that_holds_no_driver_is_not_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "hmz.runtime.flowing.loading.pinned",
        lambda *_, **__: tmp_path,  # pyright: ignore[reportUnknownLambdaType]
    )
    (tmp_path / "hmz.toml").write_text('format = "0"\ntype = "nothing"\n')
    with pytest.raises(ValueError, match="holds no") as failed:
        envdriving.install("git+https://me:TOKEN@h.test/r")
    assert "TOKEN" not in str(failed.value)
