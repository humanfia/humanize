import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple, Protocol, type_check_only

import pydantic

from hmz.flows import (
    Budget,
    EnvBackendKind,
    FlowParams,
    HarnessKind,
    Permission,
    Usage,
)
from hmz.sdk import fakes as fakes

__all__ = [
    "Accounts",
    "Ask",
    "Epics",
    "Flows",
    "Flowverses",
    "Hmz",
    "NousBook",
    "Refused",
    "Run",
    "Runtimes",
    "fakes",
]

def __getattr__(name: str) -> object: ...

# Offered names

class Hmz:
    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    @property
    def workspace(self) -> Path: ...
    @property
    def settings(self) -> Settings: ...
    @property
    def flows(self) -> Flows: ...
    @property
    def verses(self) -> Flowverses: ...
    @property
    def accounts(self) -> Accounts: ...
    @property
    def runtimes(self) -> Runtimes: ...
    @property
    def nous(self) -> NousBook: ...
    @property
    def epics(self) -> Epics: ...
    @property
    def backups(self) -> Backups: ...
    @property
    def daemons(self) -> Daemons: ...
    def backends(self) -> tuple[Profile, ...]: ...
    def installed(self) -> dict[str, tuple[Model, ...]]: ...
    def installable(self) -> dict[str, tuple[Model, ...]]: ...
    def adding(self, backend: str) -> str: ...
    def serves(self, backend: str, role: AgentRole | None) -> bool: ...
    def ready_to_open(self, backend: str) -> bool: ...
    def reports(self) -> bool: ...
    def read(self, argv: list[str]) -> Line: ...
    def runner(
        self,
        flow: str | os.PathLike[str],
        *,
        agents: Mapping[str, str | AgentDriver] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str | EnvDriver] | Iterable[EnvSpec] = (),
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        backup: Iterable[str] | None = None,
    ) -> Runner: ...
    def run(
        self,
        flow: str | os.PathLike[str],
        task: str,
        *,
        agents: Mapping[str, str | AgentDriver] | Iterable[AgentSpec] = (),
        envs: Mapping[str, str | EnvDriver] | Iterable[EnvSpec] = (),
        params: Mapping[str, Any] | FlowParams | None = None,
        budget: Budget | Mapping[str, Any] | None = None,
        profile_flow: bool = False,
        profile_environment: bool = False,
        resume: bool | str | os.PathLike[str] = False,
        outworlder: OutworlderDriver | None = None,
        backup: Iterable[str] | None = None,
    ) -> Run: ...
    def exec(self, argv: list[str]) -> Any: ...

class Run:
    def __init__(
        self, runner: Runner, task: str, *, outworlder: OutworlderDriver | None = None
    ) -> None: ...
    @property
    def flow(self) -> str: ...
    @property
    def ref(self) -> str: ...
    @property
    def task(self) -> str: ...
    @property
    def declaration(self) -> dict[str, Any]: ...
    @property
    def budget(self) -> Budget: ...
    @property
    def profile_flow(self) -> bool: ...
    @property
    def profile_environment(self) -> bool: ...
    @property
    def backup(self) -> tuple[str, ...]: ...
    @property
    def usage(self) -> Usage: ...
    @property
    def agents(self) -> tuple[Opened, ...]: ...
    @property
    def names(self) -> dict[str, str]: ...
    @property
    def epic(self) -> Path | None: ...
    @property
    def running(self) -> bool: ...
    @property
    def raised(self) -> BaseException | None: ...
    @property
    def result(self) -> Any: ...
    def unreadable(self) -> str: ...
    def watch(
        self, listener: Callable[[str, str | None, dict[str, Any]], None]
    ) -> None: ...
    def opened(self, callback: Callable[[str, Opened], None]) -> None: ...
    def noticed(self, callback: Callable[[str], None]) -> None: ...
    def run(self) -> Any: ...
    def start(self) -> None: ...
    def wait(self, timeout: float | None = None) -> bool: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...

@dataclass(frozen=True, slots=True, kw_only=True)
class Ask:
    prompt: str
    schema: dict[str, Any] | None
    model: type[pydantic.BaseModel] | None = None
    context: tuple[dict[str, Any], ...] = ()
    face: str = ""
    session: str = ""
    errors: tuple[dict[str, Any], ...] = ()

