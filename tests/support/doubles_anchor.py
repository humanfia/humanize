"""Stand-ins the anchor tests write: `ssh`, `docker` and `container` on `PATH`.

Each fake is a small Python program that appends its argv (and the few variables it was
asked about) to a JSON-lines log, then does what the code under test reads from the real
tool. A command sent "over there" -- `ssh HOST CMD`, `docker exec -i NAME ARGV...`,
`container exec -i NAME ARGV...` -- runs on this machine, in a home or a root of the test's
own, so the anchor's whole road (shipping `coganchor`, serve, protocol) is exercised for real.

And a client of a real `coganchor controller`, on the Unix socket it serves JSON-RPC 2.0 on, one
message a line: the only door the daemon side has to cogs and anchors.

And a program that waits to be let go (:data:`GATED`), for a look at the helpers that started
it while it runs (:func:`helper`).
"""

from __future__ import annotations

import base64
import contextlib
import itertools
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

from hmz.coganchor import binary
from hmz.coganchor.controller import PROTOCOL

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator

#: Variables each fake writes down beside its argv, for tests about what reached it.
NOTED = ("DOCKER_HOST", "DOCKER_CONTEXT", "HOME")

_COMMON = """\
import json, os, sys

def note(tool):
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({
            "tool": tool,
            "argv": sys.argv[1:],
            "env": {k: os.environ[k] for k in NOTED_HERE if k in os.environ},
        }) + "\\n")

def fail_if_asked(tool):
    said = os.environ.get("FAKE_FAIL_" + tool.upper().replace("-", "_"))
    if said:
        sys.stderr.write(said + "\\n")
        sys.exit(255)

def rooted(words):
    root = os.environ.get("FAKE_ROOT", "")
    if not root:
        return list(words)
    return [w.replace("/tmp/hmz", root + "/tmp/hmz") for w in words]

def stall_if(key):
    if key in os.environ.get("FAKE_STALLED", "").split(","):
        import time
        # Unanswered for as long as whoever asked waits, and never past it.
        parent, until = os.getppid(), time.monotonic() + 120
        while os.getppid() == parent and time.monotonic() < until:
            time.sleep(0.2)
        sys.exit(255)

def as_linux():
    # What is run from here on says it is linux, as what is in a container is: on a Mac it is
    # this process's, and says what it is itself. Of one length, a frame being counted.
    if not os.environ.get("FAKE_LINUX") or sys.platform == "linux":
        return
    says, to = (f'"platform":"{one}"'.encode() for one in (sys.platform, "linux"))
    taken, given = os.pipe()
    if os.fork():
        os.dup2(given, 1)
        os.close(taken)
        os.close(given)
        return
    os.close(given)
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    while said := os.read(taken, 1 << 16):
        said = said.replace(says, to.ljust(len(says)))
        while said:
            said = said[os.write(1, said):]
    os._exit(0)
""".replace("NOTED_HERE", repr(NOTED))

#: Has what `docker`, `container` and `srun` run here say it is linux, wherever that is.
LINUX = "FAKE_LINUX"

#: ssh's options that take a value; every other `-x` is a switch.
_SSH = """
args = sys.argv[1:]
dump = False
valued = set("BbcDEeFIiJLlmOoPpQRSWw")
while args and args[0].startswith("-") and len(args[0]) > 1:
    flag = args.pop(0)
    if flag == "-G":
        dump = True
    if flag[1] in valued and len(flag) == 2:
        args.pop(0)
if dump:
    if real := os.environ.get("FAKE_SSH_CONFIG_READER"):
        os.execv(real, [real, *sys.argv[1:]])
    print("hostname", args[0])
    print("controlmaster false")
    sys.exit(0)
note("ssh")
fail_if_asked("ssh")
if not args:
    sys.exit(255)
host, rest = args[0], args[1:]
# The far side's own environment: its home, and none of this side's XDG directories.
env = dict(os.environ, HOME=os.environ["FAKE_HOME"])
env.pop("XDG_CACHE_HOME", None)
env.pop("XDG_STATE_HOME", None)
shell = env["SHELL"] = env.get("FAKE_SSH_SHELL", "/bin/sh")
os.execve(shell, [shell, "-c", " ".join(rest)], env)
"""

