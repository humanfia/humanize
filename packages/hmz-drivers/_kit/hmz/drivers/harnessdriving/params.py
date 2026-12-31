"""The parameters of every call of `protocol/harnessdriver/openrpc.json`, checked as it says.

Nothing is converted: a value of another type, a member the document does not name and a null
where it allows none are each refused.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal, Self, cast

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from .reading import Nothing, misread, read, unread

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "Account",
    "AccountCheck",
    "Agent",
    "AgentCheck",
    "Anchor",
    "InstallCheck",
    "Kept",
    "ModelsList",
    "Nothing",
    "Permission",
    "Placement",
    "Programs",
    "Said",
    "SessionClose",
    "SessionKeep",
    "SessionMove",
    "SessionOf",
    "SessionOpen",
    "SessionsAdopt",
    "SkillsList",
    "TallyParse",
    "Tool",
    "TracesCollect",
    "TurnStart",
    "TurnSteer",
    "read",
    "unread",
]


#: Held while a shape is built, which is as the first call of its kind is read (:meth:`Said.reads`):
#: two threads building one, or one that another holds, find it half made.
_BUILDS = threading.Lock()


class Said(BaseModel):
    """An object of the document's: what it names and nothing else.

    Built the first time it is read, since most processes read none but the first few.
    """

    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, defer_build=True
    )

    #: The members that may be left out and may not be null.
    absent: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _nulls(cls, said: object) -> object:
        if isinstance(said, dict):
            given = cast("dict[str, Any]", said)
            for name in cls.absent:
                if name in given and given[name] is None:
                    raise ValueError(f"{name} is left out rather than null")
        return cast("object", said)

    @classmethod
    def reads(cls, params: Mapping[str, Any]) -> Self:
        """The parameters of a call, as what they are.

        Raises:
          Fault: InvalidParams, saying what is wrong where, and never what an account holds.
        """
        if not cls.__pydantic_complete__:
            with _BUILDS:
                cls.model_rebuild()
        try:
            return cls.model_validate(params)
        except ValidationError as why:
            said = "; ".join(
                f"{'.'.join(str(part) for part in one['loc']) or 'params'}: {one['msg']}"
                for one in why.errors(include_url=False, include_input=False)
            )
            raise misread(said) from None


def _once(said: list[str]) -> list[str]:
    if len(set(said)) != len(said):
        raise ValueError("each is named once")
    return said


type Id = Annotated[str, Field(min_length=1, max_length=128)]
type At = Annotated[str, Field(pattern=r"^/")]
type Word = Annotated[str, Field(min_length=1)]
type Hooks = Annotated[
    list[Literal["pre_tool_use", "permission_request", "ask_user"]],
    AfterValidator(_once),
]


class Account(Said):
    """An account of the harness, as the owner's store holds it."""

    absent = ("directory",)

    cli: str
    name: Word
    way: str = "env"
    env: dict[str, str] = {}
    args: list[str] = []
    made: str = ""
    directory: At | None = None


class Listed(Said):
    """A model an account runs."""

    name: Word
    efforts: list[str]
    swarms: bool = False


class Agent(Said):
    """The one route a turn is taken at."""

    absent = ("command",)

    name: str
    harness: Word
    command: Annotated[list[Word], Field(min_length=1)] | None = None
    model: str
    effort: str
    service_tier: str = "default"
    account: Account | None
    goals: bool = True
    memory: bool = False
    memory_dir: At | None = None
    fence_backend: Literal["", "landlock", "bwrap"] = ""
    strictness: Literal["off", "accounted", "exact"]
    offered: list[Listed] | None = None


class Anchor(Said):
    """What reaches a machine that is not this one."""

    absent = ("workspace", "remote_path", "shadow")

    target: Word
    workspace: str | None = None
    remote_path: str | None = None
    shadow: At | None = None
    target_paths: list[str] = []

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.workspace is None) == (self.remote_path is None):
            raise ValueError("an anchor has one of workspace and remote_path")
        return self


class Runtime(Said):
    """Where the harness of a session runs."""

    kind: Literal["auto", "env"]
    on: Placement | None = None
    env_vars: dict[str, str | None] = {}


