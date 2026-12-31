"""Humanize's own env drivers, each served by a process of its own, over the wire.

What each reaches is a stand-in that runs commands here: a docker daemon that keeps its
containers as files (:data:`DAEMON`), a swarm, a cluster, an ssh host and Apple's `container`.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import pytest

from hmz.drivers.envdriving import finding
from tests.support import doubles_anchor as doubles

from .envdriver_process import Owner, lives, request, until

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

BUILTINS = ("apple-container", "docker", "local", "slurm", "ssh", "swarm")

#: Goes before the `docker` of :func:`doubles.fakes`, whose containers it lists: `ps`, and
#: `inspect` of several. While a test holds the daemon, `run --detach` makes no container and
#: `rm` removes none. Where a test has its GPUs stuck, a `run` of `nvidia-smi` is a container
#: there from a moment after it is asked for until it is removed; and where it has GPUs that
#: answer, one that says each it is given.
DAEMON = """#!{python}
import json, os, pathlib, sys, time
kept = pathlib.Path(os.environ["FAKE_CONTAINERS"])
args = sys.argv[1:]
while args and args[0] in ("--host", "-H"):
    args = args[2:]
made = {{}}
for one in kept.glob("*.json"):
    try:
        said = json.loads(one.read_text())
    except (OSError, ValueError):
        continue
    made[said["Id"]] = said
if args[0] == "ps":
    given = zip(args, args[1:])
    wanted = [one.removeprefix("label=") for flag, one in given if flag == "--filter"]
    for id_, one in made.items():
        labels = one["Config"]["Labels"]
        if all(
            key in labels and (not equals or labels[key] == value)
            for key, equals, value in (each.partition("=") for each in wanted)
        ):
            print(id_)
    sys.exit(0)
if args[0] == "inspect" and args[1] != "--type":
    print(json.dumps([made[one] for one in args[1:] if one in made]))
    sys.exit(0)
stuck = os.path.exists(os.environ["FAKE_HELD"] + ".stuck")
if stuck and args[0] == "run" and "nvidia-smi" in args:
    name = args[args.index("--name") + 1]
    at = kept / (name + ".json")
    time.sleep(0.1)
    whole = pathlib.Path(f"{{os.environ['FAKE_HELD']}}.{{name}}")
    labels = dict(
        said.split("=", 1) for flag, said in zip(args, args[1:]) if flag == "--label"
    )
    said = {{"Id": name, "Name": "/" + name, "Config": {{"Labels": labels}}}}
    whole.write_text(json.dumps(said))
    whole.rename(at)
    while at.exists():
        time.sleep(0.01)
    sys.exit(137)
answering = pathlib.Path(os.environ["FAKE_HELD"] + ".gpus")
if answering.exists() and args[0] == "run" and "nvidia-smi" in args:
    given = [one for one in args if one.startswith("nvidia.com/gpu=")]
    for index, uuid in json.loads(answering.read_text()).items():
        if not given or f"nvidia.com/gpu={{index}}" in given:
            print(f"{{index[-1]}}, {{uuid}}")
    sys.exit(0)
if args[:2] == ["run", "--detach"] or args[0] == "rm":
    with open(os.environ["FAKE_HELD"] + ".seen", "a") as seen:
        print(args[0], file=seen)
    while os.path.exists(os.environ["FAKE_HELD"]):
        time.sleep(0.01)
os.execv({real!r}, ["docker", *sys.argv[1:]])
"""


#: Goes before a stand-in: it holds, refuses, or never ends, what a test has it.
BETWEEN = """#!{python}
import os, pathlib, subprocess, sys, time
at = pathlib.Path({at!r})
said = " ".join([{tool!r}, *sys.argv[1:]])
def held():
    try:
        words, after = (at / "held").read_text().splitlines()
    except (OSError, ValueError):
        return "", 0
    return (words, int(after)) if words in said else ("", 0)
def told(what):
    try:
        return any(one in said for one in (at / what).read_text().splitlines())
    except OSError:
        return False
with (at / "said").open("a") as log:
    print(said, file=log)
words, after = held()
if words and sum(
    words in one for one in (at / "said").read_text().splitlines()
) > after:
    (at / "holding").touch()
    while held()[0]:
        time.sleep(0.01)
if told("refused"):
    sys.exit("the daemon is busy")
if told("stuck"):
    with (at / "pids").open("a") as pids:
        print(os.getpid(), file=pids)
    while True:
        time.sleep(0.05)
if told("failed"):
    subprocess.run([{real!r}, *sys.argv[1:]], check=True)
    sys.exit("it did not start")
if told("lingering"):
    subprocess.run([{real!r}, *sys.argv[1:]], check=True)
    (at / "holding").touch()
    while told("lingering"):
        time.sleep(0.01)
    sys.exit()
os.execv({real!r}, [{tool!r}, *sys.argv[1:]])
"""


class Between:
    """What stands before a platform's commands, and may keep each from it."""

    def __init__(self, at: Path) -> None:
        self.at = at

    def refuses(self, *said: str) -> None:
        """Has each command holding any of these words fail, until :meth:`relents`."""
        (self.at / "refused").write_text("\n".join(said) + "\n")

    def holds(self, said: str, after: int = 0) -> None:
        """Has each command holding these words wait, but for the first so many.

        Those held for other words go on.
        """
        (self.at / "holding").unlink(missing_ok=True)
        (self.at / "new").write_text(f"{said}\n{after}\n")
        (self.at / "new").replace(self.at / "held")

    def fails(self, said: str) -> None:
        """Has each command holding these words do what it does, and fail, until it relents."""
        (self.at / "failed").write_text(f"{said}\n")

    def lingers(self, said: str) -> None:
        """Has each command holding these words do what it does, and not end until let go."""
        (self.at / "holding").unlink(missing_ok=True)
        (self.at / "lingering").write_text(f"{said}\n")

    def is_holding(self) -> bool:
        return (self.at / "holding").exists()

    def lets_go(self) -> None:
        for one in ("held", "lingering"):
            (self.at / one).unlink(missing_ok=True)

    def relents(self) -> None:
        for one in ("refused", "failed"):
            (self.at / one).unlink(missing_ok=True)

    def sticks(self, said: str) -> None:
        """Has each command holding these words never end."""
        (self.at / "stuck").write_text(f"{said}\n")

    def pids(self) -> list[int]:
        """The commands that never end."""
        held = self.at / "pids"
        return [int(one) for one in held.read_text().split()] if held.exists() else []


type Stands = Callable[..., Between]


