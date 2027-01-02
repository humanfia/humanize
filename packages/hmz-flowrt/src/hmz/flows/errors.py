"""Everything a flow can catch, as one tree under :class:`FlowException`.

Three branches, by whose fault it was: :class:`FlowRuntimeError` for what Humanize refused or
ran out of while running flows, :class:`HarnessError` for a coding agent CLI that could not
take a turn, and :class:`EnvError` for an environment that could not do what it was asked.
A flow that wants to handle one thing catches the leaf; one that wants to handle everything
catches `FlowException`.

Where a Python builtin already names the kind of failure, the leaf is that builtin too:
`except TimeoutError` catches both a command that ran out of time and a budget whose
duration ran out, and `except FileNotFoundError` catches a file an environment does not have.

Every class here is raised with its message as its only argument, so each one pickles and
copies as itself and crosses a process boundary intact. A child flow's exception is never
wrapped: it reaches the caller with the class it was raised with.

`FlowException`, `FlowRuntimeError` and `BudgetExceeded` are written in
:mod:`hmz.model.budget`, where a frontend catching a spent budget names them without the flow
API; these are those very classes, so either spelling catches the other.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._internal.budget import BudgetExceeded, FlowException, FlowRuntimeError

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "BudgetExceeded",
    "CapabilityMissing",
    "CapabilityNotGranted",
    "CostExceeded",
    "CostUnknown",
    "DurationExceeded",
    "EnvCommandFailed",
    "EnvCommandTimeout",
    "EnvConnectionError",
    "EnvError",
    "EnvFileNotFound",
    "EnvPermissionDenied",
    "EnvUnavailable",
    "FlowCancelled",
    "FlowDefinitionError",
    "FlowDepthExceeded",
    "FlowException",
    "FlowLoadConflict",
    "FlowNotFound",
    "FlowRefError",
    "FlowRuntimeError",
    "FolderUntrusted",
    "HarnessContended",
    "HarnessDropped",
    "HarnessError",
    "HarnessKilled",
    "HarnessMismatch",
    "HarnessMissing",
    "HarnessNotInstalled",
    "HarnessRefused",
    "HarnessSandboxed",
    "HarnessThrottled",
    "HarnessUnrecoverable",
    "MissingRole",
    "ModelUnavailable",
    "OutputSchemaError",
    "OutputTokensExceeded",
    "OutworlderAway",
    "ParamsError",
    "PermissionTooNarrow",
    "RequirementError",
    "ResourceUnmet",
    "RewindError",
    "ScratchError",
    "SessionError",
    "StateNotSerializable",
    "TempCloneBusy",
    "UnsupportedOperation",
    "WorktreeError",
]


# ----------------------------------------------------------------------------- the runtime


class FlowNotFound(FlowRuntimeError):
    """Raised by `load` for a ref that names no flow.

    The flowverse, the flow directory or the subflow is not there, or a bare ref matched no
    flow and no single visible one.
    """


class FlowRefError(FlowRuntimeError, ValueError):
    """Raised by `load` for a ref that is not written as a ref.

    Also for `:<subflow>` and `<flow>:<subflow>` asked for outside a flow, where there is no
    flow or flowverse for them to be relative to.
    """


class FlowDefinitionError(FlowRuntimeError):
    """Raised for a flow that is written wrong.

    A decorated function that is not an async function taking `task`, `agents`, `envs`,
    `params` and `ctx`; collections that are not `AgentCollection`/`EnvCollection` subclasses
    or whose values are not agents and environments; params that are not a `FlowParams`
    subclass; two flows under one name in one module.
    """


class FlowLoadConflict(FlowRuntimeError):
    """Raised by `load` when a flow cannot be imported without replacing another.

    Two flows of one run whose modules would sit in `sys.modules` under the same package name,
    from different directories.
    """


class RequirementError(FlowRuntimeError):
    """Raised before a flow starts when what it was given does not meet what it declared.

    Nothing of the callee has run when this is raised, and nothing has been spent.
    """


class MissingRole(RequirementError):
    """A role the flow requires was not given, and is not one the runtime fills itself."""


class CapabilityMissing(RequirementError):
    """An agent or environment given for a role lacks a mixin the role declares."""


class PermissionTooNarrow(RequirementError):
    """An agent given for a role holds a narrower `Permission` than the role declares."""


class ResourceUnmet(RequirementError):
    """An environment given for a role has fewer CPUs, GPUs or less memory than declared."""


class HarnessMismatch(RequirementError):
    """A role typed as one harness, such as `ClaudeCodeAgent`, was given another."""


class CapabilityNotGranted(FlowRuntimeError):
    """A flow used something its declaration did not ask for.

    A `/goal` or `/loop` prompt without the mixin, a hook method, `steer` or a script `exec`
    the role was not declared with. The underlying harness or environment may well support
    it; the flow gets exactly what it declared.
    """


class ParamsError(FlowRuntimeError, ValueError):
    """The params given do not validate against the flow's `FlowParams` subclass."""