#: A swarm of one node, `n1`, that keeps its services as files in `$FAKE_SWARM`, one each,
#: under its name, which is its id too: `docker service create`, `ls` (by `label=` filters),
#: `inspect`, `ps` and `rm`, and `docker inspect --type task`. A service's task is preparing
#: for `$FAKE_SWARM_STARTING` seconds after it was created, then running in a container whose
#: `exec` runs here -- or failed, where the service's name holds `$FAKE_SWARM_FAILING`. While
#: a test holds the swarm's tasks (`Fakes.hold`), every one of them goes on preparing. A
#: stalled `service create` (`Fakes.stall`) creates the service, and then never answers.
_SWARM = """
import time

def kept(state, service):
    try:
        with open(os.path.join(state, service + ".json"), encoding="utf-8") as one:
            return json.load(one)
    except (OSError, ValueError):
        return None

def swarmed(state, sub, args):
    if sub == "inspect":
        service = args[-1].removeprefix("task-")
        made = kept(state, service)
        if made is None:
            sys.stderr.write("Error: No such object: " + args[-1] + "\\n")
            print("[]")
            return 1
        failing = os.environ.get("FAKE_SWARM_FAILING", "")
        if (
            os.path.exists(os.path.join(state, "holding"))
            or time.time() - made["made"] < float(os.environ.get("FAKE_SWARM_STARTING") or 0)
        ):
            status = {"State": "preparing"}
        elif failing and failing in service:
            status = {"State": "failed", "Err": "task: non-zero exit (1)"}
        else:
            status = {"State": "running", "ContainerStatus": {"ContainerID": "c-" + service}}
        print(json.dumps([{"NodeID": "n1", "Status": status}]))
        return 0
    verb, args = args[0], args[1:]
    valued = {"--name", "--label", "--user", "--workdir", "--env", "--mount", "--replicas",
              "--restart-condition", "--reserve-cpu", "--limit-cpu", "--reserve-memory",
              "--limit-memory", "--generic-resource", "--constraint", "--cap-add",
              "--filter"}
    flags, named = [], []
    while args:
        word = args.pop(0)
        if word.startswith("-"):
            flags.append((word, args.pop(0) if word in valued else ""))
        else:
            named.append(word)
            if verb == "create":
                break
    if verb == "create":
        labels = dict(value.partition("=")[::2] for flag, value in flags if flag == "--label")
        labels.update(json.loads(os.environ.get("FAKE_STALLED_LABELS") or "{}"))
        name = dict(flags)["--name"]
        spec = {"made": time.time(), "ID": name, "Spec": {"Name": name, "Labels": labels}}
        with open(os.path.join(state, "." + name), "w", encoding="utf-8") as one:
            json.dump(spec, one)
        os.replace(os.path.join(state, "." + name), os.path.join(state, name + ".json"))
        stall_if("service create")
        print(name)
    elif verb == "ls":
        wanted = [value.removeprefix("label=") for flag, value in flags if flag == "--filter"]
        for file in sorted(os.listdir(state)):
            made = kept(state, file[:-5]) if file.endswith(".json") else None
            labels = made["Spec"]["Labels"] if made else None
            if labels is not None and all(
                key in labels and (not eq or labels[key] == value)
                for key, eq, value in (one.partition("=") for one in wanted)
            ):
                print(file[:-5])
    elif verb == "inspect":
        print(json.dumps([made for made in map(lambda one: kept(state, one), named) if made]))
    elif verb == "ps":
        print("task-" + named[-1])
    elif verb == "rm":
        for service in named:
            try:
                os.remove(os.path.join(state, service + ".json"))
            except OSError:
                pass
    return 0
"""