@pytest.fixture
def stands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Stands]:
    """Puts a :class:`Between` before the commands `PATH` names now."""
    made = Between(tmp_path / "between")

    def puts(*tools: str) -> Between:
        made.at.mkdir()
        for tool in tools:
            real = shutil.which(tool)
            assert real is not None
            assert Path(real).is_relative_to(tmp_path)
            (made.at / tool).write_text(
                BETWEEN.format(
                    python=sys.executable, at=str(made.at), tool=tool, real=real
                )
            )
            (made.at / tool).chmod(0o755)
        monkeypatch.setenv("PATH", f"{made.at}{os.pathsep}{os.environ['PATH']}")
        return made

    yield puts
    for pid in made.pids():
        if lives(pid):
            os.kill(pid, signal.SIGKILL)


class Daemon:
    """A docker daemon of eight CPUs, and the containers it runs."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.fakes = doubles.fakes(tmp_path, monkeypatch)
        self.hold = tmp_path / "held"
        first = tmp_path / "daemon-bin"
        first.mkdir()
        # Under a name of its own, `docker` being what the stand-in answers as.
        (first / "docker").write_text(
            DAEMON.format(python=sys.executable, real=str(self.fakes.bin / "docker"))
        )
        (first / "docker").chmod(0o755)
        monkeypatch.setenv("PATH", f"{first}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_CONTAINERS", str(self.fakes.kept))
        monkeypatch.setenv("FAKE_HELD", str(self.hold))
        said = {"ServerVersion": "27.0", "NCPU": 8, "MemTotal": 16 << 30}
        self.fakes.answer("info", json.dumps(said))

    def runs(self, name: str, labels: dict[str, str]) -> None:
        """Has it run a container already."""
        said = {
            "Id": f"cid-{name}",
            "Name": f"/{name}",
            "Config": {"Labels": labels},
            "State": {"Status": "running"},
        }
        (self.fakes.kept / f"{name}.json").write_text(json.dumps(said))

    def names(self) -> list[str]:
        return self.fakes.containers()

    def lists_gpus(self, *names: str, stuck: bool = True) -> None:
        """Has it list GPUs by name, whose every `nvidia-smi` never ends where `stuck`."""
        listed = [{"Source": "cdi", "ID": f"nvidia.com/gpu={one}"} for one in names]
        said = {"ServerVersion": "27.0", "NCPU": 8, "MemTotal": 16 << 30}
        self.fakes.answer("info", json.dumps({**said, "DiscoveredDevices": listed}))
        if stuck:
            Path(f"{self.hold}.stuck").touch()

    def answers_gpus(self, gpus: dict[str, str]) -> None:
        """Has its `nvidia-smi` say these GPUs, each by its name; or fail, with none."""
        answering = Path(f"{self.hold}.gpus")
        if gpus:
            answering.write_text(json.dumps(gpus))
        else:
            answering.unlink()

    def labels(self, name: str) -> dict[str, str]:
        said = json.loads((self.fakes.kept / f"{name}.json").read_text())
        return said["Config"]["Labels"]


@pytest.fixture
def daemon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Daemon:
    return Daemon(tmp_path, monkeypatch)


type Starts = Callable[..., Owner]


@pytest.fixture
def starts(tmp_path: Path) -> Iterator[Starts]:
    """Starts the process of one of Humanize's own drivers, and says its hello."""
    owners: list[Owner] = []

    def start(id_: str, **said: Any) -> Owner:
        owner = Owner(tmp_path / f"stderr-{len(owners)}", **said)
        owners.append(owner)
        owner.hello(_root(id_), id_, _object(id_))
        return owner

    yield start
    for owner in owners:
        owner.kill()


def _root(id_: str) -> Path:
    (root,) = [
        one.parent
        for one in finding.builtin().glob("*/hmz.toml")
        if tomllib.loads(one.read_text())["id"] == id_
    ]
    return root


def _object(id_: str) -> str:
    return tomllib.loads((_root(id_) / "hmz.toml").read_text())["driver"]["object"]


@pytest.fixture
def living() -> Iterator[int]:
    """The pid of a process that lives through the test."""
    process = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    yield process.pid
    process.kill()
    process.wait()


@pytest.fixture
def dead() -> int:
    """The pid of a process that is gone."""
    process = subprocess.Popen(["true"])
    process.wait()
    return process.pid


def _work(tmp_path: Path) -> str:
    at = tmp_path / "work"
    at.mkdir(exist_ok=True)
    return str(at)


# ------------------------------------------------------------------------- each of them


@pytest.mark.parametrize(
    ("id_", "fields", "can"),
    [
        ("apple-container", {"image", "cpus", "memory"}, ["sweep"]),
        ("docker", {"endpoint", "container", "gpus"}, ["sweep"]),
        ("local", set[str](), []),
        ("slurm", {"partition", "max_wait", "via"}, ["sweep"]),
        ("ssh", {"host", "port", "identity_file"}, ["discover", "address"]),
        ("swarm", {"endpoint", "nodes", "gpu_resource"}, ["sweep"]),
    ],
)
def test_each_is_served(
    starts: Starts, id_: str, fields: set[str], can: list[str]
) -> None:
    """REQ-ENVDRV-005, REQ-ENVDRV-008, REQ-ENVDRV-019."""
    with starts(id_) as owner:
        said = owner.call("driver.info")
        assert owner.call("driver.prepare") == {}
        defaults = {"name": "m"} if id_ != "ssh" else {"name": "m", "host": "far"}
        assert owner.call("env.validate", config=defaults) == {}
        refused = owner.refused("env.validate", config={**defaults, "colour": "red"})
        assert owner.call("env.unfenced", config=defaults) == {"unfenced": None}

    assert said["id"] == id_
    assert said["capabilities"] == can
    form = said["config_schema"]["properties"]
    assert fields <= form.keys()
    assert form["name"]["readOnly"] is True
    assert all("label" in form[one] and "order" in form[one] for one in fields)
    assert refused.kind == "EnvUnavailable"
    assert "colour" in refused.message


def test_this_machine_is_opened_as_itself(starts: Starts) -> None:
    here = {"name": ""}
    with starts("local") as owner:
        assert owner.call("env.check", config=here)["ok"] is True
        box = owner.call(
            "env.open", config=here, request=request(machine="", workdir="~/x")
        )
        assert (box["target"], box["workdir"], box["managed"]) == (
            "local",
            "~/x",
            False,
        )
        # What it has is not said, which is not that it has nothing.
        assert "resources" not in box
        assert owner.call("env.close", sandbox=box) == {}