class FlowDepthExceeded(FlowRuntimeError, RecursionError):
    """Flows called flows deeper than the runtime allows, usually through runaway recursion."""


class DurationExceeded(BudgetExceeded, TimeoutError):
    """The budget's `duration` has elapsed."""


class CostExceeded(BudgetExceeded):
    """The budget's `cost` has been spent."""


class OutputTokensExceeded(BudgetExceeded):
    """The budget's `output_tokens` have been spent."""


class CostUnknown(FlowRuntimeError):
    """What a turn spent cannot be counted, under strict cost caps and a finite cost limit.

    Not a spent budget: a limit that cannot count what is spent against it cannot hold, so
    the turn that spent it is stopped at once whatever its grace, and no turn under that
    limit starts again. An epic it ends ends refused rather than stopped or failed.
    """


class FlowCancelled(FlowRuntimeError):
    """A call went on after its caller, a call above it, or the epic had ended."""


class StateNotSerializable(FlowRuntimeError, TypeError):
    """A value written to a resumable flow's `FlowState` cannot be written down as JSON."""


class OutworlderAway(FlowRuntimeError):
    """The outworlder is away and a run of it needs an answer nothing can default.

    An away outworlder answers `""` for text and the schema's defaults for a schema whose
    every field has one; any other schema raises this.
    """


# ---------------------------------------------------------------------------- the harnesses


class HarnessError(FlowException):
    """A coding agent CLI could not take a turn, or could not do what it was asked."""


class HarnessNotInstalled(HarnessError):
    """The CLI, or the SDK it is driven through, is not installed where the agent runs."""


class HarnessContended(HarnessError):
    """Two turns reached one local store of the CLI at once, and this one lost."""


class HarnessThrottled(HarnessError):
    """The provider refused for too many requests, or a spent quota."""


class HarnessRefused(HarnessError):
    """The provider refused the credential: expired, revoked, or not logged in."""


class ModelUnavailable(HarnessError):
    """The model is not served to this account, has been retired, or never existed."""


class HarnessMissing(HarnessError):
    """The CLI would not start, so there was nothing to take the turn."""


class HarnessSandboxed(HarnessError):
    """The CLI could not set up the sandbox it confines its own tools with on this machine."""


class FolderUntrusted(HarnessError):
    """The project settings the CLI would act on are not trusted as they are now."""


class HarnessKilled(HarnessError):
    """The CLI died mid-turn -- a signal, an out-of-memory kill -- rather than answering."""


class HarnessDropped(HarnessError):
    """The connection to the CLI or its provider broke mid-turn."""


class HarnessUnrecoverable(HarnessError):
    """The turn failed in a way no retry could change, for a reason none of the others name."""


class OutputSchemaError(HarnessError, ValueError):
    """The agent's answer could not be read as the `output_schema` a run asked for."""


class SessionError(HarnessError):
    """A session could not take a turn, or was used in a way it cannot be.

    Closed or ended already, used by an agent that did not open it, steered with no turn in
    flight, interrupted mid-turn, or handed a prompt a hook blocked.
    """


class UnsupportedOperation(HarnessError):
    """The harness cannot do this at all -- fork a session across machines, for instance."""


# --------------------------------------------------------------------------- the environments


class EnvError(FlowException):
    """An environment could not do what it was asked."""


class EnvUnavailable(EnvError):
    """The environment cannot be used: its machine is gone or its workdir does not exist."""


class EnvConnectionError(EnvError, ConnectionError):
    """The connection to a remote environment could not be made, or broke."""


class EnvCommandTimeout(EnvError, TimeoutError):
    """A command ran past the `timeout` it was given, and was killed.

    Attributes:
      stdout: What it had written to its stdout by then, where the env's driver kept it.
      stderr: The same of its stderr.
    """

    stdout: str = ""
    stderr: str = ""


class EnvCommandFailed(EnvError):
    """A command run with `check=True` exited with a status other than 0.

    Attributes:
      returncode: Its exit status.
      stdout: What it wrote to its stdout.
      stderr: The same of its stderr.
    """

    returncode: int = 0
    stdout: str = ""
    stderr: str = ""