class Refused(ValueError):  # noqa: N818
    code: int
    data: dict[str, Any]

class Flows:
    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    @property
    def verses(self) -> Flowverses: ...
    def all(self) -> list[Offer]: ...
    def find(self, named: str) -> str: ...
    def about(self, named: str) -> str: ...
    def declared(self, named: str | os.PathLike[str]) -> Declaration: ...
    def resumes(self, named: str | os.PathLike[str]) -> bool: ...
    def fork(self, named: str, into: str | os.PathLike[str] | None = None) -> str: ...
    def running(self) -> tuple[LiveCall, ...]: ...

class Flowverses:
    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    def all(self) -> list[Flowverse]: ...
    def nearest(self) -> list[Flowverse]: ...
    def find(self, name: str) -> Flowverse | None: ...
    def add(self, url: str, name: str = "") -> Flowverse: ...
    def fetch(self, name: str) -> Flowverse: ...
    def remove(self, name: str) -> bool: ...
    def holds(self, one: Flowverse) -> list[Offer]: ...
    def index(self, name: str) -> Index: ...
    def install(self, flow: str, version: str = "") -> list[Installed]: ...
    def uninstall(self, flow: str) -> bool: ...
    def installed(self) -> list[Installed]: ...
    def updates(self) -> list[Update]: ...
    def edited(self, one: Flowverse) -> bool: ...
    def standing(self, one: Flowverse) -> str: ...
    def where(self, name: str) -> Path: ...
    def plain(self, url: str) -> str: ...
    def whence(self, one: Flowverse, nowhere: str = "-") -> str: ...

class Accounts:
    GATEWAY: str
    def all(self, cli: str = "") -> list[Provider]: ...
    def ways(self, cli: str) -> tuple[Way, ...]: ...
    def wants(self, cli: str) -> str: ...
    def way(self, cli: str, name: str) -> Way | None: ...
    def find(self, cli: str, name: str) -> Provider | None: ...
    def where(self, cli: str, name: str) -> Path: ...
    def write(
        self,
        cli: str,
        name: str,
        way: str = "",
        env: Mapping[str, str] | None = None,
        args: tuple[str, ...] = (),
    ) -> Provider: ...
    def make(
        self, cli: str, name: str, way: Way, answers: Mapping[str, str] | None = None
    ) -> Provider: ...
    def sign_in(
        self, provider: Provider, way: Way, answers: Mapping[str, str] | None = None
    ) -> int: ...
    def asks(self, way: Way, given: Mapping[str, str]) -> list[str]: ...
    def serves(self, one: Provider) -> tuple[str, ...]: ...
    def copies(self, one: Provider, cli: str, name: str = "") -> Provider: ...
    def remove(self, cli: str, name: str) -> bool: ...
    def env(self, said: str) -> dict[str, str]: ...
    def environ(self, provider: Provider | None) -> dict[str, str]: ...
    def models(self, cli: str, provider: str = "") -> tuple[Model, ...]: ...
    def asked(self, cli: str, provider: str = "") -> str: ...
    def stale(self, cli: str, provider: str = "") -> bool: ...
    def ask(
        self, cli: str, provider: str = "", seconds: float | None = None
    ) -> tuple[Model, ...]: ...

class Runtimes:
    def kinds(self) -> list[str]: ...
    def all(self, backend: str = "") -> list[Runtime]: ...
    def find(self, backend: str, name: str) -> Runtime | None: ...
    def saved(self, backend: str, name: str) -> bool: ...
    def new(self, backend: str, name: str, **fields: Any) -> Runtime: ...
    def add(self, runtime: Runtime) -> Runtime: ...
    def write(self, runtime: Runtime) -> Runtime: ...
    def remove(self, backend: str, name: str) -> bool: ...
    def hosts(self, config: str | os.PathLike[str] | None = None) -> list[SSHHost]: ...
    def import_ssh(
        self,
        config: str | os.PathLike[str] | None = None,
        names: Iterable[str] | None = None,
        *,
        update: bool = False,
    ) -> list[SSHRuntime]: ...
    def resolve(self, runtime: SSHRuntime) -> SSHHost: ...
    def check(self, runtime: Runtime, seconds: float = 30.0) -> Checked: ...