def test_an_ssh_host_is_reached_found_and_addressed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, starts: Starts
) -> None:
    fakes = doubles.fakes(tmp_path, monkeypatch)
    config = tmp_path / "config"
    config.write_text("Host near far\n  User me\nHost *\n  Port 22\n")
    with starts("ssh") as owner:
        there = owner.call("env.address", address="me@far:2222")
        assert (there["name"], there["host"], there["port"]) == ("", "far", 2222)
        assert (
            owner.refused("env.address", address="-oProxy=x").kind == "EnvUnavailable"
        )

        box = owner.call("env.open", config=there, request=request(machine=""))
        assert box["target"].startswith("ssh://me@far:2222")
        assert box["managed"] is False
        said = owner.call("env.check", config=there)
        assert said["ok"] is True
        assert said["details"]["home"] == str(fakes.home)
        assert said["resources"]["cpu_count"] > 0

        found = owner.call("env.discover", source=str(config))["machines"]
        assert [one["name"] for one in found] == ["near", "far"]
        # What is found is a machine's settings as they are.
        assert owner.call("env.validate", config=found[0]) == {}

        fakes.fail(monkeypatch, "ssh", "no route")
    with starts("ssh") as owner:
        said = owner.call("env.check", config=there)
        assert (said["ok"], said["message"]) == (False, "no route")


# ------------------------------------------------------------------------------- docker


def test_a_container_is_its_owners(
    tmp_path: Path, daemon: Daemon, starts: Starts, living: int, dead: int
) -> None:
    """REQ-ENVDRV-014, REQ-ENVDRV-015, REQ-ENVDRV-021."""
    machine = {"name": "m"}
    asked = request(workdir=_work(tmp_path), cpu_count=2)
    first = starts("docker", pid=living)
    box = first.call("env.open", config=machine, request=asked)

    (name,) = daemon.names()
    marks = daemon.labels(name)
    assert marks["humanize.pid"] == str(living) != str(first.process.pid)
    assert marks["humanize"] == str(os.getuid())
    assert marks["humanize.host"] == socket.gethostname()
    assert box["target"].startswith(f"docker://{name}")
    assert box["resources"] == {"cpu_count": 2, "gpu_count": 0, "gpu_memory": 0}

    # Its process crashed, and its owner lives: it is swept by nobody.
    first.kill()
    with starts("docker") as other:
        assert other.call("env.sweep", config=machine) == {}
        assert daemon.names() == [name]
        # And another process of the driver takes it down for its owner.
        assert other.call("env.close", sandbox=box) == {}
        assert daemon.names() == []

        daemon.runs("left", {**marks, "humanize.pid": str(dead)})
        assert other.call("env.sweep", config={"name": "other"}) == {}
        assert daemon.names() == ["left"]
        assert other.call("env.sweep", config=machine) == {}
        assert daemon.names() == []


def test_a_sweep_takes_down_what_a_dead_run_left_and_nothing_else(
    daemon: Daemon, starts: Starts, dead: int, living: int
) -> None:
    """INV-ENVDRV-004, REQ-ENVDRV-015: 160 containers of random labels."""
    seed = random.randrange(1 << 32)  # noqa: S311
    rng = random.Random(seed)  # noqa: S311
    me, here = str(os.getuid()), socket.gethostname()
    with starts("docker") as owner:
        for _ in range(8):
            stay: list[str] = []
            for at in range(20):
                user = rng.choice((me, me, me, str(os.getuid() + 1), "", "me"))
                host = rng.choice((here, here, here, f"{here}2", ""))
                pid = rng.choice((dead, dead, living, os.getpid(), 1, "", "x", -1, 0))
                provider = rng.choice(("m", "m", "m", "n"))
                marks = {
                    "humanize": user,
                    "humanize.host": host,
                    "humanize.pid": str(pid),
                    "humanize.provider": provider,
                }
                for missing in rng.sample(sorted(marks), rng.choice((0, 0, 0, 1))):
                    del marks[missing]
                name = f"box-{at}"
                daemon.runs(name, marks)
                left = {
                    "humanize": me,
                    "humanize.host": here,
                    "humanize.pid": str(dead),
                    "humanize.provider": "m",
                }
                if marks != left:
                    stay.append(name)
            owner.call("env.sweep", config={"name": "m"})
            assert daemon.names() == sorted(stay), f"seed {seed}"


def test_the_last_gpu_goes_to_one_of_two_runs(
    tmp_path: Path, daemon: Daemon, starts: Starts, living: int
) -> None:
    """REQ-ENVDRV-016, REQ-ENVDRV-010."""
    machine = {"name": "m", "gpus": ["0"]}
    pids = (os.getpid(), living)
    owners = [starts("docker", pid=pid) for pid in pids]
    for owner in owners:
        owner.call("driver.info")
    asked = [
        owner.asks(
            "env.open",
            config=machine,
            request=request(f"run-{at}", workdir=_work(tmp_path), gpu_count=1),
        )
        for at, owner in enumerate(owners)
    ]
    for one in asked:
        assert one.answered.wait(60)

    (name,) = daemon.names()
    ((at, won),) = [each for each in enumerate(asked) if "result" in each[1].said]
    assert won.answer()["resources"]["gpu_count"] == 1
    refused = asked[1 - at].refusal()
    assert (refused.code, refused.kind) == (409, "ResourceUnmet")
    assert name in refused.message
    assert str(pids[at]) in refused.message
    assert daemon.labels(name)["humanize.gpus"] == "0"
    for owner in owners:
        owner.ended()
    assert daemon.names() == []


@pytest.mark.parametrize(
    ("listed", "gpus", "given"),
    [
        ([], ["0"], "GPU-a"),
        (["0"], ["GPU-a"], "0"),
        (["0", "1"], ["1", "GPU-b"], "1"),
        (["gpu0"], ["GPU-a"], "gpu0"),
    ],
    ids=["by index", "by uuid", "by both", "by uuid of a name"],
)
def test_a_gpu_held_under_another_name_is_not_given_again_when_none_answers(
    tmp_path: Path,
    daemon: Daemon,
    starts: Starts,
    living: int,
    listed: list[str],
    gpus: list[str],
    given: str,
) -> None:
    """Which GPU a container holds is not known then, so none it may be is free."""
    daemon.lists_gpus(*listed, stuck=False)
    daemon.answers_gpus({one: f"GPU-{'ab'[int(one[-1])]}" for one in listed or ["0"]})
    machine = {"name": "m", "gpus": gpus}
    first, second = starts("docker"), starts("docker", pid=living)
    asked = request("one", workdir=_work(tmp_path), gpu_count=1)
    first.call("env.open", config=machine, request=asked)
    (name,) = daemon.names()
    assert daemon.labels(name)["humanize.gpus"] == given

    daemon.answers_gpus({})
    asked = request("two", workdir=_work(tmp_path), gpu_count=1)
    refused = second.asks("env.open", config=machine, request=asked).refusal()
    assert (refused.code, refused.kind) == (409, "ResourceUnmet")
    assert f"GPU {given} held by {name}" in refused.message
    assert daemon.names() == [name]


