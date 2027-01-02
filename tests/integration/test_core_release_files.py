"""The files a release is, as `.github/workflows/publish.yml` builds, checks and publishes them.

The workflow names the Python packages in each step that handles them, and refuses a run whose
files are not the ones a release has. Those names are held here to `packages/`, so that a package
added is one released unless it says it is for a checkout alone, as that of the drivers does; and
the step that checks the files is run on files made up.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
import yaml

from tests.support.core.published import PROJECTS, PUBLISHED

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

ROOT = Path(__file__).resolve().parents[2]

SCRIPTS = ROOT / ".github/scripts"

#: Found before a test's own `PATH` is set, which has none of what the suite is run with.
JQ = shutil.which("jq")

#: The steps that read or write what `hmz-sdk` states of the programs.
stating = pytest.mark.skipif(
    sys.platform != "linux" or JQ is None,
    reason="the steps run on Linux, with GNU's tools and jq",
)

#: Every distribution a release has on PyPI, and those of them it depends on.
NEEDS: dict[str, set[str]] = {
    name: {
        need
        for line in project.get("dependencies", [])
        if (need := re.split(r"[^\w-]", line)[0]).startswith("hmz")
    }
    for name, project in PUBLISHED.items()
}

PACKAGES = set(NEEDS)

VERSION, PEP440 = "1.2.0-beta.3", "1.2.0b3"

UNIX = ("linux-x86_64", "linux-aarch64", "darwin-x86_64", "darwin-aarch64")

DISTRIBUTIONS = {
    f"{package.replace('-', '_')}-{PEP440}{suffix}"
    for package in PACKAGES
    for suffix in ("-py3-none-any.whl", ".tar.gz")
}

#: The archives of `hmz-daemon` in a release, by the platform each is for.
ARCHIVES = {platform: f"hmz-daemon-{VERSION}-{platform}.tar.gz" for platform in UNIX}

ASSETS = {
    f"humanize-{VERSION}-macos-universal.dmg",
    f"humanize-{VERSION}-windows-x64-setup.exe",
    *(
        f"{program}-{VERSION}-{platform}.tar.gz"
        for program in ("hmz-connector", "hmz-daemon")
        for platform in UNIX
    ),
}


@cache
def _jobs() -> dict[str, Any]:
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())
    return cast("dict[str, Any]", workflow["jobs"])


def _runs(job: str, step: str) -> str:
    """The line a named step of a job is."""
    (found,) = (one for one in _jobs()[job]["steps"] if one.get("name") == step)
    return cast("str", found["run"])


def _whole(run: str) -> str:
    """What a step runs, with that of each command of `.github/scripts` it is."""
    for script, command in re.findall(
        r"\.github/scripts/(release-(?:build|publish)\.sh) ([\w-]+)", run
    ):
        said = (SCRIPTS / script).read_text()
        (does,) = re.findall(
            rf"^{command.replace('-', '_')}\(\) \{{\n(.*?)^\}}$",
            said,
            re.MULTILINE | re.DOTALL,
        )
        run += does
    return run


def _named(script: str) -> set[str]:
    """The packages a step goes through, of the one loop over them it has."""
    (named,) = re.findall(r"for pkg in ([\w -]+); do", script)
    return set(named.split())


#: The jobs that upload to PyPI, in their order: one before the GitHub release, and one after it.
UPLOADING = ("publish-flowrt", "publish-clients")


def _uploads() -> list[dict[str, str]]:
    """The uploads to PyPI, in their order."""
    return [
        cast("dict[str, str]", upload)
        for job in UPLOADING
        for upload in _jobs()[job]["strategy"]["matrix"]["include"]
    ]


def _needs(job: str) -> set[str]:
    """Every job that has ended well before this one starts."""
    said = _jobs()[job].get("needs", [])
    direct = {said} if isinstance(said, str) else set(cast("list[str]", said))
    return direct.union(*(_needs(one) for one in direct))


def test_no_package_but_these_is_on_pypi() -> None:
    """The drivers are fetched at the release's tag, and the programs from the release."""
    assert {"hmz", "hmz-web", "hmz-sdk", "hmz-flowrt"} == PACKAGES
    for package, needs in NEEDS.items():
        assert needs <= PACKAGES, package
    for project in PUBLISHED.values():
        for extra, brings in project.get("optional-dependencies", {}).items():
            ours = {re.split(r"[^\w-]", one)[0] for one in brings if one[:3] == "hmz"}
            assert ours <= PACKAGES, extra


def test_every_package_is_uploaded_once_and_after_what_it_depends_on() -> None:
    strategy = _jobs()["publish-clients"]["strategy"]
    assert (strategy["max-parallel"], strategy["fail-fast"]) == (1, True)
    there: list[str] = []
    for upload in _uploads():
        after = set(upload["after"].split()) - {"release"}
        # What an upload waits for went before it, and is all that it needs.
        assert NEEDS[upload["package"]] <= after <= set(there), upload["package"]
        there.append(upload["package"])
    assert sorted(there) == sorted(PACKAGES)
    last = _uploads()[-1]
    assert last["package"] == "hmz"
    assert set(last["after"].split()) == {"release", *PACKAGES} - {"hmz"}