#: `docker` and `container`. A subcommand a test stalled (`Fakes.stall`) never answers; one
#: it gave an answer for (`Fakes.answer`) says that; otherwise, on a swarm (`swarm`), its
#: services and tasks are what it keeps, `exec` and a one-shot `run` run their command here,
#: a detached `run` makes a container id and writes it where `--cidfile` says, `logs` says
#: `$FAKE_LOGS`, and anything else succeeds saying nothing. Where `$FAKE_CONTAINERS` names a
#: directory, a detached `run` also keeps its container there -- before it stalls, where it
#: is stalled, without writing the cidfile -- and `inspect --type container` and `rm` answer
#: from it.
_EXEC = """
tool = os.path.basename(sys.argv[0])
note(tool)
args = sys.argv[1:]
globals_valued = {"--host", "-H", "--context", "--tlscacert", "--tlscert", "--tlskey",
                  "--config", "--log-level"}
while args and args[0].startswith("-"):
    if args.pop(0) in globals_valued:
        args.pop(0)
if not args:
    sys.exit(0)
sub, args = args[0], args[1:]
if sub not in ("run", "service"):
    stall_if(sub)
kept_in = os.environ.get("FAKE_CONTAINERS", "")
if kept_in and sub == "inspect" and args[:2] == ["--type", "container"]:
    found = []
    for name in args[2:]:
        try:
            with open(os.path.join(kept_in, name + ".json"), encoding="utf-8") as one:
                found.append(json.load(one))
        except OSError:
            sys.stderr.write("Error: No such container: " + name + "\\n")
    print(json.dumps(found))
    sys.exit(0 if found else 1)
if kept_in and sub == "rm":
    for name in os.listdir(kept_in):
        with open(os.path.join(kept_in, name), encoding="utf-8") as one:
            made = json.load(one)
        if made["Id"] in args or made["Name"][1:] in args:
            os.remove(os.path.join(kept_in, name))
    sys.exit(0)
answers = {}
if os.path.exists(os.environ["FAKE_ANSWERS"]):
    with open(os.environ["FAKE_ANSWERS"], encoding="utf-8") as held:
        answers = json.load(held)
for key in ((sub + " " + args[0]) if args else None, sub):
    if key in answers:
        said = answers[key]
        sys.stdout.write(said.get("stdout", ""))
        sys.stderr.write(said.get("stderr", ""))
        sys.exit(said.get("status", 0))
tasked = sub == "inspect" and args[:2] == ["--type", "task"]
if os.environ.get("FAKE_SWARM") and (sub == "service" or tasked):
    sys.exit(swarmed(os.environ["FAKE_SWARM"], sub, args))
if sub == "logs":
    sys.stdout.write(os.environ.get("FAKE_LOGS", ""))
    sys.exit(0)
env = dict(os.environ)
if sub == "exec":
    fail_if_asked(tool)
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        if flag in ("-e", "--env"):
            name, _, value = args.pop(0).partition("=")
            env[name] = value
        elif flag in ("-w", "--workdir", "-u", "--user"):
            args.pop(0)
    argv = rooted(args[1:])
elif sub == "run":
    valued = {"--cidfile", "--name", "--label", "-l", "--user", "-u", "--workdir", "-w",
              "--env", "-e", "--mount", "--cpus", "--memory", "-m", "--shm-size",
              "--runtime", "--network", "--device", "--gpus", "--entrypoint", "--platform",
              "--progress", "-v", "--volume", "--cap-add", "--arch", "--os", "-c"}
    flags = {}
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        flags[flag] = args.pop(0) if flag in valued else ""
    if "--detach" in flags or "-d" in flags:
        made = "cid-" + flags.get("--name", "anonymous")
        if kept_in:
            labels = {}
            for flag, value in zip(sys.argv[1:], sys.argv[2:]):
                if flag in ("--label", "-l"):
                    labels.update([value.partition("=")[::2]])
            labels.update(json.loads(os.environ.get("FAKE_STALLED_LABELS") or "{}"))
            kept = {"Id": made, "Name": "/" + flags.get("--name", "anonymous"),
                    "Config": {"Labels": labels}, "State": {"Status": "created"}}
            with open(os.path.join(kept_in, flags.get("--name", made) + ".json"), "w",
                      encoding="utf-8") as one:
                json.dump(kept, one)
        stall_if("run")
        if "--cidfile" in flags:
            with open(flags["--cidfile"], "w", encoding="utf-8") as cid:
                cid.write(made)
        print(made)
        sys.exit(0)
    stall_if("run")
    argv = rooted(args[1:])
    if not argv:
        sys.exit(0)
else:
    sys.exit(0)
as_linux()
os.execve(argv[0] if argv[0].startswith("/") else "/usr/bin/env",
          argv if argv[0].startswith("/") else ["env", *argv], env)
"""


