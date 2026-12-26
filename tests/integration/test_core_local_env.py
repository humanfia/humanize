"""A flow's `LocalEnv` role, given an environment on the line of `hmz run`.

Each run here is a real `python -m hmz run` of a flow with two such roles, one of which `-e`
names. Covers REQ-CLI-010, REQ-DAEMON-013 and REQ-FLOW-009.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.support.doubles_core import hmz_run, write_flow

#: Every epic here is held by a daemon of the test's own.
pytestmark = pytest.mark.usefixtures("daemon", "loops")

#: Writes down where each role works, and where the flow itself does, once for each time it ran.
PLACED = """
import json
import pathlib

from hmz.flows import (
    AgentCollection, Env, EnvCollection, FlowParams, GPUEnvMixin, LocalEnv, ShellEnvMixin,
    current_env, flow,
)


class Here(LocalEnv, ShellEnvMixin): ...


class Envs(EnvCollection):
    repo: Here
    docs: Here


class Params(FlowParams):
    out: str


async def pwd(env):
    return (await env.exec(["pwd", "-P"])).stdout.strip()


@flow(resumable=True)
async def inner(task, *, agents: AgentCollection, envs: Envs, params: FlowParams, ctx):
    return [await pwd(envs["repo"]), await pwd(envs["docs"])]


@flow(resumable=True)
async def placed(task, *, agents: AgentCollection, envs: Envs, params: Params, ctx):
    ctx.state["ran"] = ctx.state.get("ran", 0) + 1
    said = {
        "ran": ctx.state["ran"],
        "repo": await pwd(envs["repo"]),
        "docs": await pwd(envs["docs"]),
        "flow": str(current_env().workdir),
        "inner": await inner("it", agents={}, envs={"repo": envs["repo"]}, params={}),
    }
    pathlib.Path(params.out).write_text(json.dumps(said))


class Big(LocalEnv, GPUEnvMixin):
    _gpu_count = 64


class Asks(EnvCollection):
    repo: Big


@flow
async def big(task, *, agents: AgentCollection, envs: Asks, params: Params, ctx):
    pathlib.Path(params.out).write_text("ran")
"""


@pytest.fixture
def named(tmp_path: Path) -> str:
    return write_flow(tmp_path / "flows", "placed", PLACED)


@pytest.fixture
def there(tmp_path: Path) -> Path:
    at = tmp_path / "there"
    at.mkdir()
    return at.resolve()


def test_req_cli_010_a_local_env_role_works_where_the_line_says(
    tmp_path: Path, named: str, there: Path
) -> None:
    out, base = tmp_path / "out.json", tmp_path / "base"
    base.mkdir()
    own = Path.cwd().resolve()
    line = ("-f", f"{named}:placed", "-p", f"out={out},budget.duration=60")
    bound = ("-e", f"repo=local{there}")

    def ran(*more: str) -> dict[str, object]:
        went = hmz_run(*line, *more, "go")
        assert went.returncode == 0, went.stderr
        return json.loads(out.read_text())

    # A role of its own kind of a flow it calls is where that flow runs, which is where it does.
    assert ran(*bound) == {
        "ran": 1, "repo": str(there), "docs": str(own), "flow": str(own),
        "inner": [str(there), str(own)],
    }  # fmt: skip
    away = base.resolve()
    assert ran(*bound, "--flow-env", f"local{away}") == {
        "ran": 1, "repo": str(there), "docs": str(away), "flow": str(away),
        "inner": [str(there), str(away)],
    }  # fmt: skip
    # Picked up, it is what the line says again, as an `Env` role is: one it does not name is
    # where the flow runs.
    assert ran(*bound, "--resume")["repo"] == str(there)
    again = ran("--resume")
    assert (again["ran"], again["repo"]) == (3, str(own))


def test_req_daemon_013_a_local_env_role_is_held_to_what_it_declares(
    tmp_path: Path, named: str, there: Path
) -> None:
    out = tmp_path / "out.json"
    went = hmz_run(
        "-f",
        f"{named}:big",
        "-p",
        f"out={out},budget.duration=60",
        "-e",
        f"repo=local{there}",
        "go",
    )
    assert went.returncode != 0
    assert "'repo' needs 64 GPUs" in went.stderr
    assert not out.exists()


def test_req_cli_010_a_local_env_role_is_given_once(
    tmp_path: Path, named: str, there: Path
) -> None:
    out = tmp_path / "out.json"
    went = hmz_run(
        "-f",
        f"{named}:placed",
        "-p",
        f"out={out},budget.duration=60",
        "-e",
        f"repo=local{there}",
        "-e",
        "repo=local/tmp",
        "go",
    )
    assert went.returncode == 2
    assert "repo" in went.stderr
    assert not out.exists()