class NousBook:
    @property
    def default(self) -> str: ...
    def all(self) -> list[Nous]: ...
    def policies(self) -> tuple[Policy, ...]: ...
    def named(self, policy: str) -> Policy | None: ...
    def strategies(self) -> tuple[Strategy, ...]: ...
    def strategy(
        self, name: str, about: str, picks: Callable[[Sequence[Member]], str]
    ) -> Strategy: ...
    def reads(self, said: str) -> str: ...
    def spec(
        self, backend: str, model: str, provider: str = "", effort: str = ""
    ) -> str: ...
    def rule(self, said: str) -> Nous: ...
    def graph(self, said: object) -> Graph | None: ...
    def shown(self, graph: Graph | None) -> dict[str, Any] | None: ...
    def check(self, nous: Nous, among: Sequence[Nous] | None = None) -> Nous: ...
    def checked(self, name: str, graph: Graph) -> Graph: ...
    def put(self, nous: Nous) -> Nous: ...
    def write(
        self,
        name: str,
        *,
        tries: int = 0,
        policy: str = "",
        timeout: float = 0.0,
        graph: object = None,
        then: object = None,
    ) -> Nous: ...
    def faults(self) -> tuple[str, ...]: ...
    def retrying(self, said: str, tries: int, policy: str, timeout: float) -> Nous: ...
    def then(self, said: str, to: Graph | Sequence[str] | None) -> Nous: ...
    def renamed(self, said: str, name: str) -> Nous: ...
    def entry(self, said: str) -> str: ...
    def clear(self, said: str) -> bool: ...