@dataclass(frozen=True)
class Fakes:
    """Fake tools on `PATH`, the log they write, and the "far side" they run things in.

    Attributes:
      bin: The directory on the front of `PATH`.
      log: The JSON-lines log every fake appends to.
      home: The `HOME` a command sent over `ssh` runs with.
      root: Where a container's `/tmp/hmz...` really is.
      answers: What `docker` and `container` answer each subcommand with, as JSON.
      kept: Where a detached `run` keeps its container, once a test stalls the daemon.
      swarm: Where a swarm (`swarm`) keeps its services, or None for no swarm.
    """

    bin: Path
    log: Path
    home: Path
    root: Path
    answers: Path
    kept: Path
    swarm: Path | None = None

    def answer(
        self, subcommand: str, stdout: str = "", *, stderr: str = "", status: int = 0
    ) -> None:
        """Has `docker` and `container` answer `subcommand` (one word or two) like this."""
        held: dict[str, Any] = (
            json.loads(self.answers.read_text()) if self.answers.exists() else {}
        )
        held[subcommand] = {"stdout": stdout, "stderr": stderr, "status": status}
        self.answers.write_text(json.dumps(held))

    def calls(self, tool: str) -> list[list[str]]:
        """Every argv `tool` was run with, oldest first."""
        return [one["argv"] for one in self.records() if one["tool"] == tool]

    def records(self) -> list[dict[str, Any]]:
        """Everything every fake wrote down, oldest first."""
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def fail(self, monkeypatch: pytest.MonkeyPatch, tool: str, said: str) -> None:
        """Has `tool` refuse what it is asked to run over there, saying `said`."""
        monkeypatch.setenv(f"FAKE_FAIL_{tool.upper().replace('-', '_')}", said)

    def services(self) -> list[str]:
        """The services the swarm has now, by name."""
        assert self.swarm is not None
        return sorted(one.stem for one in self.swarm.glob("*.json"))

    def hold(self) -> None:
        """Keeps every task of the swarm preparing, however long, until :meth:`release`."""
        assert self.swarm is not None
        (self.swarm / "holding").touch()

    def release(self) -> None:
        """Lets the tasks :meth:`hold` kept preparing run."""
        assert self.swarm is not None
        (self.swarm / "holding").unlink(missing_ok=True)

    def stall(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *subcommands: str,
        labels: dict[str, str] | None = None,
    ) -> None:
        """Has `docker` never answer `subcommands`, as a daemon that has stopped answering.

        A stalled detached `run` makes its container first, kept where :meth:`containers`
        reads it and with no cidfile written, and a stalled `service create` its service, as
        a slow daemon goes on to: each labelled with `labels` over what it was told.
        """
        monkeypatch.setenv("FAKE_STALLED", ",".join(subcommands))
        monkeypatch.setenv("FAKE_STALLED_LABELS", json.dumps(labels or {}))
        monkeypatch.setenv("FAKE_CONTAINERS", str(self.kept))

    def containers(self) -> list[str]:
        """The containers a detached `run` made, by name, while the daemon was stalled."""
        return sorted(one.stem for one in self.kept.glob("*.json"))