class Placement(Said):
    """Where a session works."""

    absent = ("harness", "unfenced", "machine_id", "uid")

    driver: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$")]
    provider: str
    workdir: str
    anchor: Anchor | None
    env: str = ""
    harness: Runtime | None = None
    unfenced: bool | None = None
    machine_id: str | None = None
    uid: Annotated[int, Field(ge=0)] | None = None


class Rule(Said):
    path: str
    access: Literal["none", "read", "write"]


class Permission(Said):
    """What a session may touch."""

    preset: Literal["read-only", "workspace-write", "danger-full-access"]
    network: bool
    granular: list[Rule] = []


class Kept(Said):
    """A conversation on disk."""

    harness: str
    id: str
    at: At


class Lodged(Said):
    """A skill a session is given."""

    name: str
    at: At


class Tool(Said):
    """A tool of the flow's, as the agent is told of it."""

    name: str
    about: str
    takes: dict[str, Any]


class InstallCheck(Said):
    """The parameters of `install.check`."""

    workspace: At


class AccountCheck(Said):
    """The parameters of `account.check`."""

    account: Account


class ModelsList(Said):
    """The parameters of `models.list`."""

    account: Account | None
    kept: bool = False


class SkillsList(Said):
    """The parameters of `skills.list`."""

    workspace: At


class TracesCollect(Said):
    """The parameters of `traces.collect`."""

    home: At
    workspace: At | None
    sessions: list[str] | None
    window: Annotated[list[float], Field(min_length=2, max_length=2)]


class SessionsAdopt(Said):
    """The parameters of `sessions.adopt.list`."""

    home: At
    workspace: At


class Programs(Said):
    """The parameters of `mirror.programs`."""

    program: str
    shebang: list[str]


class TallyParse(Said):
    """The parameters of `tally.parse`."""

    rows: list[dict[str, Any]]


class AgentCheck(Said):
    """The parameters of `agent.check`."""

    agent: Agent
    permission: Permission
    dirs: list[At]
    elsewhere: bool
    fenceless: bool
    probe: bool


class Runs(Said):
    """Where and how the owner runs a session's CLI."""

    where: Literal["here", "there", "apart"]
    cwd: str
    home: str | None
    kept: At | None
    given: At | None
    unpacked: str | None
    skills: str | None
    answers: bool
    fenced: bool
    native: bool
    tools: Annotated[list[str], Field(min_length=1)]
    hook: Annotated[list[str], Field(min_length=1)]


class SessionOpen(Said):
    """The parameters of `session.open`."""

    absent = ("fork_of", "carry_on", "regain", "runs")

    session_id: Id
    agent: Agent
    placement: Placement
    permission: Permission
    skills: list[Lodged]
    hooks: Hooks
    tools: list[Tool]
    clis: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]+$")]]
    sessions: At | None
    prices: dict[str, Any]
    fork_of: Id | None = None
    carry_on: Kept | None = None
    regain: bool = False
    runs: Runs | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if self.fork_of is not None and self.carry_on is not None:
            raise ValueError("fork_of is never with carry_on")
        if self.regain and self.carry_on is None:
            raise ValueError("regain is only with carry_on")
        return self


class SessionMove(Said):
    """The parameters of `session.move`."""

    absent = ("runs",)

    session_id: Id
    placement: Placement
    runs: Runs | None = None


class SessionKeep(Said):
    """The parameters of `session.keep`."""

    session_id: Id
    sessions: At


class SessionOf(Said):
    """The parameters of a call that names a session and nothing else."""

    session_id: Id


class SessionClose(SessionOf):
    """The parameters of `session.close`."""


class TurnStart(Said):
    """The parameters of `turn.start`."""

    session_id: Id
    turn_id: Id
    prompt: str
    goal: bool = False
    native: bool = False
    onward: bool = False
    effort: str | None = None
    hooks: Hooks
    output_schema: dict[str, Any] | None = None
    strictly_capped: bool = False


class TurnSteer(Said):
    """The parameters of `turn.steer`."""

    session_id: Id
    turn_id: Id
    text: Word