def test_hmz_sdk_is_uploaded_once_the_release_it_fetches_from_is_published() -> None:
    """One installed before that would ask for files nobody can fetch yet."""
    for job, needs in (("publish-flowrt", False), ("publish-clients", True)):
        assert ("release" in _needs(job)) is needs
        for upload in _jobs()[job]["strategy"]["matrix"]["include"]:
            assert ("release" in upload["after"].split()) is needs
            # And what the daemon of the release installs is there before it.
            assert (upload["package"] == "hmz-flowrt") is not needs
    assert "publish-flowrt" in _needs("release")
    # And nothing is uploaded anywhere before every file of the release is there.
    for job in (*UPLOADING, "release"):
        assert "assemble" in _needs(job)


def test_every_package_is_uploaded_with_the_same_checks() -> None:
    first, last = (_jobs()[job] for job in UPLOADING)
    assert first["steps"] == last["steps"]
    for kept in ("environment", "permissions", "runs-on"):
        assert first[kept] == last[kept]
    # What PyPI's trusted publisher names.
    assert first["environment"]["name"] == "pypi"


def test_no_program_in_rust_is_a_package_of_python() -> None:
    """A release has each program on GitHub, and PyPI has none of them."""
    crates = {
        tomllib.loads(one.read_text())["package"]["name"]
        for one in (ROOT / "packages").glob("*/Cargo.toml")
    }
    assert {"coganchor", "hmz-connector", "hmz-daemon"} <= crates
    assert not crates & PACKAGES
    needed = [
        line
        for project in PROJECTS
        for extra in (
            project.get("dependencies", []),
            *project.get("optional-dependencies", {}).values(),
        )
        for line in extra
    ]
    assert not {re.split(r"[^\w-]", one)[0] for one in needed} & crates


def test_every_package_is_built_and_pinned_to_the_release() -> None:
    script = _whole(_runs("build", "Build the wheels and the sdists"))
    assert _named(script) == PACKAGES
    assert ".github/scripts/release-stamp.py" in script
    stamp = (SCRIPTS / "release-stamp.py").read_text()
    (first_party,) = re.findall(r"first_party = \{([^}]*)\}", stamp)
    # Every one but `hmz`, which no other needs.
    assert set(re.findall(r'"([\w-]+)"', first_party)) == PACKAGES - {"hmz"}


@pytest.mark.parametrize("job", ["coganchor", "connector", "daemon"])
def test_a_program_is_built_for_every_platform(job: str) -> None:
    built = _jobs()[job]["strategy"]["matrix"]["include"]
    assert {one["platform"] for one in built} == set(UNIX)


def test_what_is_built_on_a_mac_runs_from_the_oldest_macos_there_is_a_wheel_for() -> (
    None
):
    """Of a job that names none, the C is built for the macOS of the runner's Xcode."""
    oldest: dict[str, str | None] = {}
    for name, job in _jobs().items():
        rows = job.get("strategy", {}).get("matrix", {}).get("include", [])
        if not any("macos" in on for on in (job.get("runs-on", ""), *map(str, rows))):
            continue
        script = "\n".join(_whole(step.get("run", "")) for step in job["steps"])
        if "cargo build" in script:
            oldest[name] = job.get("env", {}).get("MACOSX_DEPLOYMENT_TARGET")
        elif "tauri build" in script:
            # Tauri gives cargo the one its own file names.
            app = ROOT / "packages/hmz-desktop/src-tauri/tauri.conf.json"
            oldest[name] = json.loads(app.read_text())["bundle"]["macOS"][
                "minimumSystemVersion"
            ]
    assert oldest == dict.fromkeys(
        ("coganchor", "connector", "daemon", "desktop"), "11.0"
    )


@pytest.mark.skipif(
    sys.platform != "linux", reason="the script is of the programs for Linux"
)
def test_what_builds_a_linux_program_is_installed_by_hash(tmp_path: Path) -> None:
    """A version alone is whatever PyPI says it is on the day of the release."""
    tools = tmp_path / "bin"
    tools.mkdir()
    for tool, does in (
        ("rustup", ":"),
        ("sudo", ":"),
        (
            "uv",
            'if [ "$1" = pip ]; then echo "$@" >"$SAID/told"; cat >"$SAID/given"; fi',
        ),
    ):
        (tools / tool).write_text(f"#!/bin/sh\n{does}\n")
        (tools / tool).chmod(0o755)

    subprocess.run(
        [SCRIPTS / "release-build.sh", "toolchain"],
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "SAID": str(tmp_path),
            "TARGET": "x86_64-unknown-linux-musl",
            "RUNNER_OS": "Linux",
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_PATH": str(tmp_path / "path"),
        },
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=30,
    )

    told = (tmp_path / "told").read_text().split()
    # Nothing by name on the command line, where no hash can be.
    assert not [one for one in told if "==" in one]
    assert "--require-hashes" in told
    assert told[told.index("--only-binary") + 1] == ":all:"
    assert told[told.index("-r") + 1] == "-"
    given = (tmp_path / "given").read_text().replace("\\\n", " ").splitlines()
    wanted = [one.split() for one in given if one.strip()]
    assert {one[0].split("==")[0] for one in wanted} == {"cargo-zigbuild", "ziglang"}
    for name, *hashes in wanted:
        assert re.fullmatch(r"[\w-]+==[\d.]+", name)
        assert hashes
        for one in hashes:
            assert re.fullmatch(r"--hash=sha256:[0-9a-f]{64}", one), name