def fakes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """Writes `ssh`, `docker` and `container` into a directory on the front of `PATH`."""
    made = Fakes(
        bin=tmp_path / "fake-bin",
        log=tmp_path / "fake-calls.jsonl",
        home=tmp_path / "far-home",
        root=tmp_path / "far-root",
        answers=tmp_path / "fake-answers.json",
        kept=tmp_path / "fake-containers",
    )
    for one in (made.bin, made.home, made.root / "tmp", made.kept):
        one.mkdir(parents=True)
    for name, body in (
        ("ssh", _SSH),
        ("docker", _SWARM + _EXEC),
        ("container", _SWARM + _EXEC),
    ):
        path = made.bin / name
        path.write_text(f"#!{sys.executable}\n{_COMMON}{body}")
        path.chmod(0o755)
    monkeypatch.setenv("PATH", f"{made.bin}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(made.log))
    monkeypatch.setenv("FAKE_HOME", str(made.home))
    monkeypatch.setenv("FAKE_ROOT", str(made.root))
    monkeypatch.setenv("FAKE_ANSWERS", str(made.answers))
    return made


def swarm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    starting: float = 0.0,
    failing: str = "",
) -> Fakes:
    """The swarm this machine manages, of one node, `n1`, which is this machine.

    Args:
      tmp_path: Where the fakes and the services are kept.
      monkeypatch: What puts them on `PATH`.
      starting: How long, in seconds, each task prepares before it runs.
      failing: What the name of a service whose task fails holds; nothing fails where empty.
    """
    made = replace(fakes(tmp_path, monkeypatch), swarm=tmp_path / "fake-swarm")
    assert made.swarm is not None
    made.swarm.mkdir()
    monkeypatch.setenv("FAKE_SWARM", str(made.swarm))
    monkeypatch.setenv("FAKE_SWARM_STARTING", str(starting))
    monkeypatch.setenv("FAKE_SWARM_FAILING", failing)
    manager = {"LocalNodeState": "active", "ControlAvailable": True, "NodeID": "n1"}
    made.answer("info", json.dumps({"ServerVersion": "27.0", "Swarm": manager}))
    made.answer(
        "node inspect",
        json.dumps(
            [
                {
                    "ID": "n1",
                    "Spec": {"Availability": "active"},
                    "Description": {"Hostname": "alpha", "Resources": {}},
                    "Status": {"State": "ready", "Addr": "10.0.0.7"},
                }
            ]
        ),
    )
    return made


#: `sbatch`, `squeue`, `scancel` and `srun`, for a cluster whose one node is this machine. A
#: job is its `--wrap`, or the script on `sbatch`'s stdin where there is none, run here in a
#: session of its own, in the far home, writing where its `--output` says under the far root;
#: it runs until it is cancelled or ends, and `squeue` says so; or until the process of the tests
#: ends, however that does. `srun --jobid=J ... ARGV` runs ARGV here, as `--export=HOME,USER`
#: leaves it.
_SLURM = """
import signal, subprocess

tool = os.path.basename(sys.argv[0])
note(tool)
state = os.environ["FAKE_SLURM"]
args = sys.argv[1:]
outlives = 'while kill -0 "$1"; do sleep 1; done; kill -KILL 0'
job_is = f"({outlives}) </dev/null >/dev/null 2>&1 & " + 'exec /bin/sh -c "$0"'
# Beside what `--export` lets through: where the machine directory is, which is the test's own.
kept = {one: os.environ[one] for one in ("TMPDIR", "XDG_RUNTIME_DIR") if one in os.environ}

def held(job):
    try:
        with open(os.path.join(state, job + ".json"), encoding="utf-8") as one:
            said = json.load(one)
    except OSError:
        return None
    try:
        os.kill(said["pid"], 0)
    except OSError:
        return None
    return said

if tool == "sbatch":
    fail_if_asked(tool)
    flags = {}
    while args:
        flag = args.pop(0)
        flags[flag] = "" if flag == "--parsable" else args.pop(0)
    jobs = sorted(int(one[:-5]) for one in os.listdir(state) if one.endswith(".json"))
    job = str((jobs[-1] if jobs else 100) + 1)
    script = flags["--wrap"] if "--wrap" in flags else sys.stdin.read()
    output = rooted([flags.get("--output", os.devnull).replace("%j", job)])[0]
    with open(output, "ab") as out:
        made = subprocess.Popen(
            ["/bin/sh", "-c", job_is, script, os.environ["FAKE_SLURM_OF"]],
            cwd=flags["--chdir"] if os.path.isdir(flags.get("--chdir", "")) else None,
            env={"HOME": os.environ["FAKE_HOME"], "USER": "me", "PATH": "/usr/bin:/bin", **kept},
            stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True,
        )
    written = os.path.join(state, job)
    with open(written, "w", encoding="utf-8") as one:
        json.dump({"pid": made.pid, "comment": flags.get("--comment", "")}, one)
    os.replace(written, written + ".json")  # there once it can be read whole
    print(job)
elif tool == "squeue":
    asked = args[args.index("--jobs") + 1] if "--jobs" in args else ""
    for name in sorted(os.listdir(state)):
        job = name[:-5]
        said = held(job) if name.endswith(".json") else None
        if said is not None and asked in ("", job):
            if os.path.exists(os.path.join(state, "pending")):
                print(f"{job}|PENDING|Resources|{said['comment']}|")
            else:
                print(f"{job}|RUNNING|None|{said['comment']}|localhost")
elif tool == "sinfo":
    if "--version" in args:
        print("slurm 23.11.4")
    else:
        print("localhost|4|8000|idle")
elif tool == "scancel":
    said = held(args[0])
    if said is not None:
        os.killpg(said["pid"], signal.SIGTERM)
elif tool == "srun":
    fail_if_asked(tool)
    while args and args[0].startswith("--"):
        args.pop(0)
    env = {"HOME": os.environ["FAKE_HOME"], "USER": "me", **kept}
    argv = rooted(args)
    as_linux()
    os.execve(argv[0], argv, env)
"""