class EnvFileNotFound(EnvError, FileNotFoundError):
    """A file read from an environment is not there."""


class EnvPermissionDenied(EnvError, PermissionError):
    """The environment refused a read, a write or a command for want of permission."""


class WorktreeError(EnvError):
    """`derive_worktree` failed: not a git repository, an unknown ref, or a taken directory."""


class TempCloneBusy(EnvError):
    """`derive_temp_clone` asked for an id another environment holds."""


class ScratchError(EnvError):
    """A scratch directory could not be made or removed."""


class RewindError(EnvError):
    """A snapshot or rewind failed: not a git worktree, an unknown ref, or what git said."""


# ------------------------------------------------------------------- across a process boundary

#: What a class of this module adds to its message that an epic's end carries beside its name:
#: its scalar fields alone, which say how it went -- a command's output is no field to carry.
_FIELDS: dict[type[FlowException], tuple[str, ...]] = {
    BudgetExceeded: ("own",),
    EnvCommandFailed: ("returncode",),
}


#: Each class of this module's `__all__`, by its identity: what an exception's classes are
#: matched against without asking anything of them, a flow's own class included.
_EXPORTED: dict[int, type[FlowException]] = {
    id(one): one
    for one in (globals()[name] for name in __all__)
    if isinstance(one, type) and issubclass(one, FlowException)
}

#: The order of a class's bases as Python resolves them, read past whatever a metaclass of a
#: flow's own says it is.
_MRO = type.__dict__["__mro__"]


def _resolved(
    error: BaseException, within: type[FlowException]
) -> type[FlowException] | None:
    """The most derived class of this module's `__all__` an exception is, under `within`.

    Asks nothing of the exception's own classes: read off their order alone and matched by
    identity, so that no code of a flow's runs.
    """
    return next(
        (
            one
            for one in (_EXPORTED.get(id(base)) for base in _MRO.__get__(type(error)))
            if one is not None and issubclass(one, within)
        ),
        None,
    )


def named(error: BaseException, within: type[FlowException] = FlowException) -> str:
    """The class of this module an exception is, by name, as an epic's end says it.

    The most derived class of this module's `__all__` the exception is an instance of, among
    those under `within` -- `BudgetExceeded`, for the end a spent budget is: a flow's own
    exception is said as the class of this module it comes from, which is all another process
    can make of it. Whoever reads the end in that other process raises the class again with
    :func:`remade`.

    Args:
      error: What ended the epic.
      within: The branch of the tree its end is of.

    Returns:
      The class's name, or "" for an exception that is none of this module's under `within`.
    """
    kind = _resolved(error, within)
    return "" if kind is None else kind.__name__


def fields(
    error: BaseException, within: type[FlowException] = FlowException
) -> dict[str, Any]:
    """The fields the class :func:`named` names adds to its message, as an epic's end carries them.

    Of that class alone, each of the type the class gives it: `own` of a spent budget,
    `returncode` of a command that failed. One a flow's own subclass hides, or makes another
    type, is left out rather than said wrong.

    Args:
      error: What ended the epic.
      within: The branch of the tree its end is of.

    Returns:
      Each by name, or nothing for a class that adds none worth carrying.
    """
    kind = _resolved(error, within)
    held: dict[str, Any] = {}
    for base, names in _FIELDS.items():
        if kind is None or not issubclass(kind, base):
            continue
        for name in names:
            try:
                value = getattr(error, name)
            # Whatever a flow's own subclass makes of reading it -- cancelling, even -- is
            # a field not carried, never an end not said.
            except BaseException:  # noqa: BLE001, S112
                continue
            if type(value) is type(getattr(base, name)):
                held[name] = value
    return held


def remade(
    name: str,
    message: str,
    *,
    within: type[FlowException] = FlowException,
    said: Mapping[str, Any] | None = None,
) -> FlowException | None:
    """The exception :func:`named` named, made again with its message and its fields.

    Args:
      name: The class, by name.
      message: What it says: every class of this module is made with its message alone.
      within: The branch of the tree it must be of, as its end says which.
      said: The fields its end carried, as :func:`fields` gave them: each the class adds is
        set where it is of exactly the type the class gives it, and the rest left as they are.

    Returns:
      The exception, or None for a name that is no class of this module's under `within`.
    """
    made = globals()[name] if name in __all__ else None
    if not (isinstance(made, type) and issubclass(made, within)):
        return None
    error = made(message)
    for base, names in _FIELDS.items():
        if isinstance(error, base):
            for one in names:
                value = (said or {}).get(one)
                if type(value) is type(getattr(base, one)):
                    setattr(error, one, value)
    return error