@pytest.mark.parametrize(
    ("job", "program"),
    [
        ("coganchor", "coganchor"),
        ("connector", "hmz-connector"),
        ("daemon", "hmz-daemon"),
    ],
)
@pytest.mark.skipif(
    sys.platform != "linux", reason="the script is of the programs for Linux"
)
@pytest.mark.parametrize("passes", [True, False])
def test_a_linux_program_is_checked_before_it_is_kept(
    tmp_path: Path, job: str, program: str, passes: bool
) -> None:
    (manifest,) = (
        one.relative_to(ROOT)
        for one in (ROOT / "packages").glob("*/Cargo.toml")
        if tomllib.loads(one.read_text())["package"]["name"] == program
    )
    crate, tools = (tmp_path / manifest).parent, tmp_path / "bin"
    scripts, kept = tmp_path / ".github/scripts", tmp_path / "temp"
    for made in (crate, tools, scripts, kept):
        made.mkdir(parents=True)
    for told in (manifest, Path("Cargo.lock")):
        (tmp_path / told).write_text((ROOT / told).read_text())
    if program == "hmz-daemon":
        _coganchors(tmp_path)
        _connector(tmp_path)
    (scripts / "release-build.sh").symlink_to(SCRIPTS / "release-build.sh")
    for tool, does in (
        (
            tools / "cargo",
            f"""echo "strip=$CARGO_PROFILE_RELEASE_STRIP cargo $*" >> did
mkdir -p "target/$TARGET/release"
echo it > "target/$TARGET/release/{program}\"""",
        ),
        (
            scripts / "static-program.sh",
            f'echo "checked $*" >> did; [ -z "$(ls temp)" ] && {str(passes).lower()}',
        ),
    ):
        tool.write_text(f"#!/bin/sh\n{does}\n")
        tool.chmod(0o755)
    ran = subprocess.run(
        ["bash", "-e", "-c", _runs(job, "Build")],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{tools}:{os.environ['PATH']}",
            "RUNNER_OS": "Linux",
            "RUNNER_TEMP": str(kept),
            "VERSION": VERSION,
            "TARGET": "x86_64-unknown-linux-musl",
            "PLATFORM": "linux-x86_64",
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    target = "x86_64-unknown-linux-musl"
    assert (tmp_path / "did").read_text().splitlines() == [
        f"strip=none cargo zigbuild --locked --release -p {program} --target {target}",
        f"checked target/{target}/release/{program}",
    ]
    assert (ran.returncode == 0) == passes, ran.stderr
    for told in (tmp_path / manifest, tmp_path / "Cargo.lock"):
        assert f'name = "{program}"\nversion = "{VERSION}"\n' in told.read_text()
    held = {one.relative_to(kept).as_posix() for one in kept.rglob("*.*")}
    held |= {one.relative_to(kept).as_posix() for one in kept.rglob("coganchor/*/*")}
    tarball = f"{job}-dist/{program}-{VERSION}-linux-x86_64.tar.gz"
    if program == "coganchor":
        assert held == ({"coganchor/linux-x86_64/coganchor"} if passes else set())
    else:
        assert held == ({tarball} if passes else set())
    if program == "hmz-daemon" and passes:
        with tarfile.open(kept / tarball) as read:
            packed = {
                one.name: (one.mode, cast("io.BytesIO", read.extractfile(one)).read())
                for one in read
            }
        # Nothing else: a `coganchor` beside `hmz-daemon` would be taken for this machine's,
        # and leave it none to put on a machine of another platform.
        assert packed == {
            "hmz-daemon": (0o755, b"it\n"),
            "hmz-connector": (0o755, b"the connector"),
            **{
                f"bin/{platform}/coganchor": (0o755, platform.encode())
                for platform in UNIX
            },
        }


def _coganchors(at: Path, platforms: Iterable[str] = UNIX) -> None:
    """The builds of `coganchor` as the `daemon` job downloads them, which keeps no mode."""
    for platform in platforms:
        built = at / "coganchors" / platform / "coganchor"
        built.parent.mkdir(parents=True)
        built.write_text(platform)
        built.chmod(0o644)


def _connector(at: Path, platform: str = "linux-x86_64") -> None:
    """The tarball of `hmz-connector` for a platform, as the `daemon` job downloads it."""
    (at / "connectors").mkdir()
    name = f"hmz-connector-{VERSION}-{platform}.tar.gz"
    with tarfile.open(at / "connectors" / name, "w:gz") as packs:
        member = tarfile.TarInfo("hmz-connector")
        member.size, member.mode = len(b"the connector"), 0o755
        packs.addfile(member, io.BytesIO(b"the connector"))


def test_the_daemon_is_packed_with_what_the_other_jobs_built() -> None:
    """Each `coganchor`, and the `hmz-connector` of its platform."""
    assert {"coganchor", "connector"} <= _needs("daemon")
    coganchors, connector = (
        one["with"]
        for one in _jobs()["daemon"]["steps"]
        if "download-artifact" in one.get("uses", "")
    )
    assert coganchors["pattern"] == "coganchor-*"
    assert coganchors["merge-multiple"] is True
    assert coganchors["path"] == "coganchors/"
    (kept,) = (
        one["with"]
        for one in _jobs()["connector"]["steps"]
        if "upload-artifact" in one.get("uses", "")
    )
    assert connector == {"name": kept["name"], "path": "connectors/"}


#: What `nm` says of a program's allocator: musl's own, the one Zig puts in its place from 0.16
#: on, and nothing where the program was stripped already.
MUSL = "0000 t __libc_malloc_impl\n0000 t __malloc_alloc_meta\n0000 T malloc"
ZIG = "0000 t heap.SmpAllocator.alloc\n0000 b heap.SmpAllocator.global\n0000 t malloc"


@pytest.mark.skipif(
    sys.platform != "linux", reason="the script is of the programs for Linux"
)
@pytest.mark.parametrize(
    ("linked", "symbols", "passes"),
    [
        ("static-pie linked", MUSL, True),
        ("statically linked", MUSL, True),
        ("dynamically linked", MUSL, False),
        ("statically linked", ZIG, False),
        ("statically linked", "", False),
    ],
)
def test_a_linux_program_is_static_and_has_musl_s_allocator(
    tmp_path: Path, linked: str, symbols: str, passes: bool
) -> None:
    tools, sysroot = tmp_path / "bin", tmp_path / "rust"
    strips = sysroot / "lib/rustlib/here/bin/rust-objcopy"
    for tool, does in (
        (tools / "file", f"echo 'program: ELF 64-bit LSB executable, {linked}'"),
        (tools / "nm", f"echo '{symbols}'"),
        (
            tools / "rustc",
            f"[ $1 = -vV ] && echo 'host: here' || echo '{sysroot}'",
        ),
        (strips, 'echo "$@" > "$2".stripped'),
    ):
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text(f"#!/bin/sh\n{does}\n")
        tool.chmod(0o755)
    program = tmp_path / "program"
    ran = subprocess.run(
        [ROOT / ".github/scripts/static-program.sh", program],
        env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (ran.returncode == 0) == passes, ran.stderr
    assert (tmp_path / "program.stripped").exists() == passes


def test_the_programs_attested_are_the_ones_the_guide_says() -> None:
    guide = " ".join((ROOT / "docs/maintainer/releasing.md").read_text().split())
    (said,) = re.findall(
        r"((?:`[\w-]+`(?:, | and )?)+)(?:, each for [^;`]*,)? attested;", guide
    )
    programs = {
        "coganchor": "coganchor",
        "connector": "hmz-connector",
        "daemon": "hmz-daemon",
    }
    attested = {
        program
        for job, program in programs.items()
        if any(
            "attest-build-provenance" in step.get("uses", "")
            for step in _jobs()[job]["steps"]
        )
    }
    assert set(re.findall(r"`([\w-]+)`", said)) == attested


def _states(archives: Mapping[str, bytes], version: str = VERSION) -> str:
    """What `programs.json` is to say of these archives of `hmz-daemon`, by platform."""
    return json.dumps(
        {
            "version": version,
            "sha256": {
                platform: hashlib.sha256(held).hexdigest()
                for platform, held in archives.items()
            },
        }
    )


#: Where `hmz-sdk` says which programs are its release's, in its wheel.
PROGRAMS = "hmz/sdk/programs.json"


class _Directory(tarfile.TarInfo):
    """A directory as uv writes one, whose name ends in no `/`, and which `tar -t` lists so."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.type, self.mode = tarfile.DIRTYPE, 0o755

    def get_info(self) -> Mapping[str, str | int | bytes | Mapping[str, str]]:
        return {**super().get_info(), "name": self.name}


def _distributions(
    at: Path, names: Iterable[str], held: Mapping[str, Mapping[str, str]]
) -> None:
    """Writes these wheels and sdists, each with a module, and with what is `held` by its name."""
    at.mkdir()
    for name in names:
        files = {"hmz/a_module.py": "", **held.get(name, {})}
        if name.endswith(".whl"):
            with zipfile.ZipFile(at / name, "w") as wheel:
                for path, text in files.items():
                    wheel.writestr(path, text)
            continue
        with tarfile.open(at / name, "w:gz") as sdist:
            sdist.addfile(
                _Directory(f"{name.removesuffix('.tar.gz')}/src/hmz/drivers/coganchor")
            )
            for path, text in files.items():
                member = tarfile.TarInfo(f"{name.removesuffix('.tar.gz')}/src/{path}")
                member.size = len(text.encode())
                sdist.addfile(member, io.BytesIO(text.encode()))


SDK = f"hmz_sdk-{PEP440}-py3-none-any.whl"

#: What stands for each archive of `hmz-daemon` in these tests.
PACKED = {platform: name.encode() for platform, name in ARCHIVES.items()}


def _with_jq(first: str = "") -> str:
    """The `PATH` of a step that runs `jq`, with `first` before all else on it."""
    assert JQ is not None
    return f"{first}:{os.environ['PATH']}:{Path(JQ).parent}".removeprefix(":")


@stating
@pytest.mark.parametrize(
    ("job", "step"),
    [
        ("desktop", "Build the disk image and the update"),
        ("desktop-windows", "Build the installer and the update"),
    ],
)
def test_the_desktop_app_is_built_with_what_hmz_sdk_states(
    tmp_path: Path, job: str, step: str
) -> None:
    """REQ-DESKTOP-004: by that alone it knows an archive for its release's."""
    assert "daemon" in _needs(job)
    (kept,) = (
        one["with"]
        for one in _jobs()["build"]["steps"]
        if one.get("with", {}).get("name") == "programs"
    )
    assert kept["path"] == f"packages/hmz-sdk-python/src/{PROGRAMS}"
    steps = _jobs()[job]["steps"]
    (at,) = (
        n
        for n, one in enumerate(steps)
        if one.get("with", {}).get("name") == "programs"
    )
    # Nothing clears it away between that and the build.
    assert [one.get("name") for one in steps[at + 1 :]].index(step) == 0
    assert Path(kept["path"]).parent == Path(steps[at]["with"]["path"])

    # Where it is not that of the release, nothing is built, which `pnpm` would be run for.
    app, stated = tmp_path / "packages/hmz-desktop", tmp_path / kept["path"]
    app.mkdir(parents=True)
    stated.parent.mkdir(parents=True)
    (tmp_path / ".github").symlink_to(ROOT / ".github")
    tools = tmp_path / "bin"
    tools.mkdir()
    for tool, does in (("pnpm", "echo pnpm was run; exit 9"), ("cygpath", 'echo "$2"')):
        (tools / tool).write_text(f"#!/bin/sh\n{does}\n")
        (tools / tool).chmod(0o755)

    def built() -> bool:
        ran = subprocess.run(
            ["bash", "-e", "-c", _runs(job, step)],
            cwd=app,
            env={
                **os.environ,
                "PATH": _with_jq(str(tools)),
                "TAG": f"v{VERSION}",
                "RUNNER_TEMP": str(tmp_path),
                **{name: "" for name in steps[at + 1]["env"] if name != "TAG"},
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert ran.returncode != 0
        said = "does not state the programs of" in ran.stdout
        assert said != ("pnpm was run" in ran.stdout), ran.stdout + ran.stderr
        return not said

    assert not built()
    stated.write_text(_states(PACKED, "1.2.0-beta.2"))
    assert not built()
    stated.write_text(_states({"linux-x86_64": b""}))
    assert not built()
    stated.write_text(_states(PACKED))
    assert built()


@stating
class TestThePrograms:
    """`hmz-sdk` states the programs of its release, and no package carries one."""

    def _run(self, at: Path, step: str) -> subprocess.CompletedProcess[str]:
        if not (at / "daemons").exists():
            (at / "daemons").mkdir()
            for platform, name in ARCHIVES.items():
                (at / "daemons" / name).write_bytes(PACKED[platform])
        return subprocess.run(
            ["bash", "-e", "-c", _runs("build", step)],
            cwd=at,
            env={
                **os.environ,
                "PATH": _with_jq(str(at / "bin")),
                "VERSION": VERSION,
                "PEP440": PEP440,
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def _builds(self, at: Path) -> subprocess.CompletedProcess[str]:
        """The step that builds, with a `uv` that writes down what `hmz-sdk` states as it does."""
        (at / ".github").symlink_to(ROOT / ".github")
        for one in (ROOT / "packages").glob("*/pyproject.toml"):
            package = at / one.parent.relative_to(ROOT)
            package.mkdir(parents=True)
            (package / one.name).write_text(one.read_text())
        (at / "packages/hmz-sdk-python/src/hmz/sdk").mkdir(parents=True)
        (at / "bin").mkdir()
        (at / "bin/uv").write_text(
            '#!/bin/sh\ncat "packages/hmz-sdk-python/src/$STATED" >>"built-$3" || exit 1\n'
            'echo "$@" >>built\n'.replace("$STATED", PROGRAMS)
        )
        (at / "bin/uv").chmod(0o755)
        return self._run(at, "Build the wheels and the sdists")

    def test_hmz_sdk_is_built_with_the_sha256_of_each_archive(
        self, tmp_path: Path
    ) -> None:
        done = self._builds(tmp_path)
        assert done.returncode == 0, done.stdout + done.stderr
        stated = json.loads((tmp_path / "built-hmz-sdk").read_text())
        assert stated == json.loads(_states(PACKED))
        built = {
            line.split()[2] for line in (tmp_path / "built").read_text().splitlines()
        }
        assert built == PACKAGES

    @pytest.mark.parametrize("missing", UNIX)
    def test_nothing_is_built_without_an_archive_of_every_platform(
        self, tmp_path: Path, missing: str
    ) -> None:
        (tmp_path / "daemons").mkdir()
        for platform, name in ARCHIVES.items():
            if platform != missing:
                (tmp_path / "daemons" / name).write_bytes(PACKED[platform])
        assert self._builds(tmp_path).returncode != 0
        assert not (tmp_path / "built").exists()

    def test_a_checkout_states_no_programs_and_git_keeps_none(self) -> None:
        stated = f"packages/hmz-sdk-python/src/{PROGRAMS}"
        assert not (ROOT / stated).exists()
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", stated],
            cwd=ROOT,
            timeout=30,
            check=False,
        )
        assert ignored.returncode == 0

    def _looks(
        self, at: Path, held: Mapping[str, Mapping[str, str]]
    ) -> subprocess.CompletedProcess[str]:
        (at / ".github").symlink_to(ROOT / ".github")
        _distributions(at / "dist", DISTRIBUTIONS, held)
        return self._run(
            at, "The programs are stated by hmz-sdk, and are in no package"
        )

    def test_the_wheel_of_hmz_sdk_alone_states_them(self, tmp_path: Path) -> None:
        sdist = f"hmz_sdk-{PEP440}.tar.gz"
        states = {PROGRAMS: _states(PACKED)}
        done = self._looks(tmp_path, {SDK: states, sdist: states})
        assert done.returncode == 0, done.stdout + done.stderr

    @pytest.mark.parametrize(
        "held",
        [
            {},
            {SDK: {PROGRAMS: _states({**PACKED, "linux-x86_64": b"another"})}},
            {SDK: {PROGRAMS: _states(PACKED, version=PEP440)}},
            {
                SDK: {PROGRAMS: _states(PACKED)},
                f"hmz-{PEP440}-py3-none-any.whl": {PROGRAMS: _states(PACKED)},
            },
            *(
                {SDK: {PROGRAMS: _states(PACKED)}, package: {program: "a program"}}
                for package in (
                    f"hmz_flowrt-{PEP440}-py3-none-any.whl",
                    f"hmz_flowrt-{PEP440}.tar.gz",
                )
                for program in (
                    "hmz/bin/linux-x86_64/coganchor",
                    "hmz/hmz-daemon",
                )
            ),
        ],
        ids=[
            "not stated",
            "of another archive",
            "of another version",
            "stated twice",
            "coganchor in a wheel",
            "hmz-daemon in a wheel",
            "coganchor in an sdist",
            "hmz-daemon in an sdist",
        ],
    )
    def test_anything_else_is_refused(
        self, tmp_path: Path, held: dict[str, dict[str, str]]
    ) -> None:
        done = self._looks(tmp_path, held)
        assert done.returncode == 1
        assert "::error::" in done.stdout


def _checked(
    tmp_path: Path, dist: set[str], assets: set[str], changed: str = ""
) -> subprocess.CompletedProcess[str]:
    """The step that checks a release's files, run where these are the ones built.

    `changed` is an archive that is another than the one `hmz-sdk` states.
    """
    _distributions(tmp_path / "dist", dist, {SDK: {PROGRAMS: _states(PACKED)}})
    (tmp_path / "release").mkdir()
    for name in assets:
        (tmp_path / "release" / name).write_text(name + "!" * (name == changed))
    (tmp_path / ".github").symlink_to(ROOT / ".github")
    return subprocess.run(
        ["bash", "-e", "-c", _runs("assemble", "The release's files")],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": _with_jq(),
            "VERSION": VERSION,
            "PEP440": PEP440,
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@stating
class TestTheFilesOfARelease:
    def test_all_of_them_pass_and_are_listed_by_what_they_hold(
        self, tmp_path: Path
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS, ASSETS)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        for listed, names in (("dist", DISTRIBUTIONS), ("release", ASSETS)):
            lines = (tmp_path / f"{listed}.sha256").read_text().splitlines()
            assert {line.split("  ")[1] for line in lines} == names

    @pytest.mark.parametrize("missing", sorted(DISTRIBUTIONS))
    def test_a_release_without_a_distribution_is_refused(
        self, tmp_path: Path, missing: str
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS - {missing}, ASSETS)
        assert checked.returncode == 1
        assert "::error::The Python distributions are not exactly" in checked.stdout

    @pytest.mark.parametrize("package", ["hmz_daemon", "hmz_drivers"])
    def test_a_wheel_of_anything_else_is_refused(
        self, tmp_path: Path, package: str
    ) -> None:
        wheel = f"{package}-{PEP440}-py3-none-any.whl"
        assert _checked(tmp_path, DISTRIBUTIONS | {wheel}, ASSETS).returncode == 1

    @pytest.mark.parametrize("missing", sorted(ASSETS))
    def test_a_release_without_one_of_its_files_is_refused(
        self, tmp_path: Path, missing: str
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS, ASSETS - {missing})
        assert checked.returncode == 1
        assert "::error::The apps are not exactly" in checked.stdout

    def test_a_coganchor_of_its_own_is_refused(self, tmp_path: Path) -> None:
        """Each is in the archive of `hmz-daemon`, for every platform."""
        extra = f"coganchor-{VERSION}-linux-x86_64.tar.gz"
        assert _checked(tmp_path, DISTRIBUTIONS, ASSETS | {extra}).returncode == 1

    @pytest.mark.parametrize("platform", UNIX)
    def test_an_archive_hmz_would_refuse_is_in_no_release(
        self, tmp_path: Path, platform: str
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS, ASSETS, changed=ARCHIVES[platform])
        assert checked.returncode == 1
        assert "::error::hmz-sdk does not state" in checked.stdout


@pytest.mark.skipif(
    sys.platform != "linux", reason="the steps run on Linux, with GNU's tools"
)
class TestAnUpload:
    def _run(
        self,
        tmp_path: Path,
        step: str,
        upload: dict[str, str],
        held: set[str],
        foreign: str = "",
        published: str = "assembled/release.sha256",
    ) -> subprocess.CompletedProcess[str]:
        """A step of an upload, run where PyPI holds these files, and one of another run.

        GitHub's release holds what `published` lists, or there is none where that is no file.
        """
        for name in ("dist", "assembled", "pypi", ".github/scripts"):
            (tmp_path / name).mkdir(parents=True, exist_ok=True)
        for name in DISTRIBUTIONS:
            (tmp_path / "dist" / name).write_text(name)
        listed = {
            name: f"{hashlib.sha256(name.encode()).hexdigest()}  {name}\n"
            for name in DISTRIBUTIONS
        }
        (tmp_path / "assembled/dist.sha256").write_text(
            "".join(listed[name] for name in sorted(DISTRIBUTIONS))
        )
        (tmp_path / "assembled/release.sha256").write_text(
            "".join(f"{'1' * 64}  {name}\n" for name in sorted(ASSETS))
        )
        for package in PACKAGES:
            stem = package.replace("-", "_") + "-"
            (tmp_path / "pypi" / package).write_text(
                "".join(listed[name] for name in sorted(held) if name.startswith(stem))
                + (f"{'0' * 64}  {stem}{PEP440}.tar.gz\n" * (package == foreign))
            )
        does = tmp_path / ".github/scripts/release-publish.sh"
        if not does.exists():
            does.symlink_to(SCRIPTS / does.name)
        asked = tmp_path / ".github/scripts/release-line.sh"
        asked.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            f"packages) echo {' '.join(sorted(PACKAGES))};;\n"
            'pypi) cat "pypi/$3";;\n'
            "*) exit 2;;\n"
            "esac\n"
        )
        asked.chmod(0o755)
        sleep = tmp_path / "bin/sleep"
        sleep.parent.mkdir(exist_ok=True)
        sleep.write_text("#!/bin/sh\n")
        sleep.chmod(0o755)
        github = tmp_path / "bin/gh"
        github.write_text(
            "#!/bin/sh\n"
            f'[ "$2" = repos/humanfia/humanize/releases/tags/v{VERSION} ] || exit 2\n'
            'cat "$PUBLISHED" && exit 0\n'
            "echo 'gh: Not Found (HTTP 404)' >&2; exit 1\n"
        )
        github.chmod(0o755)
        return subprocess.run(
            ["bash", "-e", "-c", _runs("publish-flowrt", step)],
            cwd=tmp_path,
            env={
                **os.environ,
                "PATH": f"{sleep.parent}:{os.environ['PATH']}",
                "VERSION": VERSION,
                "PACKAGE": upload["package"],
                "AFTER": upload["after"],
                "GITHUB_REPOSITORY": "humanfia/humanize",
                "PUBLISHED": published,
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    @staticmethod
    def _files(packages: str) -> set[str]:
        stems = tuple(f"{one.replace('-', '_')}-" for one in packages.split())
        return {name for name in DISTRIBUTIONS if name.startswith(stems)}

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["package"])
    def test_it_holds_the_files_of_its_packages_and_no_others(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        done = self._run(tmp_path, "The files of this upload", upload, set())
        assert done.returncode == 0, done.stdout + done.stderr
        sent = {one.name for one in (tmp_path / "upload").iterdir()}
        assert sent == self._files(upload["package"])

    def test_none_starts_where_pypi_holds_a_file_of_another_run(
        self, tmp_path: Path
    ) -> None:
        step, upload = "What PyPI holds already", _uploads()[0]
        done = self._run(tmp_path, step, upload, DISTRIBUTIONS)
        assert done.returncode == 0, done.stdout + done.stderr
        for package in sorted(PACKAGES):
            done = self._run(tmp_path, step, upload, set(), foreign=package)
            assert done.returncode == 1, package
            assert "that this run did not build" in done.stdout

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["package"])
    def test_it_starts_only_where_pypi_holds_all_that_goes_before(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        step, before = "What this package needs is there", self._files(upload["after"])
        done = self._run(tmp_path, step, upload, before)
        assert done.returncode == 0, done.stdout + done.stderr
        for missing in sorted(before):
            done = self._run(tmp_path, step, upload, before - {missing})
            assert done.returncode == 1, missing
            assert "::error::" in done.stdout

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["package"])
    def test_what_fetches_from_the_release_starts_only_once_it_is_published(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        step, before = "What this package needs is there", self._files(upload["after"])
        waits = upload["package"] != "hmz-flowrt"
        cut = tmp_path / "cut.sha256"
        cut.write_text(f"{'1' * 64}  {min(ASSETS)}\n")
        # None that is published, as for a draft; and one with other files than this run's.
        for there in ("none", str(cut)):
            done = self._run(tmp_path, step, upload, before, published=there)
            assert (done.returncode == 1) is waits, done.stdout + done.stderr
            assert ("is not published with this run's files" in done.stdout) is waits

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["package"])
    def test_it_ends_only_when_pypi_holds_all_its_files(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        step, own = "PyPI holds this run's files", self._files(upload["package"])
        done = self._run(tmp_path, step, upload, own)
        assert done.returncode == 0, done.stdout + done.stderr
        done = self._run(tmp_path, step, upload, own - {min(own)})
        assert done.returncode == 1

    def test_it_asks_again_where_pypi_does_not_say(self, tmp_path: Path) -> None:
        """Its last lookup too, whose failure alone the shell would end the step for."""
        step, upload = "PyPI holds this run's files", _uploads()[0]
        own = self._files(upload["package"])
        assert self._run(tmp_path, step, upload, own).returncode == 0
        asked = tmp_path / ".github/scripts/release-line.sh"
        asked.write_text(
            "#!/bin/sh\n"
            '[ -e "asked.$3" ] || { : > "asked.$3"; echo "::error::unsaid"; exit 1; }\n'
            'cat "pypi/$3"\n'
        )
        done = subprocess.run(
            ["bash", "-e", "-c", _runs("publish-flowrt", step)],
            cwd=tmp_path,
            env={
                **os.environ,
                "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
                "VERSION": VERSION,
                "PACKAGE": upload["package"],
            },
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert "Attempt 1:" in done.stdout
        assert "Attempt 2:" not in done.stdout


def test_a_job_that_runs_a_script_of_the_repository_has_it() -> None:
    """At the commit released, before anything else is there for a checkout to clear away."""
    for name, job in _jobs().items():
        steps = job.get("steps", [])
        if not any(".github/scripts/" in step.get("run", "") for step in steps):
            continue
        uses = [step.get("uses", "").split("@")[0] for step in steps]
        at = uses.index("actions/checkout")
        assert "actions/download-artifact" not in uses[:at], name
        assert not any("run" in step for step in steps[:at]), name
        assert "ref" not in steps[at]["with"], name


def test_a_release_is_asked_for_by_its_line_and_its_stage() -> None:
    # `on` is a boolean to YAML 1.1.
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())
    asked = workflow[True]["workflow_dispatch"]["inputs"]

    assert set(asked) == {"version", "stage"}
    assert all(one["required"] for one in asked.values())
    assert asked["stage"]["type"] == "choice"
    assert asked["stage"]["options"] == ["alpha", "beta", "release"]


def test_a_run_that_sends_a_release_on_builds_nothing() -> None:
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]
    goes = {"plan", "send"}

    assert jobs["send"]["needs"] == "plan"
    assert jobs["send"]["if"] == "needs.plan.outputs.branch != ''"
    assert jobs["suite"]["if"] == "needs.plan.outputs.version != ''"
    # A job goes on only where all it needs has: none says otherwise, and each needs `suite`.
    for name in jobs.keys() - goes - {"suite"}:
        assert "if" not in jobs[name], name
        reached, asked = set[str](), [name]
        while asked:
            needs = jobs[asked.pop()].get("needs", [])
            fresh = {needs} if isinstance(needs, str) else set(needs)
            asked += fresh - reached
            reached |= fresh
        assert "suite" in reached, name
        assert "send" not in reached, name


def test_the_checks_of_a_release_and_of_its_branch_cancel_neither() -> None:
    """An alpha goes from `main`, which every night is checked on as well."""
    workflow = yaml.safe_load((ROOT / ".github/workflows/full-check.yml").read_text())

    assert "github.workflow }}" in workflow["concurrency"]["group"]