def test_a_gpu_nobody_holds_is_given_though_none_answers(
    tmp_path: Path, daemon: Daemon, starts: Starts, living: int
) -> None:
    """As every GPU that is told apart from those held by its own name."""
    daemon.lists_gpus("0", "1", stuck=False)
    daemon.answers_gpus({"0": "GPU-a", "1": "GPU-b"})
    held: list[str] = []
    for at, pid in enumerate((os.getpid(), living)):
        asked = request(f"run-{at}", workdir=_work(tmp_path), gpu_count=1)
        starts("docker", pid=pid).call("env.open", config={"name": "m"}, request=asked)
        held = [daemon.labels(one)["humanize.gpus"] for one in daemon.names()]
        if at == 0:
            daemon.answers_gpus({})
    assert sorted(held) == ["0", "1"]


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_a_container_given_up_as_it_starts_is_taken_down(
    tmp_path: Path, daemon: Daemon, starts: Starts, ends: str
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    machine = {"name": "m"}
    asked = request(workdir=_work(tmp_path))
    with starts("docker") as owner:
        daemon.hold.touch()
        opening = owner.asks("env.open", config=machine, request=asked)
        until(lambda: Path(f"{daemon.hold}.seen").exists())
        if ends == "cancel":
            opening.cancel()
            # The daemon is making it still, so it is no time to say it is gone.
            assert not opening.answered.wait(0.3)
            daemon.hold.unlink()
            assert opening.refusal().kind == "Cancelled"
            assert daemon.names() == []
            box = owner.call("env.open", config=machine, request=asked)
            assert box.get("managed", True) is True
            assert len(daemon.names()) == 1
        else:
            owner.ends_input()
            daemon.hold.unlink()
            assert owner.process.wait(30) == 0
    assert daemon.names() == []


def test_one_name_is_one_container_however_many_ask(
    tmp_path: Path, daemon: Daemon, starts: Starts
) -> None:
    """REQ-ENVDRV-020."""
    with starts("docker") as owner:
        asked = [
            owner.asks(
                "env.open",
                config={"name": "m"},
                request=request(workdir=_work(tmp_path)),
            )
            for _ in range(4)
        ]
        boxes = [one.answer() for one in asked]
        assert len(daemon.names()) == 1
        assert all(one == boxes[0] for one in boxes)
        others = owner.asks(
            "env.open",
            config={"name": "m"},
            request=request("two", workdir=_work(tmp_path)),
        )
        assert others.answer()["handle"] != boxes[0]["handle"]
        assert len(daemon.names()) == 2
    # The input ended, and with it what was opened.
    assert daemon.names() == []


#: An owner: it has a sandbox opened, writes its driver's pid and waits to be killed.
OWNING = """
import json, os, subprocess, sys, time
root, object_, workdir, says = sys.argv[1:]
driver = subprocess.Popen(
    [sys.executable, "-EPm", "hmz.drivers"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True,
)
def call(id_, method, **params):
    said = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params}
    driver.stdin.write(json.dumps(said).encode() + b"\\n")
    driver.stdin.flush()
    return json.loads(driver.stdout.readline())
call(1, "driver.hello", protocol="1",
     owner={"pid": os.getpid(), "started": "2026-01-01T00:00:00Z"},
     plugin={"id": "docker", "root": root, "format": "0", "object": object_})
call(2, "env.open", config={"name": "m"},
     request={"name": "a", "machine": "m", "role": "", "workdir": workdir})
with open(says + ".new", "w") as said:
    said.write(str(driver.pid))
os.rename(says + ".new", says)
# Not one `wait`: a SIGINT that comes just before its `waitpid` is only heeded once that returns.
while driver.poll() is None:
    time.sleep(0.05)
"""


@pytest.mark.parametrize("sent", ["SIGKILL", "SIGINT"])
def test_the_container_of_an_owner_that_is_killed_goes_with_it(
    tmp_path: Path, daemon: Daemon, sent: str
) -> None:
    """REQ-ENVDRV-020, REQ-ENVDRV-007."""
    says = tmp_path / "driver-pid"
    words = [str(_root("docker")), _object("docker"), _work(tmp_path), str(says)]
    owner = subprocess.Popen(
        [sys.executable, "-c", OWNING, *words], start_new_session=True
    )
    try:
        until(says.exists)
        driver = int(says.read_text())
        assert len(daemon.names()) == 1
        # As a terminal does it: the whole group, which the driver's process is not of.
        os.killpg(owner.pid, signal.Signals[sent])
        owner.wait(30)
        until(lambda: daemon.names() == [])
        until(lambda: not lives(driver))
    finally:
        if owner.poll() is None:
            os.killpg(owner.pid, signal.SIGKILL)
            owner.wait()


def test_a_docker_machine_is_checked_and_its_settings_held_to(
    daemon: Daemon, starts: Starts
) -> None:
    """REQ-ENVDRV-019."""
    with starts("docker") as owner:
        said = owner.call("env.check", config={"name": "m", "cpus": 99})
        assert said["details"]["version"] == "27.0"
        assert said["resources"]["cpu_count"] == 8
        assert said["details"]["short"] == ["it is to hand out 99 CPUs and has 8"]
        twice = {"name": "m", "gpus": ["0", "0"]}
        refused = owner.refused("env.validate", config=twice)
        assert refused.kind == "EnvUnavailable"
        assert "duplicate GPU specified" in refused.message
    assert not Path(f"{daemon.hold}.seen").exists()


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_a_check_given_up_leaves_no_container_on_a_gpu(
    daemon: Daemon, starts: Starts, ends: str
) -> None:
    """REQ-ENVDRV-012."""
    daemon.lists_gpus("0", "1")
    with starts("docker") as owner:
        checking = owner.asks("env.check", config={"name": "m"})
        until(lambda: len(daemon.names()) == 2)
        if ends == "cancel":
            checking.cancel()
            # Long before the containers would be given up on by themselves.
            assert checking.refusal(10).kind == "Cancelled"
            assert daemon.names() == []
        else:
            owner.ends_input()
            assert owner.process.wait(10) == 0
    assert daemon.names() == []


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_a_sweep_given_up_is_over_before_it_is_answered(
    tmp_path: Path, daemon: Daemon, starts: Starts, dead: int, ends: str
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-016."""
    marks = {
        "humanize": str(os.getuid()),
        "humanize.host": socket.gethostname(),
        "humanize.pid": str(dead),
        "humanize.provider": "m",
    }
    for name in ("one", "two"):
        daemon.runs(name, marks)
    daemon.hold.touch()
    with starts("docker") as owner, starts("docker") as other:
        sweeping = owner.asks("env.sweep", config={"name": "m"})
        until(lambda: Path(f"{daemon.hold}.seen").exists())
        if ends == "cancel":
            sweeping.cancel()
        else:
            owner.ends_input()
        # The machine is held still by what is being removed of it.
        opening = other.asks(
            "env.open", config={"name": "m"}, request=request(workdir=_work(tmp_path))
        )
        assert not sweeping.answered.wait(0.5)
        assert owner.process.poll() is None
        assert "run" not in Path(f"{daemon.hold}.seen").read_text()
        daemon.hold.unlink()
        if ends == "cancel":
            assert sweeping.refusal().kind == "Cancelled"
        else:
            assert owner.process.wait(30) == 0
        assert opening.answer()["target"].startswith("docker://humanize-m-box-")


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_an_open_given_up_as_it_asks_after_gpus_leaves_no_container(
    tmp_path: Path, daemon: Daemon, starts: Starts, ends: str
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    daemon.lists_gpus("0", "1")
    asked = request(workdir=_work(tmp_path), gpu_count=1)
    with starts("docker") as owner:
        opening = owner.asks("env.open", config={"name": "m"}, request=asked)
        until(lambda: len(daemon.names()) == 2)
        if ends == "cancel":
            opening.cancel()
            assert opening.refusal(10).kind == "Cancelled"
        else:
            owner.ends_input()
            assert owner.process.wait(10) == 0
        assert daemon.names() == []
    # Nor was one started for whoever gave it up.
    assert "run" not in Path(f"{daemon.hold}.seen").read_text()


@pytest.mark.parametrize("method", ["env.check", "env.open"])
def test_what_asks_after_gpus_is_swept_once_its_owner_is_gone(
    tmp_path: Path, daemon: Daemon, starts: Starts, dead: int, method: str
) -> None:
    """REQ-ENVDRV-014, REQ-ENVDRV-015."""
    daemon.lists_gpus("0", "1")
    machine = {"name": "m"}
    asked = {"request": request(workdir=_work(tmp_path), gpu_count=1)}
    first = starts("docker", pid=dead)
    first.asks(method, config=machine, **(asked if method == "env.open" else {}))
    until(lambda: len(daemon.names()) == 2)
    marks = daemon.labels(daemon.names()[0])
    assert marks["humanize.pid"] == str(dead)
    first.kill()

    with starts("docker") as other:
        assert other.call("env.sweep", config={"name": "other"}) == {}
        assert len(daemon.names()) == 2
        assert other.call("env.sweep", config=machine) == {}
        assert daemon.names() == []


def test_what_asks_after_gpus_is_no_container_of_the_machines(
    tmp_path: Path, daemon: Daemon, starts: Starts, living: int
) -> None:
    """REQ-ENVDRV-016."""
    daemon.lists_gpus("0")
    machine = {"name": "m", "max_containers": 1}
    asking = starts("docker", pid=living)
    asking.asks("env.check", config=machine)
    until(lambda: len(daemon.names()) == 1)
    with starts("docker") as owner:
        asked = request(workdir=_work(tmp_path))
        box = owner.call("env.open", config=machine, request=asked)
        assert box["target"].startswith("docker://humanize-m-box-")


# ---------------------------------------- what a platform refuses, or never answers


class Platform:
    """One of the platforms, with what stands before its commands."""

    #: The commands of each, and the words that take one of its sandboxes down.
    TOOLS: ClassVar = {
        "docker": (("docker",), "rm --force"),
        "swarm": (("docker",), "service rm"),
        "slurm": (("scancel", "squeue", "sinfo"), "scancel"),
        "apple-container": (("container",), "delete --force"),
    }

    def __init__(
        self,
        id_: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        stands: Stands,
    ) -> None:
        self._held: Path | None = None
        self._kept: Path | None = None
        self.id = id_
        if id_ == "docker":
            daemon = Daemon(tmp_path, monkeypatch)
            self.fakes, self._names, self._held = (
                daemon.fakes,
                daemon.names,
                daemon.hold,
            )
            self._kept = daemon.fakes.kept
        elif id_ == "swarm":
            self.fakes = doubles.swarm(tmp_path, monkeypatch)
            self._names = self.fakes.services
        elif id_ == "slurm":
            self.fakes = doubles.slurm(tmp_path, monkeypatch)
            self._names = self._jobs
            self._pending = tmp_path / "fake-slurm" / "pending"
        else:
            mac = Mac(tmp_path, monkeypatch)
            self.fakes, self._names, self._held = mac.fakes, mac.names, mac.hold
            self._kept = mac.kept
        tools, self.removing = self.TOOLS[id_]
        self._squeue = shutil.which("squeue")
        self.between = stands(*tools)

    def _jobs(self) -> list[str]:
        assert self._squeue is not None
        said = subprocess.run(
            [self._squeue], capture_output=True, text=True, check=True
        )
        return [one.partition("|")[0] for one in said.stdout.splitlines()]

    def names(self) -> list[str]:
        """The sandboxes that are up."""
        return self._names()

    def goes(self, name: str) -> None:
        """Takes a container away, telling nobody."""
        assert self._kept is not None
        (self._kept / f"{name}.json").unlink()

    def holds(self) -> None:
        """Has what is opened from here on wait to be up."""
        if self._held is not None:
            self._held.touch()
        elif self.id == "swarm":
            self.fakes.hold()
        else:
            self._pending.touch()

    def is_opening(self) -> bool:
        """Whether one is waiting so."""
        if self._held is not None:
            return Path(f"{self._held}.seen").exists()
        return self.names() != []

    def lets_go(self) -> None:
        if self._held is not None:
            self._held.unlink()


@pytest.fixture(params=list(Platform.TOOLS))
def platform(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stands: Stands,
) -> Platform:
    return Platform(request.param, tmp_path, monkeypatch, stands)


#: Says on standard error each module of Humanize's that is imported.
_SAYS_IMPORTS = """
import sys
class Says:
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] == "hmz":
            print("imports:", name, file=sys.stderr, flush=True)
sys.meta_path.insert(0, Says())
"""


def _no_controller(owner: Owner) -> None:
    """Holds a driver's process to having started none, nor had what does."""
    said = [one.partition("imports: ")[2] for one in owner.log().splitlines()]
    assert "hmz.envdrivers" in said
    assert [one for one in said if one.startswith("hmz.coganchor")] == []
    places = Path(os.environ["XDG_RUNTIME_DIR"]), Path(os.environ["TMPDIR"])
    for place in places:
        assert [*place.rglob("coganchor*.sock")] == []


def test_a_machine_is_brought_up_and_taken_down_without_the_controller(
    tmp_path: Path, platform: Platform, starts: Starts
) -> None:
    """Its driver neither connects to it nor starts it."""
    with starts(platform.id, before=_SAYS_IMPORTS) as owner:
        owner.call("driver.info")
        box = owner.call(
            "env.open", config={"name": "m"}, request=request(workdir=_work(tmp_path))
        )
        assert len(platform.names()) == 1
        assert owner.call("env.close", sandbox=box) == {}
    _no_controller(owner)


def test_an_ssh_host_is_answered_for_without_the_controller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, starts: Starts
) -> None:
    """One that cannot be reached is answered, not looked at."""
    fakes = doubles.fakes(tmp_path, monkeypatch)
    there = {"name": "far", "host": "far"}
    with starts("ssh", before=_SAYS_IMPORTS) as owner:
        assert owner.call("env.check", config=there)["ok"] is True
    _no_controller(owner)
    fakes.fail(monkeypatch, "ssh", "no route")
    with starts("ssh", before=_SAYS_IMPORTS) as owner:
        box = owner.call("env.open", config=there, request=request(machine="far"))
        assert box["target"].startswith("ssh://far")
    _no_controller(owner)


