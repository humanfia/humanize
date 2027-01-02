"""The two worked examples of `docs/builder/env-drivers.md`, installed and run for real.

Each driver under `e2e/envdrivers/` is installed with `hmz driver env install` as a user would,
and a flow of the test's own -- an environment role and, for `dexec`, a pool role -- is run on
it with `hmz run`: a command, a file written and read back, a scratch directory, and two
acquires at once. No agent runs, so nothing is paid for.

- `dexec` brings a container up on docker and is reached through `docker exec -i`, an
  `exec://` prefix. It skips without a docker daemon holding `python:3.12-slim`, or without a
  `coganchor` built for that daemon's Linux (`target/<arch>-unknown-linux-musl/`).
- `skybox` is the `CanExec` example, reached through hmz's bridge over a stand-in SDK that runs
  on this machine; it needs nothing but this checkout.

The guide prints each example's `hmz.toml` and module whole, and the last test holds it to
the files here.

Run it by naming it: `uv run pytest tests/e2e/test_env_drivers.py`.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from hmz.sdk import Hmz
from tests.e2e.doubles_machines import answers
from tests.support.cogs import found, named
from tests.support.homes import setting

pytestmark = pytest.mark.timeout(900)

#: The examples, as the guide prints them.
DRIVERS = Path(__file__).parent / "envdrivers"

#: What the containers start from.
IMAGE = "python:3.12-slim"

#: The flow every test runs: one environment role, and a pool whose environments are on
#: `dexec`. What it returns is what it found, one line each.
FLOW = '''
import asyncio

from hmz.flows import (
    DriverEnv,
    DriverEnvPool,
    CPUEnvMixin,
    ComputeEnvPoolMixin,
    Env,
    FilesEnvMixin,
    ScratchDirEnvMixin,
    ShellEnvMixin,
    flow,
)


class Box(Env, ShellEnvMixin, FilesEnvMixin, ScratchDirEnvMixin):
    """Wherever `-e box=` says."""


class Cell(DriverEnv, CPUEnvMixin):
    """A container of dexec's, and only of dexec's."""

    driver = "dexec"
    cpu_count = 1


class Cells(DriverEnvPool[Cell], ComputeEnvPoolMixin):
    max_cpu_count = 1
    total_cpu_count = 2


async def probed(env) -> list[str]:
    _, kernel, _ = await env.exec(["uname", "-s"], check=True)
    await env.write("note.txt", b"written there")
    said = (await env.read("note.txt")).decode()
    return [kernel.strip(), said]


@flow
async def probe(task: str, box: Box) -> str:
    """Probe the environment."""
    seen = await probed(box)
    _, home, _ = await box.exec(["pwd"], check=True)
    async with box.derive_scratch("s") as scratch:
        _, where, _ = await scratch.exec(["pwd"], check=True)
        seen.append("scratch " + ("apart" if where != home else "the workdir itself"))
    _, name, _ = await box.exec(["uname", "-n"], check=True)
    seen.append(name.strip())
    return "\\n".join(seen)


@flow
async def pooled(task: str, cells: Cells) -> str:
    """Two containers of the pool at once."""

    async def one() -> str:
        async with cells.acquire() as cell:
            _, name, _ = await cell.exec(["hostname"], check=True)
            return name.strip()

    return "\\n".join(await asyncio.gather(one(), one()))
'''

MANIFEST = """\
format = "0"
type = "flow"
id = "probe"
name = "Probe"

[entries.probe]
function = "__init__:probe"

[entries.pooled]
function = "__init__:pooled"
"""


@pytest.fixture(autouse=True)
def _loops_installed() -> None:
    """Overrides the suite's: no loop is run here, so none is fetched."""


@pytest.fixture
def here(tmp_path: Path) -> Hmz:
    """Humanize, with both examples installed for this user, as `hmz driver env install` does."""
    hmz = Hmz(tmp_path / "ws")
    flow = tmp_path / "ws" / ".hmz" / "flows" / "probe"
    flow.mkdir(parents=True)
    (flow / "__init__.py").write_text(FLOW)
    (flow / "hmz.toml").write_text(MANIFEST)
    for one in ("dexec", "skybox"):
        hmz.env_drivers.install(str(DRIVERS / one))
    return hmz


def _exec(hmz: Hmz, entry: str, env: str) -> str:
    return str(
        hmz.exec(
            [
                "-f",
                f"@local/probe:{entry}",
                "-e",
                env,
                "-p",
                "budget.duration=600",
                "check it",
            ]
        )
    )