class Epics:
    def __init__(self, workspace: str | os.PathLike[str] | None = None) -> None: ...
    def under(self) -> Path: ...
    def all(self) -> list[Path]: ...
    def every(self) -> list[Path]: ...
    def read(self, epic: Path) -> Ran | None: ...
    def tree(self, epic: Path) -> tuple[Called, ...]: ...
    def sessions(self, epic: Path) -> list[Session]: ...
    def opened(self, epic: Path) -> dict[str, list[str]]: ...
    def resumed(self, flow: str) -> Path | None: ...
    def picks_up(self, epic: Path) -> bool: ...
    def foreign(self, epic: Path) -> str: ...
    def going(self, epic: Path) -> bool: ...
    def ending(self, ran: Ran) -> str: ...
    def state(self, epic: Path, flow: str = "") -> dict[str, Any]: ...
    def traced(
        self,
        epic: Path,
        *,
        output: str | os.PathLike[str] | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> tuple[Path, dict[str, Any]]: ...
    def transcripts(self, epic: Path) -> list[dict[str, Any]]: ...
    def timeline(self, epic: Path) -> Timeline: ...
    def bundled(
        self,
        epic: Path,
        *,
        output: str | os.PathLike[str],
        transcript: str | None = None,
    ) -> tuple[Path, dict[str, Any]]: ...
    def imported(self, archive: str | os.PathLike[str]) -> Path: ...
    def trace(
        self,
        *,
        sessions: str | Iterable[str] | None = None,
        agents: Mapping[str, Iterable[str]] | None = None,
        output: str | os.PathLike[str] | None = None,
        start: str | None = None,
        end: str | None = None,
        profile: str | os.PathLike[str] | None = None,
        flow_profile: str | os.PathLike[str] | None = None,
        kept: Iterable[str | os.PathLike[str]] | None = None,
    ) -> dict[str, Any]: ...

# Returned types: not offered names, and not importable from here.

@type_check_only
class Settings: ...

@type_check_only
class Runner: ...

@type_check_only
class AgentDriver: ...

@type_check_only
class EnvDriver: ...

@type_check_only
class OutworlderDriver(Protocol):
    def away_for(self, role: str) -> bool: ...
    async def run(
        self, ask: Ask, role: str
    ) -> str | pydantic.BaseModel | Mapping[str, Any]: ...
    # Optional, called only where the driver has them:
    # def show(self, context: tuple[dict[str, Any], ...], session: str, role: str) -> None
    # def mount(self, face: hmz.flows.Face) -> None

@type_check_only
class Backups:
    def targets(self) -> tuple[Target, ...]: ...
    def defaults(self) -> tuple[str, ...]: ...
    def push(
        self, ran: Ran | Path, names: Iterable[str] | None = None
    ) -> tuple[str, ...]: ...
    def state(self, ran: Ran | Path) -> dict[str, dict[str, Any]]: ...
    def where(self, ran: Ran | Path) -> str: ...
    def wait(self, seconds: float | None = None) -> bool: ...
    def listed(self, name: str) -> list[Stored]: ...
    def pulled(self, name: str, key: str) -> Path: ...

@type_check_only
class Target: ...

@type_check_only
class Stored:
    chat: bool

@type_check_only
class Daemons:
    def all(self) -> list[dict[str, Any]]: ...
    def find(self, name: str) -> dict[str, Any] | None: ...
    def write(
        self, name: str, fields: dict[str, Any], *, replace: bool = False
    ) -> dict[str, Any]: ...
    def remove(self, name: str) -> None: ...
    def offered(self) -> dict[str, dict[str, Any]]: ...
    def imported(self, wanted: Sequence[str]) -> list[str]: ...

@type_check_only
class Profile:
    name: str
    aliases: tuple[str, ...]
    efforts: tuple[str, ...]

@type_check_only
class Line(NamedTuple):
    flow: str
    task: str
    agents: tuple[AgentSpec, ...] = ()
    envs: tuple[EnvSpec, ...] = ()
    params: dict[str, str] = ...
    budget: Budget | None = None
    profile_flow: bool = False
    profile_environment: bool = False
    resume: bool = False
    as_json: bool = False
    backup: tuple[str, ...] | None = None

@type_check_only
@dataclass(frozen=True)
class AgentSpec:
    role: str
    harness: HarnessKind
    provider: str
    model: str
    effort: str
    cli: str
    nous: str = ""

@type_check_only
@dataclass(frozen=True)
class EnvSpec:
    role: str
    backend: EnvBackendKind
    provider: str
    workdir: PurePosixPath

@type_check_only
class Provider:
    cli: str
    name: str
    way: str
    env: Mapping[str, str]
    args: tuple[str, ...]
    made: str
    @property
    def at(self) -> Path: ...

@type_check_only
class Way:
    name: str
    about: str
    argv: tuple[str, ...]
    asks: tuple[Any, ...]
    sets: tuple[tuple[str, str], ...]
    args: tuple[str, ...]
    stdin: str

@type_check_only
class Model:
    name: str
    efforts: tuple[str, ...]
    swarms: bool

@type_check_only
class Nous:
    name: str
    tries: int
    policy: str
    timeout: float
    graph: Graph | None
    then: Graph | None
    @property
    def virtual(self) -> bool: ...

@type_check_only
class Graph:
    start: str
    nodes: tuple[Node, ...]

@type_check_only
class Node:
    id: str
    use: str
    balance: str
    among: tuple[tuple[str, int], ...]
    spread: int
    on: tuple[tuple[str, str], ...]

@type_check_only
class Policy:
    name: str
    about: str

@type_check_only
class Strategy:
    name: str
    about: str

@type_check_only
class Member:
    name: str
    weight: int
    busy: int
    latency: float
    tokens: int
    price: float | None
    cooling: bool

@type_check_only
class Offer:
    whose: str
    name: str
    about: str

@type_check_only
class Declaration:
    name: str
    ref: str
    description: str | None
    hidden: bool
    resumable: bool
    agents: tuple[AgentRole, ...]
    envs: tuple[EnvRole, ...]
    params: type[FlowParams]
    pools: tuple[PoolRole, ...]
    def agent(self, name: str) -> AgentRole | None: ...
    def env(self, name: str) -> EnvRole | None: ...
    def pool(self, name: str) -> PoolRole | None: ...

@type_check_only
class AgentRole:
    name: str
    declared: type
    required: bool
    auto: bool
    harness: HarnessKind | None
    capabilities: frozenset[type]
    permission: Permission
    skills: tuple[str, ...]
    grant: Any

@type_check_only
class EnvRole:
    name: str
    declared: type
    required: bool
    auto: bool
    capabilities: frozenset[type]
    cpu_count: int
    memory: int
    gpu_count: int
    gpu_memory: int
    image: str
    grant: Any
    resources: bool
    backend: EnvBackendKind | None

@type_check_only
class PoolRole:
    name: str
    declared: Any
    required: bool
    env: EnvRole
    max_cpu_count: int | None
    total_cpu_count: int | None
    max_memory: int | None
    total_memory: int | None
    max_gpu_count: int | None
    total_gpu_count: int | None
    max_gpu_memory: int | None

@type_check_only
class LiveCall:
    ref: str
    name: str
    depth: int
    since: float
    id: int
    parent: LiveCall | None
    task: str
    resumable: bool

@type_check_only
class Flowverse:
    name: str
    url: str
    at: Path
    fetched: bool
    fixed: bool

@type_check_only
class Index(NamedTuple):
    verse: str
    releases: tuple[Release, ...]
    skipped: tuple[Skipped, ...]
    def flows(self) -> list[str]: ...
    def versions(self, flow: str) -> list[Release]: ...
    def release(self, flow: str, version: str) -> Release | None: ...
    def newest(self, flow: str, spec: str = "") -> Release | None: ...

@type_check_only
class Release:
    name: str
    version: str
    description: str
    repo: str
    ref: str
    commit: str
    subdir: str
    license: str
    dependencies: dict[str, str]
    owner: str
    @property
    def listed(self) -> str: ...
    @property
    def owned(self) -> str: ...
    @property
    def semver(self) -> Any: ...
    @property
    def url(self) -> str: ...

@type_check_only
class Installed:
    verse: str
    name: str
    version: str
    commit: str
    repo: str
    ref: str
    subdir: str
    dependencies: dict[str, str]
    skills: dict[str, list[str]]
    owner: str
    @property
    def listed(self) -> str: ...
    @property
    def called(self) -> str: ...
    @property
    def at(self) -> Path: ...

@type_check_only
class Update(NamedTuple):
    installed: Installed
    version: str

@type_check_only
class Skipped(NamedTuple):
    at: Path
    why: str

@type_check_only
class Ran(tuple[Any, ...]):
    at: Path
    flow: str
    task: str
    workspace: str
    began: str
    ended: str
    how: str
    agents: tuple[Drove, ...]
    sessions: tuple[Session, ...]
    called: tuple[Called, ...]
    resumable: bool
    ref: str
    envs: tuple[str, ...]
    params: dict[str, Any]
    budget: dict[str, Any] | None
    picked_up: str
    profile_flow: bool
    profile_environment: bool
    @property
    def name(self) -> str: ...

@type_check_only
class Drove:
    agent: str
    backend: str
    model: str
    effort: str
    provider: str
    name: str
    @property
    def spec(self) -> str: ...

@type_check_only
class Called:
    flow: str
    task: str
    record: str
    began: str
    ended: str
    how: str
    calls: tuple[Called, ...]

@type_check_only
class Session:
    agent: str
    backend: str
    provider: str
    ident: str
    name: str
    at: str
    flow: str
    parent: str
    record: str
    where: str
    harness: str

@type_check_only
class Timeline: ...

@type_check_only
class Runtime:
    @property
    def at(self) -> Path: ...
    def held(self) -> dict[str, Any]: ...

@type_check_only
class SSHRuntime(Runtime): ...

@type_check_only
class SSHHost:
    alias: str
    host: str
    user: str
    port: int
    identity_files: tuple[str, ...]
    proxy_jump: str

@type_check_only
@dataclass(frozen=True)
class Checked:
    reached: bool
    said: str
    home: str
    cpus: float
    memory: int
    gpus: tuple[str, ...]
    usable: tuple[str, ...] | None
    gpu_memory: int
    runtimes: tuple[str, ...]
    version: str
    short: tuple[str, ...]
    nodes: tuple[str, ...]

@type_check_only
@dataclass(frozen=True)
class Opened:
    key: str
    role: str
    agent: str
    cli: str
    model: str
    person: bool
    env: dict[str, Any] | None
    harness: str