def slurm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """`sbatch`, `squeue`, `scancel`, `srun` and `sinfo` on `PATH`, beside the other fakes.

    A file `pending` in the jobs' directory (`Fakes.bin`'s sibling `fake-slurm`) holds every
    job in the queue: `squeue` says each is pending for Resources until it is taken away.
    """
    made = fakes(tmp_path, monkeypatch)
    jobs = tmp_path / "fake-slurm"
    jobs.mkdir()
    for name in ("sbatch", "squeue", "scancel", "srun", "sinfo"):
        path = made.bin / name
        path.write_text(f"#!{sys.executable}\n{_COMMON}{_SLURM}")
        path.chmod(0o755)
    monkeypatch.setenv("FAKE_SLURM", str(jobs))
    monkeypatch.setenv("FAKE_SLURM_OF", str(os.getpid()))
    return made


def stopped(process: subprocess.Popen[bytes]) -> None:
    """Ends a process this suite started, and reaps it."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def echoing(host: str) -> Iterator[tuple[str, int]]:
    """A TCP server on `host` that answers everything it is sent with `echo:` before it."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((host, 0))
    listener.listen(8)

    def serve() -> None:
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            with connection:
                while data := connection.recv(4096):
                    connection.sendall(b"echo:" + data)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[:2]
    finally:
        listener.close()
        thread.join(timeout=2)


#: The JSON-RPC 2.0 code of a method the controller does not serve.
METHOD_NOT_FOUND = -32601


