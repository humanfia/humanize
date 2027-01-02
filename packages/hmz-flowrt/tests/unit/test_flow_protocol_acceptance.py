"""Black-box acceptance and PBT tests derived strictly from `protocol/flow/`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

import hmz.flows
from tests.support.core.doubles_callback import (
    Ask,
    Daemon,
    Failed,
    Refused,
    Worker,
    contract,
    package,
    started,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
FLOW_PROTOCOL = REPO_ROOT / "protocol" / "flow"


def test_req_flow_012_manifest_and_namespace() -> None:
    """REQ-FLOW-012."""
    assert getattr(hmz, "__file__", None) is None
    assert not hasattr(hmz, "__all__")
    assert hasattr(hmz.flows, "flow")
    assert hasattr(hmz.flows, "Env")
    assert hasattr(hmz.flows, "LocalEnv")

    for schema, written in (("flow", "0"), ("flow", "1"), ("ref", "0"), ("ref", "1")):
        assert _takes(schema, _manifest(schema, written))
        assert not _takes(schema, _manifest(schema, "2"))

    python = _manifest("flow", "0")
    assert not _takes("flow", {**python, "entries": {"go": {}}})
    executable = _manifest("flow", "1")
    del executable["exec"]
    assert not _takes("flow", executable)

    # A catalogue's entry names a flow by its id; a driver behind a ref keeps its URL.
    ref = _manifest("ref", "1")
    by_url = {"of": "flow", "url": "git+https://example.com/flows#one"}
    assert not _takes("ref", {**ref, "ref": by_url})
    driver = {"of": "env-driver", "url": "git+https://example.com/drivers#one"}
    assert _takes("ref", {**ref, "ref": driver})
    assert not _takes("ref", {**ref, "ref": {"of": "flowverse", "url": "x"}})


@pytest.mark.parametrize("written", ["0", "1"])
def test_req_flow_012_what_a_flow_depends_on(written: str) -> None:
    """REQ-FLOW-012: Dependencies, and Dependency that is no requirement."""
    said = _manifest("flow", written)
    fine = ["httpx>=0.28", "dep @ git+https://example.com/dep@v1"]
    assert _takes("flow", {**said, "dependencies": fine})
    for wrong in (
        "--index-url=https://example.com",
        "./dep",
        "dep @ file:///srv/dep",
        "dep @ https://example.com/${HOME}/dep.whl",
        "dep @ http://example.com/dep.whl",
        "dep @ git+ssh://git@example.com/dep",
        "dep\n--index-url=https://example.com",
    ):
        assert not _takes("flow", {**said, "dependencies": [*fine, wrong]}), wrong


@pytest.mark.parametrize("listed", [True, False])
def test_a_flow_imports_what_it_lists(tmp_path: Path, listed: bool) -> None:
    """What an environment has is imported, and what it lacks is named."""
    at = package(
        tmp_path / "demo",
        "import sys\n"
        # An environment that the daemon made holds `hmz.sdk` for a flow that lists it alone.
        + ("" if listed else "sys.modules['hmz.sdk'] = None\n")
        + "import hmz.sdk\n"
        "@flow\nasync def main(task: str): raise hmz.sdk.Refused('declined')\n",
    )
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        described = daemon.call("flow.describe", at=str(at), entry="main")
        if listed:
            assert described.result()["name"] == "main"
            with pytest.raises(Failed, match="declined"):
                started(daemon, at).result()
            return
        with pytest.raises(Failed, match=r"hmz\.sdk") as failed:
            described.result()
        assert failed.value.kind == "FlowDefinitionError"


def _manifest(kind: str, written: str) -> dict[str, Any]:
    """A valid `hmz.toml` of a flow or a ref, in one format or the other."""
    if kind == "ref":
        ref = {"of": "flow", "id": "github.com/o/flows/one", "description": "One."}
        return {"format": written, "type": "ref", "ref": ref}
    said = {"format": written, "type": "flow", "name": "One"}
    if written == "0":
        return {**said, "entries": {"go": {"function": "__init__:go"}}}
    return {**said, "exec": {"command": ["./worker"]}, "entries": {"go": {}}}


def _takes(kind: str, manifest: dict[str, Any]) -> bool:
    schema = json.loads((FLOW_PROTOCOL / "schemas" / f"{kind}.schema.json").read_text())
    validator: Any = Draft202012Validator(schema)
    return validator.is_valid(manifest)


#: What a process of Python's does to anything outside it, said as it does it.
AUDITED = """
import os, sys
DID = []
def _heard(event, args):
    if event == "open":
        path, mode, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            DID.append([event, str(path)])
    elif event in {"socket.connect", "socket.bind", "socket.getaddrinfo"}:
        DID.append([event, str(args[-1])])
    elif event in {"os.putenv", "os.unsetenv", "subprocess.Popen", "os.system", "os.exec",
                   "os.fork", "os.posix_spawn", "os.mkdir", "os.remove", "os.rename", "os.rmdir",
                   "os.symlink", "os.link", "os.truncate",
                   "os.chmod", "shutil.rmtree", "tempfile.mkdtemp", "tempfile.mkstemp"}:
        DID.append([event, str(args[0])])
