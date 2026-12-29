"""The files a release is, as `.github/workflows/publish.yml` builds, checks and publishes them.

The workflow names the Python packages in each step that handles them, and refuses a run whose
files are not the ones a release has. Those names are held here to `packages/`, so that a package
added is one released, and the step that checks the files is run on files made up.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

SCRIPTS = ROOT / ".github/scripts"

_PROJECTS = [
    tomllib.loads(one.read_text())["project"]
    for one in (ROOT / "packages").glob("*/pyproject.toml")
]

#: Every distribution of the repository, as PyPI names it, and those of them it depends on.
NEEDS: dict[str, set[str]] = {
    project["name"]: {
        need
        for line in project.get("dependencies", [])
        if (need := re.split(r"[^\w-]", line)[0]).startswith("hmz")
    }
    for project in _PROJECTS
}

PACKAGES = set(NEEDS)

VERSION, PEP440 = "1.2.0-beta.3", "1.2.0b3"

UNIX = ("linux-x86_64", "linux-aarch64", "darwin-x86_64", "darwin-aarch64")

#: What `packages/hmz-daemon/scripts/daemon_wheel.py` names the wheels of the programs the `daemon`
#: job builds.
DAEMONS = {
    f"hmz_daemon-{PEP440}-py3-none-{platform}.whl"
    for platform in (
        "manylinux_2_17_x86_64.manylinux2014_x86_64.musllinux_1_1_x86_64",
        "manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64",
        "macosx_11_0_x86_64",
        "macosx_11_0_arm64",
    )
}

DISTRIBUTIONS = DAEMONS | {
    f"{package.replace('-', '_')}-{PEP440}{suffix}"
    for package in PACKAGES - {"hmz-daemon"}
    for suffix in ("-py3-none-any.whl", ".tar.gz")
}

ASSETS = {
    f"humanize-{VERSION}-macos-universal.dmg",
    f"humanize-{VERSION}-windows-x64-setup.exe",
    *(
        f"{program}-{VERSION}-{platform}.tar.gz"
        for program in ("hmz-connector", "hmz-daemon")
        for platform in UNIX
    ),
}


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


def _uploads() -> list[dict[str, str]]:
    """The uploads to PyPI, in their order."""
    return cast(
        "list[dict[str, str]]", _jobs()["publish"]["strategy"]["matrix"]["include"]
    )


def test_every_package_is_uploaded_once_and_after_what_it_depends_on() -> None:
    strategy = _jobs()["publish"]["strategy"]
    assert (strategy["max-parallel"], strategy["fail-fast"]) == (1, True)
    there: list[str] = []
    for upload in _uploads():
        # What an upload waits for is all that went before it.
        assert sorted(upload["after"].split()) == sorted(there)
        packages = upload["packages"].split()
        for package in packages:
            assert NEEDS[package] <= set(there), package
        there += packages
    assert sorted(there) == sorted(PACKAGES)
    assert _uploads()[-1]["packages"] == "hmz"


def test_every_package_is_built_and_pinned_to_the_release() -> None:
    script = _whole(_runs("build", "Build the wheels and the sdists"))
    # The daemon's wheels are of programs already built, and no sdist could hold one.
    assert _named(script) == PACKAGES - {"hmz-daemon"}
    assert "packages/hmz-daemon/scripts/daemon_wheel.py" in script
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
    if program == "coganchor":
        assert held == ({"coganchor/linux-x86_64/coganchor"} if passes else set())
    else:
        tarball = f"{job}-dist/{program}-{VERSION}-linux-x86_64.tar.gz"
        assert held == ({tarball} if passes else set())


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


def _checked(
    tmp_path: Path, dist: set[str], assets: set[str]
) -> subprocess.CompletedProcess[str]:
    """The step that checks a release's files, run where these are the ones built."""
    for kind, names in (("dist", dist), ("release", assets)):
        (tmp_path / kind).mkdir()
        for name in names:
            (tmp_path / kind / name).write_text(name)
    (tmp_path / ".github").symlink_to(ROOT / ".github")
    return subprocess.run(
        ["bash", "-e", "-c", _runs("assemble", "The release's files")],
        cwd=tmp_path,
        env={**os.environ, "VERSION": VERSION, "PEP440": PEP440},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.skipif(
    sys.platform != "linux", reason="the step runs on Linux, with GNU's tools"
)
class TestTheFilesOfARelease:
    def test_all_of_them_pass_and_are_listed_by_what_they_hold(
        self, tmp_path: Path
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS, ASSETS)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        listed = (tmp_path / "dist.sha256").read_text().splitlines()
        assert {line.split("  ")[1] for line in listed} == DISTRIBUTIONS

    @pytest.mark.parametrize("missing", sorted(DAEMONS))
    def test_a_release_without_a_daemon_for_a_platform_is_refused(
        self, tmp_path: Path, missing: str
    ) -> None:
        checked = _checked(tmp_path, DISTRIBUTIONS - {missing}, ASSETS)
        assert checked.returncode == 1
        assert "::error::The Python distributions are not exactly" in checked.stdout

    def test_a_daemon_with_no_program_in_it_is_refused(self, tmp_path: Path) -> None:
        empty = f"hmz_daemon-{PEP440}-py3-none-any.whl"
        assert _checked(tmp_path, DISTRIBUTIONS | {empty}, ASSETS).returncode == 1

    def test_a_release_without_a_program_s_tarball_is_refused(
        self, tmp_path: Path
    ) -> None:
        missing = f"hmz-daemon-{VERSION}-linux-aarch64.tar.gz"
        assert _checked(tmp_path, DISTRIBUTIONS, ASSETS - {missing}).returncode == 1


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
    ) -> subprocess.CompletedProcess[str]:
        """A step of an upload, run where PyPI holds these files, and one of another run."""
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
            'branch) echo "$BRANCH";;\n'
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
        return subprocess.run(
            ["bash", "-e", "-c", _runs("publish", step)],
            cwd=tmp_path,
            env={
                **os.environ,
                "PATH": f"{sleep.parent}:{os.environ['PATH']}",
                "VERSION": VERSION,
                "BRANCH": "release/1.2",
                "PACKAGES": upload["packages"],
                "AFTER": upload["after"],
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

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["packages"])
    def test_it_holds_the_files_of_its_packages_and_no_others(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        done = self._run(tmp_path, "The files of this upload", upload, set())
        assert done.returncode == 0, done.stdout + done.stderr
        sent = {one.name for one in (tmp_path / "upload").iterdir()}
        assert sent == self._files(upload["packages"])

    def test_none_starts_where_pypi_holds_a_file_of_another_run(
        self, tmp_path: Path
    ) -> None:
        step, upload = "The branch still, and what PyPI holds already", _uploads()[0]
        done = self._run(tmp_path, step, upload, DISTRIBUTIONS)
        assert done.returncode == 0, done.stdout + done.stderr
        for package in sorted(PACKAGES):
            done = self._run(tmp_path, step, upload, set(), foreign=package)
            assert done.returncode == 1, package
            assert "that this run did not build" in done.stdout

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["packages"])
    def test_it_starts_only_where_pypi_holds_all_that_goes_before(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        step, before = "What these packages need is there", self._files(upload["after"])
        done = self._run(tmp_path, step, upload, before)
        assert done.returncode == 0, done.stdout + done.stderr
        for missing in sorted(before):
            done = self._run(tmp_path, step, upload, before - {missing})
            assert done.returncode == 1, missing
            assert "::error::" in done.stdout

    @pytest.mark.parametrize("upload", _uploads(), ids=lambda one: one["packages"])
    def test_it_ends_only_when_pypi_holds_all_its_files(
        self, tmp_path: Path, upload: dict[str, str]
    ) -> None:
        step, own = "PyPI holds this run's files", self._files(upload["packages"])
        done = self._run(tmp_path, step, upload, own)
        assert done.returncode == 0, done.stdout + done.stderr
        done = self._run(tmp_path, step, upload, own - {min(own)})
        assert done.returncode == 1

    def test_it_asks_again_where_pypi_does_not_say(self, tmp_path: Path) -> None:
        """Its last lookup too, whose failure alone the shell would end the step for."""
        step, upload = "PyPI holds this run's files", _uploads()[0]
        own = self._files(upload["packages"])
        assert self._run(tmp_path, step, upload, own).returncode == 0
        asked = tmp_path / ".github/scripts/release-line.sh"
        asked.write_text(
            "#!/bin/sh\n"
            '[ -e "asked.$3" ] || { : > "asked.$3"; echo "::error::unsaid"; exit 1; }\n'
            'cat "pypi/$3"\n'
        )
        done = subprocess.run(
            ["bash", "-e", "-c", _runs("publish", step)],
            cwd=tmp_path,
            env={
                **os.environ,
                "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
                "VERSION": VERSION,
                "PACKAGES": upload["packages"],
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