def test_a_sandbox_that_is_not_removed_is_told_of_and_closed_again(
    tmp_path: Path, platform: Platform, starts: Starts
) -> None:
    """REQ-ENVDRV-020: `env.close` says that the machine may still be up."""
    machine = {"name": "m"}
    with starts(platform.id) as owner:
        asked = request(workdir=_work(tmp_path))
        box = owner.call("env.open", config=machine, request=asked)
        (name,) = platform.names()
        platform.between.refuses(platform.removing)

        refused = owner.refused("env.close", sandbox=box)

        assert refused.kind == "EnvConnectionError"
        assert name in refused.message
        assert "the daemon is busy" in refused.message
        assert platform.names() == [name]
        platform.between.relents()
        assert owner.call("env.close", sandbox=box) == {}
        until(lambda: platform.names() == [], 10)
        # One that is gone already is closed.
        assert owner.call("env.close", sandbox=box) == {}


@pytest.mark.parametrize("ends", ["by itself", "end of input"])
def test_a_sandbox_a_cancelled_open_could_not_remove_is_removed_later(
    tmp_path: Path, platform: Platform, starts: Starts, ends: str
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    platform.holds()
    platform.between.refuses(platform.removing)
    with starts(platform.id) as owner:
        opening = owner.asks(
            "env.open", config={"name": "m"}, request=request(workdir=_work(tmp_path))
        )
        until(platform.is_opening)
        opening.cancel()
        platform.lets_go()

        # What a cancelled call may be answered, and why it is not down is told the log.
        assert opening.refusal().kind == "Cancelled"
        (name,) = platform.names()
        until(lambda: "is still up" in owner.log())
        (told,) = [one for one in owner.log().splitlines() if "is still up" in one]
        assert name in told
        assert "the daemon is busy" in told
        platform.between.relents()
        if ends == "by itself":
            until(lambda: platform.names() == [], 20)
    until(lambda: platform.names() == [], 10)


def _fails(platform: Platform) -> None:
    """Has whatever is opened come up, and then fail by itself."""
    if platform.id == "slurm":
        platform.holds()  # Until it is over the time a job may wait.
        platform.between.refuses(platform.removing)
    else:
        swarms = ["service ps"] if platform.id == "swarm" else []
        platform.between.fails("run --detach")
        platform.between.refuses(platform.removing, *swarms)


def test_a_cancel_read_as_a_failed_open_removes_its_sandbox_loses_none(
    tmp_path: Path, platform: Platform, starts: Starts
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    machine: dict[str, Any] = {"name": "m"}
    if platform.id == "slurm":
        machine["max_wait"] = 1
    _fails(platform)
    # The first is the sandbox's own, but for a job's, and the next what is waited for.
    platform.between.holds(platform.removing, after=0 if platform.id == "slurm" else 1)
    with starts(platform.id) as owner:
        opening = owner.asks(
            "env.open", config=machine, request=request(workdir=_work(tmp_path))
        )
        until(platform.between.is_holding)
        opening.cancel()
        assert not opening.answered.wait(0.5)
        platform.between.lets_go()

        assert opening.refusal().kind == "Cancelled"
        (name,) = platform.names()
        assert "is still up" in owner.log()
        assert name in owner.log()
        platform.between.relents()
    until(lambda: platform.names() == [], 10)


@pytest.mark.parametrize("platform", ["docker", "apple-container"], indirect=True)
def test_what_is_tried_again_is_not_the_next_sandbox_of_its_name(
    tmp_path: Path, platform: Platform, starts: Starts
) -> None:
    """REQ-ENVDRV-020."""
    asked = request(workdir=_work(tmp_path))
    _fails(platform)
    with starts(platform.id) as owner:
        refused = owner.refused("env.open", config={"name": "m"}, request=asked)
        assert refused.kind in ("EnvConnectionError", "EnvUnavailable")
        (name,) = platform.names()
        until(lambda: "is still up" in owner.log())
        # Down after all, though nobody was told.
        platform.goes(name)
        platform.between.relents()
        platform.between.lingers("run --detach")

        opening = owner.asks("env.open", config={"name": "m"}, request=asked)
        until(platform.between.is_holding)
        threading.Event().wait(3)  # Longer than until the first is tried again.
        assert platform.names() == [name]
        platform.between.lets_go()

        box = opening.answer()
        threading.Event().wait(3)
        assert platform.names() == [name]
        assert owner.call("env.close", sandbox=box) == {}
        assert platform.names() == []


@pytest.mark.parametrize("platform", ["docker", "apple-container"], indirect=True)
def test_what_an_open_behind_a_close_leaves_up_is_taken_down(
    tmp_path: Path, platform: Platform, starts: Starts
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    asked = request(workdir=_work(tmp_path))
    with starts(platform.id) as owner:
        box = owner.call("env.open", config={"name": "m"}, request=asked)
        platform.between.holds(platform.removing)
        closing = owner.asks("env.close", sandbox=box)
        until(platform.between.is_holding)
        opening = owner.asks("env.open", config={"name": "m"}, request=asked)
        assert not opening.answered.wait(1)
        platform.between.holds("run --detach")
        assert closing.answer() == {}
        until(platform.between.is_holding)
        platform.between.fails("run --detach")
        platform.between.refuses(platform.removing)
        platform.between.lets_go()

        assert opening.refusal().kind in ("EnvConnectionError", "EnvUnavailable")
        assert len(platform.names()) == 1
        assert "is still up" in owner.log()
        platform.between.relents()
        until(lambda: platform.names() == [], 10)


def test_a_container_is_not_taken_for_the_one_before_it_that_did_not_go(
    tmp_path: Path, daemon: Daemon, stands: Stands, starts: Starts
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    between = stands("docker")
    asked = request(workdir=_work(tmp_path))
    with starts("docker") as owner:
        box = owner.call("env.open", config={"name": "m"}, request=asked)
        (name,) = daemon.names()
        between.refuses("rm --force")
        assert owner.refused("env.close", sandbox=box).kind == "EnvConnectionError"
        # Down after all, though nobody was told.
        kept = daemon.fakes.kept / f"{name}.json"
        kept.unlink()
        between.fails("run --detach")

        refused = owner.refused("env.open", config={"name": "m"}, request=asked)

        assert refused.kind in ("EnvConnectionError", "EnvUnavailable")
        assert "is still up" in owner.log()
        said = json.loads(kept.read_text())
        kept.write_text(json.dumps({**said, "Id": "cid-another"}))
        between.relents()
        until(lambda: daemon.names() == [], 10)


#: Every question of each platform's that a check or a sweep asks, by the words of it.
QUESTIONS = [
    ("docker", "env.check", "docker info"),
    ("docker", "env.sweep", "docker info"),
    ("docker", "env.sweep", "docker ps"),
    ("swarm", "env.check", "docker info"),
    ("swarm", "env.check", "docker node ls"),
    ("swarm", "env.sweep", "docker service ls"),
    ("slurm", "env.check", "sinfo --version"),
    ("slurm", "env.check", "sinfo --noheader"),
    ("slurm", "env.sweep", "squeue"),
    ("apple-container", "env.check", "container system status"),
    ("apple-container", "env.sweep", "container list"),
]


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
@pytest.mark.parametrize(
    ("platform", "method", "question"), QUESTIONS, indirect=["platform"]
)
def test_a_question_that_is_not_answered_is_given_up_with_its_call(
    platform: Platform, starts: Starts, method: str, question: str, ends: str
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    platform.between.sticks(question)
    with starts(platform.id) as owner:
        asking = owner.asks(method, config={"name": "m"})
        until(lambda: platform.between.pids() != [])
        if ends == "cancel":
            asking.cancel()
            assert asking.refusal(5).kind == "Cancelled"
        else:
            owner.ends_input()
            assert owner.process.wait(10) == 0
        (pid,) = platform.between.pids()
        assert not lives(pid)
    # Nor was anything asked after it.
    assert not any("run" in one for one in platform.fakes.calls("docker"))


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_an_open_given_up_at_a_question_is_over_with_it(
    tmp_path: Path, platform: Platform, starts: Starts, ends: str
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-020."""
    questions = {
        "docker": "docker ps",
        "swarm": "docker service ls",
        "slurm": "squeue",
        "apple-container": "container list",
    }
    platform.between.sticks(questions[platform.id])
    with starts(platform.id) as owner:
        opening = owner.asks(
            "env.open", config={"name": "m"}, request=request(workdir=_work(tmp_path))
        )
        until(lambda: platform.between.pids() != [])
        if ends == "cancel":
            opening.cancel()
            assert opening.refusal(5).kind == "Cancelled"
        else:
            owner.ends_input()
            assert owner.process.wait(10) == 0
        (pid,) = platform.between.pids()
        assert not lives(pid)
    assert platform.names() == []


# ------------------------------------------------------- a swarm, a cluster and a Mac


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_a_service_given_up_while_its_task_prepares_is_removed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    starts: Starts,
    living: int,
    ends: str,
) -> None:
    """REQ-ENVDRV-012, REQ-ENVDRV-014, REQ-ENVDRV-020."""
    swarm = doubles.swarm(tmp_path, monkeypatch)
    assert swarm.swarm is not None
    machine = {"name": "m"}
    asked = request(workdir=_work(tmp_path))
    with starts("swarm", pid=living) as owner:
        swarm.hold()
        opening = owner.asks("env.open", config=machine, request=asked)
        until(lambda: swarm.services() != [])
        (service,) = swarm.services()
        spec = json.loads((swarm.swarm / f"{service}.json").read_text())["Spec"]
        assert spec["Labels"]["humanize.pid"] == str(living)
        assert "ok" in owner.call("env.check", config=machine)
        assert not opening.answered.is_set()
        if ends == "cancel":
            opening.cancel()
            assert opening.refusal().kind == "Cancelled"
            assert swarm.services() == []
            swarm.release()
            box = owner.call("env.open", config=machine, request=asked)
            assert len(swarm.services()) == 1
            assert owner.call("env.close", sandbox=box) == {}
        else:
            owner.ends_input()
            assert owner.process.wait(30) == 0
    assert swarm.services() == []


@pytest.mark.parametrize("ends", ["cancel", "end of input"])
def test_a_job_given_up_in_its_queue_is_cancelled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    starts: Starts,
    living: int,
    ends: str,
) -> None:
    """REQ-ENVDRV-005, REQ-ENVDRV-012, REQ-ENVDRV-014, REQ-ENVDRV-020."""
    fakes = doubles.slurm(tmp_path, monkeypatch)
    pending = tmp_path / "fake-slurm" / "pending"
    pending.touch()
    machine = {"name": "m"}
    asked = request(workdir=_work(tmp_path))

    def jobs() -> list[str]:
        said = subprocess.run(
            [str(fakes.bin / "squeue")], capture_output=True, text=True, check=True
        )
        return said.stdout.splitlines()

    with starts("slurm", pid=living) as owner:
        opening = owner.asks("env.open", config=machine, request=asked)
        until(lambda: len(opening.progress) > 0)
        assert "waiting for a node" in opening.progress[0]
        (job,) = jobs()
        assert f"humanize.pid={living}&" in job
        assert owner.call("env.check", config=machine)["ok"] is True
        assert not opening.answered.is_set()
        if ends == "cancel":
            opening.cancel()
            assert opening.refusal().kind == "Cancelled"
            until(lambda: jobs() == [], 10)
            pending.unlink()
            box = owner.call("env.open", config=machine, request=asked)
            assert box["target"].startswith("slurm://")
            assert owner.call("env.close", sandbox=box) == {}
        else:
            owner.ends_input()
            assert owner.process.wait(30) == 0
    until(lambda: jobs() == [], 10)


#: Goes before the `container` of :func:`doubles.fakes`, whose containers it keeps as files:
#: `list` says those that run. While a test holds it, `run --detach` makes none.
MAC = """#!{python}
import json, os, pathlib, sys, time
kept = pathlib.Path(os.environ["FAKE_KEPT"])
args = sys.argv[1:]
if args[0] == "list":
    print(json.dumps([json.loads(one.read_text()) for one in kept.glob("*.json")]))
    sys.exit(0)
if args[0] == "delete":
    (kept / (args[-1].removeprefix("cid-") + ".json")).unlink(missing_ok=True)
if args[:2] == ["run", "--detach"]:
    pathlib.Path(os.environ["FAKE_HELD"] + ".seen").touch()
    while os.path.exists(os.environ["FAKE_HELD"]):
        time.sleep(0.01)
    given = list(zip(args, args[1:]))
    name = dict(given)["--name"]
    labels = dict(said.split("=", 1) for flag, said in given if flag == "--label")
    resources = {{"cpus": 2, "memoryInBytes": 1 << 30}}
    said = {{"configuration": {{"id": name, "labels": labels, "resources": resources}}}}
    (kept / (name + ".new")).write_text(json.dumps(said))
    (kept / (name + ".new")).rename(kept / (name + ".json"))
os.execv({real!r}, ["container", *args])
"""


class Mac:
    """Apple's container system on a Mac of four CPUs, and the containers it runs."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.fakes = doubles.fakes(tmp_path, monkeypatch)
        self.hold = tmp_path / "held"
        self.kept = tmp_path / "mac"
        first = tmp_path / "mac-bin"
        for one in (self.kept, first):
            one.mkdir()
        (first / "container").write_text(
            MAC.format(python=sys.executable, real=str(self.fakes.bin / "container"))
        )
        (first / "container").chmod(0o755)
        monkeypatch.setenv("PATH", f"{first}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_KEPT", str(self.kept))
        monkeypatch.setenv("FAKE_HELD", str(self.hold))
        says = {"status": "running", "host": {"cpus": 4}, "server": {"version": "1.0"}}
        self.fakes.answer("system status", json.dumps(says))

    def names(self) -> list[str]:
        return sorted(one.stem for one in self.kept.glob("*.json"))

    def labels(self, name: str) -> dict[str, str]:
        said = json.loads((self.kept / f"{name}.json").read_text())
        return said["configuration"]["labels"]


@pytest.fixture
def mac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mac:
    return Mac(tmp_path, monkeypatch)


def test_an_apple_container_is_its_owners_and_goes_with_it(
    tmp_path: Path, mac: Mac, starts: Starts, living: int
) -> None:
    """REQ-ENVDRV-010, REQ-ENVDRV-014, REQ-ENVDRV-020."""
    machine = {"name": "m"}
    with starts("apple-container", pid=living) as owner:
        assert owner.call("env.check", config=machine)["message"] == "1.0"
        box = owner.call(
            "env.open",
            config=machine,
            request=request(workdir=_work(tmp_path), cpu_count=2),
        )
        (name,) = mac.names()
        assert box["target"] == f"apple-container://{name}"
        assert name.startswith("humanize-m-box-")
        assert mac.labels(name)["humanize.pid"] == str(living)
        # No container of Apple's has a GPU, whatever is left.
        short = owner.refused(
            "env.open",
            config=machine,
            request=request("two", workdir=_work(tmp_path), gpu_count=1),
        )
        assert short.kind == "ResourceUnmet"
        assert mac.names() == [name]
    assert mac.names() == []


def test_runs_on_one_mac_wait_for_each_other_and_count_what_is_held(
    tmp_path: Path, mac: Mac, starts: Starts, living: int
) -> None:
    """REQ-ENVDRV-016, REQ-ENVDRV-010."""
    machine = {"name": "m", "max_containers": 1}
    first, second = (starts("apple-container", pid=pid) for pid in (living, None))
    second.call("driver.info")
    mac.hold.touch()
    opening = first.asks(
        "env.open", config=machine, request=request("a", workdir=_work(tmp_path))
    )
    until(lambda: Path(f"{mac.hold}.seen").exists())
    waiting = second.asks(
        "env.open", config=machine, request=request("b", workdir=_work(tmp_path))
    )
    # The first is not marked yet, so what is left is not to be read yet either.
    assert not waiting.answered.wait(0.5)
    mac.hold.unlink()

    assert opening.answer()["target"].startswith("apple-container://humanize-m-box-")
    refused = waiting.refusal()
    assert (refused.code, refused.kind) == (409, "ResourceUnmet")
    (name,) = mac.names()
    assert name in refused.message
    assert str(living) in refused.message

    first.ended()
    assert mac.names() == []
    again = request("b", workdir=_work(tmp_path))
    assert second.call("env.open", config=machine, request=again)["handle"] != name
    second.ended()
    assert mac.names() == []


def test_processes_of_one_machine_wait_for_each_other(
    tmp_path: Path, daemon: Daemon, starts: Starts
) -> None:
    """REQ-ENVDRV-016."""
    machine = {"name": "m", "max_containers": 1}
    owners = [starts("docker") for _ in range(2)]
    daemon.hold.touch()
    first = owners[0].asks(
        "env.open", config=machine, request=request("a", workdir=_work(tmp_path))
    )
    until(lambda: Path(f"{daemon.hold}.seen").exists())
    second = owners[1].asks(
        "env.open", config=machine, request=request("b", workdir=_work(tmp_path))
    )
    # The first is not marked yet, so what is left is not to be read yet either.
    threading.Event().wait(0.3)
    assert not second.answered.is_set()
    daemon.hold.unlink()

    assert first.answer()["target"].startswith("docker://humanize-m-box-")
    assert second.refusal().kind == "ResourceUnmet"
    for owner in owners:
        owner.ended()