class RpcError(Exception):
    """An error reply from the controller: its code, message and data."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.data = data


@dataclass
class Controlled:
    """A session with a `coganchor controller`, on one connection to its socket.

    Replies are matched to their calls by id; every notification is kept, in the order it came,
    for :meth:`until` and :meth:`said` to look through.

    Attributes:
      sock: The connection.
      pid: The controller's pid, as `session.hello` gave it.
      greeted: What `session.hello` answered.
    """

    sock: socket.socket
    pid: int = 0
    greeted: dict[str, Any] = field(default_factory=dict[str, Any])
    _ids: Iterator[int] = field(default_factory=lambda: itertools.count(1))
    _replies: dict[int, dict[str, Any]] = field(
        default_factory=dict[int, dict[str, Any]]
    )
    _notes: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    _changed: threading.Condition = field(default_factory=threading.Condition)
    _closed: bool = False
    _asked: bool = False
    _discovered: set[str] | None = None

    def start(self) -> None:
        """Reads what the controller sends, on a thread of its own, until it hangs up."""
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        try:
            with self.sock.makefile("rb") as lines:
                for line in lines:
                    said = json.loads(line)
                    with self._changed:
                        if "method" in said:
                            self._notes.append(said)
                        elif isinstance(said.get("id"), int):
                            self._replies[said["id"]] = said
                        else:  # an error about no call: a line it could not read
                            self._notes.append(said)
                        self._changed.notify_all()
        except OSError:
            pass
        finally:
            with self._changed:
                self._closed = True
                self._changed.notify_all()

    def send(self, method: str, params: dict[str, Any], *, timeout: float = 60) -> Any:
        """Calls `method` and waits for its reply.

        Returns:
          The reply's result.

        Raises:
          RpcError: Where the reply is an error.
          TimeoutError: Where there is no reply in time.
          ConnectionError: Where the controller hung up first.
        """
        ask = next(self._ids)
        line = {"jsonrpc": "2.0", "id": ask, "method": method, "params": params}
        self.sock.sendall(json.dumps(line).encode() + b"\n")
        with self._changed:
            if not self._changed.wait_for(
                lambda: ask in self._replies or self._closed, timeout
            ):
                raise TimeoutError(f"{method} had no reply in {timeout} s")
            if ask not in self._replies:
                raise ConnectionError(
                    f"the controller hung up before answering {method}"
                )
            reply = self._replies.pop(ask)
        if "error" in reply:
            error = reply["error"]
            raise RpcError(error["code"], error["message"], error.get("data"))
        return reply["result"]

    def serves(self, method: str) -> bool | None:
        """Whether the controller says it serves `method`, or None where it says nothing.

        Read once from `rpc.discover`, the OpenRPC document of what it serves.
        """
        if not self._asked:
            self._asked = True
            try:
                document = self.send("rpc.discover", {})
            except RpcError:
                return None
            self._discovered = {one["name"] for one in document.get("methods", [])}
        return None if self._discovered is None else method in self._discovered

    def call(self, method: str, **params: Any) -> Any:
        """Calls `method`, skipping the test where this controller does not serve it yet."""
        if self.serves(method) is False:
            pytest.skip(f"this coganchor controller does not serve {method}")
        try:
            return self.send(method, params)
        except RpcError as error:
            if error.code == METHOD_NOT_FOUND:
                pytest.skip(f"this coganchor controller does not serve {method}")
            raise

    def until(
        self,
        method: str,
        sub: Any,
        *,
        timeout: float = 60,
        then: Callable[[dict[str, Any]], bool] | None = None,
    ) -> dict[str, Any]:
        """Waits for a notification `method` about `sub`, for which `then` holds.

        Returns:
          Its params.

        Raises:
          TimeoutError: Where none comes in time.
        """

        def found() -> dict[str, Any] | None:
            for one in self._notes:
                params = cast("dict[str, Any]", one.get("params") or {})
                if (
                    one.get("method") == method
                    and params.get("sub") == sub
                    and (then is None or then(params))
                ):
                    return params
            return None

        with self._changed:
            if not self._changed.wait_for(lambda: found() is not None, timeout):
                raise TimeoutError(f"no {method} for {sub} in {timeout} s")
            held = found()
        assert held is not None
        return held

    def said(self, method: str, sub: Any) -> dict[int, bytes]:
        """Everything the notifications `method` about `sub` carried so far, by stream."""
        out: dict[int, bytes] = {}
        with self._changed:
            for one in self._notes:
                params = cast("dict[str, Any]", one.get("params") or {})
                if one.get("method") == method and params.get("sub") == sub:
                    stream = int(params.get("stream", 1))
                    out[stream] = out.get(stream, b"") + unpacked(params["data"])
        return out

    def close(self) -> None:
        """Hangs up."""
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()


def packed(data: bytes) -> str:
    """Bytes as the controller's API carries them: base64."""
    return base64.b64encode(data).decode()


def unpacked(data: str) -> bytes:
    """Bytes the controller's API carried as base64."""
    return base64.b64decode(data)


#: A program to run as `python -I -c GATED <gate>`: it says it has started (`<gate>/ready`),
#: waits for `<gate>/go`, a minute at most, then writes its environment and its directory as
#: one JSON object, `{"env": ..., "cwd": ...}`.
GATED = r"""
import json, os, pathlib, sys, time
gate = pathlib.Path(sys.argv[1])
(gate / "ready").touch()
until = time.monotonic() + 60
while not (gate / "go").exists() and time.monotonic() < until:
    time.sleep(0.05)
print(json.dumps({"env": dict(os.environ), "cwd": os.getcwd()}))
"""

#: Variables only a dynamic loader reads, for a program's environment, none of which loads
#: anything: a library directory that is not there, and binding at start.
LOADER = {"LD_LIBRARY_PATH": "/nonexistent/lib", "LD_BIND_NOW": "1"}