sys.addaudithook(_heard)
"""


def test_importing_and_declaring_does_nothing_outside_the_process(
    tmp_path: Path,
) -> None:
    said = subprocess.run(
        [
            sys.executable,
            "-c",
            f"""{AUDITED}
sys.dont_write_bytecode = True
from hmz.flows import *
class Coder(Agent, GoalCommandAgentMixin):
    skills = ("review",)
class Agents(AgentCollection):
    coder: Coder
class Work(LocalEnv, ShellEnvMixin, GPUEnvMixin):
    gpu_count = 1
@flow
async def main(task: str, agents: Agents, work: Work) -> str: ...
print(DID, end="")
""",
        ],
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert (said.stdout, said.stderr) == ("[]", "")
    assert list(tmp_path.iterdir()) == []


def test_a_worker_touches_nothing_but_the_socket_it_was_given(tmp_path: Path) -> None:
    """A turn whose harness runs elsewhere among what it does."""
    at = package(
        tmp_path / "demo",
        f"""{AUDITED}
class Agents(AgentCollection):
    coder: Agent
class Work(LocalEnv, ShellEnvMixin, FilesEnvMixin, SubdirEnvMixin): ...
class Envs(EnvCollection):
    work: Work
    box: Env
@flow(resumable=True)
async def main(task, *, agents: Agents, envs: Envs, params: FlowParams, ctx):
    coder, work, box = agents["coder"], envs["work"], envs["box"]
    session = await coder.spawn()
    await coder.run(task, session=session, env=work, harness_env=box)
    await work.exec(["true"])
    await work.write("a", b"x" * 100_000)
    await work.read("a")
    ctx.state["session"] = session
    ctx.progress(1)
    return [list(one) for one in DID]
""",
    )
    before = {one: one.read_bytes() for one in at.rglob("*") if one.is_file()}
    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        run = started(daemon, at, agents={"coder": "A1"}, envs={"box": "e0"})
        did = run.result()["value"]
        socket = daemon.callback.partition(":")[2]
        assert {(event, about) for event, about in did} <= {("socket.connect", socket)}
        asked = daemon.seen("agent.run")[0]
        assert asked["env"] != asked["harness_env"]
    # Nor does it leave what it imported compiled beside it, or anything in its home.
    assert {one: one.read_bytes() for one in at.rglob("*") if one.is_file()} == before
    left = sorted(one.name for one in (tmp_path / "home").iterdir())
    assert left == ["printed", "raw"], "what its two streams were sent to"


def _exceptions() -> dict[str, type[BaseException]]:
    exported = {name: getattr(hmz.flows, name) for name in hmz.flows.__all__}
    return {
        name: one
        for name, one in exported.items()
        if isinstance(one, type) and issubclass(one, BaseException)
    }


def test_every_exception_of_the_flow_api_has_a_kind() -> None:
    kinds = contract()["components"]["schemas"]["ErrorKind"]["enum"]
    assert _exceptions()
    assert set(_exceptions()) <= set(kinds)
    assert set(kinds) == set(contract()["x-codes"])


def test_each_exception_goes_and_comes_as_its_own_class(tmp_path: Path) -> None:
    """Raised by a flow, and raised to one."""
    at = package(
        tmp_path / "demo",
        """
import hmz.flows
class Work(LocalEnv, FilesEnvMixin): ...
@flow
async def main(task: str, work: Work):
    if not task.startswith("read "):
        raise getattr(hmz.flows, task)("why")
    said = {}
    for name in task.split()[1:]:
        try:
            await work.read(name)
        except Exception as error:
            said[name] = [type(error).__name__, str(error)]
    return said
""",
    )
    names = sorted(_exceptions())

    def refuses(ask: Ask) -> Any:
        raise Refused(ask.params["path"], "why")

    with Daemon() as daemon, Worker(daemon, tmp_path / "home"):
        daemon.on["env.read"] = refuses
        for name in names:
            with pytest.raises(Failed) as failed:
                started(daemon, at, task=name).result()
            assert (failed.value.kind, failed.value.message) == (name, "why")
            assert failed.value.code == contract()["x-codes"][name]
        said = started(daemon, at, task=" ".join(["read", *names])).result()["value"]
    assert said == {name: [name, "why"] for name in names}