@pytest.fixture
def docker(tmp_path: Path) -> None:
    """A docker daemon holding the image, and a `coganchor` built for its Linux; or a skip.

    Where that is not this machine's own platform -- docker on a Mac runs Linux -- both builds
    are laid out as a release has them, `<os>-<arch>/coganchor` side by side, and the setting
    `coganchor` names this machine's: what lets the controller ship the other one.
    """
    if why := answers("docker", "info"):
        pytest.skip(f"needs a docker daemon running: {why}")
    if why := answers("docker", "image", "inspect", IMAGE):
        pytest.skip(f"needs {IMAGE} pulled (`docker pull {IMAGE}`): {why}")
    arch = subprocess.run(
        ["docker", "info", "--format", "{{.Architecture}}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    there, mine = named("Linux", arch), named(platform.system(), platform.machine())
    built = found()
    if there != mine and there is not None:
        # As `cargo zigbuild --target` leaves one, in the checkout.
        cross = Path(__file__).parents[2] / f"target/{arch}-unknown-linux-musl"
        builds = (cross / way / "coganchor" for way in ("release", "debug"))
        built = next((one for one in builds if one.is_file()), None)
    if there is None or built is None:
        pytest.skip(
            f"needs a coganchor built for linux-{arch}: cargo zigbuild -p coganchor "
            f"--release --target {arch}-unknown-linux-musl"
        )
    if there != mine:
        own = found()
        if mine is None or own is None:
            pytest.skip(
                "needs a coganchor built for this machine: cargo build -p coganchor"
            )
        shelf = tmp_path / "shelf"
        for platform_of, build in ((there, built), (mine, own)):
            (shelf / platform_of).mkdir(parents=True)
            shutil.copy2(build, shelf / platform_of / "coganchor")
        setting("coganchor", value=str(shelf / mine / "coganchor"))


def _left(names: set[str]) -> set[str]:
    """Which containers are still on the daemon, by the host names they have within.

    Those alone, since another test's are there too where the two run at once.
    """
    assert all(re.fullmatch("[0-9a-f]{12}", name) for name in names), names
    held = subprocess.run(
        ["docker", "ps", "--all", "--quiet", "--filter", "name=dexec-"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    return names.intersection(held)


def test_both_examples_are_installed_for_this_user(here: Hmz) -> None:
    found = {one.id: one for one in here.env_drivers.all()}
    assert found["dexec"].origin == "user"
    assert found["skybox"].origin == "user"


def test_a_flow_works_in_a_dexec_container(
    docker: None, here: Hmz, tmp_path: Path
) -> None:
    *said, name = _exec(here, "probe", "box=dexec/work").splitlines()

    assert said == ["Linux", "written there", "scratch apart"]
    assert not _left({name}), "the container was left behind"


def test_a_pool_acquires_two_dexec_containers_at_once(
    docker: None, here: Hmz, tmp_path: Path
) -> None:
    names = set(_exec(here, "pooled", "cells=dexec/pool").splitlines())

    assert len(names) == 2
    assert not _left(names), "a container was left behind"


def test_a_flow_works_in_a_skybox_sandbox(here: Hmz, tmp_path: Path) -> None:
    platform_dir = tmp_path / "platform"
    platform_dir.mkdir()
    (platform_dir / "api-key").write_text("sky-test-key")
    setting("machines", "skybox", "lab", "endpoint", value=str(platform_dir))
    setting("machines", "skybox", "lab", "api_key", value="sky-test-key")

    said = _exec(here, "probe", "box=skybox@lab/~/work")

    kernel, written, scratch, _ = said.splitlines()
    assert kernel == platform.system()
    assert written == "written there"
    assert scratch == "scratch apart"
    # The sandbox was created, worked in under its own home, and killed with the run.
    assert not list((platform_dir / "sandboxes").iterdir())


def test_a_skybox_runtime_with_the_wrong_key_is_refused(
    here: Hmz, tmp_path: Path
) -> None:
    platform_dir = tmp_path / "platform"
    platform_dir.mkdir()
    (platform_dir / "api-key").write_text("sky-test-key")
    setting("machines", "skybox", "lab", "endpoint", value=str(platform_dir))
    setting("machines", "skybox", "lab", "api_key", value="not-the-key")

    with pytest.raises(Exception, match="API key"):
        _exec(here, "probe", "box=skybox@lab/~/work")


@pytest.mark.parametrize(
    "example",
    [
        "dexec/hmz.toml",
        "dexec/dexec_driver.py",
        "skybox/hmz.toml",
        "skybox/skybox_driver.py",
    ],
)
def test_the_guide_prints_each_example_as_it_runs(example: str) -> None:
    guide = Path(__file__).parents[2] / "docs" / "builder" / "env-drivers.md"
    assert (DRIVERS / example).read_text().rstrip("\n") in guide.read_text()