def _beneath(ancestor: int) -> list[int]:
    """Every process beneath `ancestor`, by the parents `/proc` says."""
    parents: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(OSError):
                said = (entry / "stat").read_bytes()
                parents[int(entry.name)] = int(said.rsplit(b")", 1)[1].split()[1])
    found: list[int] = []
    under = [ancestor]
    while under:
        one = under.pop()
        children = [pid for pid, parent in parents.items() if parent == one]
        found.extend(children)
        under.extend(children)
    return found


def helper(
    ancestor: int,
    name: str,
    gate: Path,
    *,
    alive: Callable[[], bool],
    word: str | None = None,
) -> tuple[dict[str, str], str]:
    """The environment a process beneath `ancestor` was started with, and where it is.

    Looked at once the program run as :data:`GATED` with `gate` says it has started, and
    before it is let go: the process is `name`, as `/proc/<pid>/comm` says it, and has `word`
    on its command line where several share the name.

    Args:
      ancestor: What started it, however deep.
      name: Its name.
      gate: The program's gate.
      alive: Whether what runs the program runs still: one that has ended never will.
      word: A word of its command line, where given.

    Returns:
      Its environment, as `/proc/<pid>/environ` keeps it, and its working directory.
    """
    until = time.monotonic() + 60
    while not (gate / "ready").exists():
        assert alive(), "what runs the program ended before the program started"
        assert time.monotonic() < until, "the program never started"
        time.sleep(0.05)
    for pid in _beneath(ancestor):
        proc = Path(f"/proc/{pid}")
        try:
            called = (proc / "comm").read_bytes().strip()
            line = (proc / "cmdline").read_bytes().split(b"\0")
        except OSError:  # gone since
            continue
        if called != name.encode() or (word is not None and word.encode() not in line):
            continue
        said = (proc / "environ").read_bytes().decode(errors="surrogateescape")
        env: dict[str, str] = {}
        for one in filter(None, said.split("\0")):
            variable, _, value = one.partition("=")
            env[variable] = value
        return env, str((proc / "cwd").readlink())
    raise AssertionError(f"there is no {name} beneath {ancestor}")


def _gone(pid: int, within: float) -> bool:
    """Whether `pid` has ended, waiting for it up to `within` seconds."""
    until = time.monotonic() + within
    while time.monotonic() < until:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.05)
    return False


def ended(pid: int) -> None:
    """Ends a controller this suite started, however it detached."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, sig)
        if _gone(pid, 10):
            return


@contextlib.contextmanager
def controlled(*, timeout: float = 30.0) -> Generator[Controlled]:
    """A real `coganchor controller` on a socket of the test's own, and a session with it.

    Started as the daemon side starts it, `coganchor controller --socket S --record R`, under
    the test's own `TMPDIR` and XDG directories, and inheriting its `PATH` (so the fakes of
    :func:`fakes`, made first, are what it finds); `session.hello` has been answered. A build
    of `coganchor` that has no controller mode skips the test, saying so.
    """
    place = Path(tempfile.mkdtemp(prefix="c"))
    path, record = place / "c.sock", place / "coganchor.json"
    # A file, not a pipe: a controller that detaches keeps writing to it after its starter is
    # gone, and nothing here would be reading a pipe by then.
    log = place / "controller.log"
    with log.open("wb") as written:
        starter = subprocess.Popen(
            [
                str(binary.here()),
                *("controller", "--socket", str(path), "--record", str(record)),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=written,
        )
    until = time.monotonic() + timeout
    while True:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(str(path))
            break
        except OSError:
            sock.close()
            if starter.poll() not in (None, 0) or time.monotonic() > until:
                stopped(starter)
                said = log.read_text(errors="replace")
                if "controller" in said and (
                    "unrecognized" in said or "invalid" in said
                ):
                    pytest.skip("this coganchor has no `controller` mode yet")
                raise AssertionError(
                    f"coganchor controller never listened: {said}"
                ) from None
            time.sleep(0.05)
    session = Controlled(sock)
    session.start()
    try:
        session.greeted = session.send(
            "session.hello",
            {"protocol": PROTOCOL, "client": {"name": "tests", "kind": "cli"}},
            timeout=timeout,
        )
        session.pid = int(session.greeted["pid"])
        yield session
    finally:
        session.close()
        if session.pid:
            ended(session.pid)
        stopped(starter)
