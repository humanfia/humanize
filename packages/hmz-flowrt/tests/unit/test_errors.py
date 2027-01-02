"""`hmz.flows.errors`: one tree under `FlowException`, each leaf crossing processes intact."""

from __future__ import annotations

import asyncio
import copy
import pickle

import pytest

import hmz.flows.errors
from hmz.flows import (
    BudgetExceeded,
    CapabilityMissing,
    CapabilityNotGranted,
    CostExceeded,
    CostUnknown,
    DurationExceeded,
    EnvCommandFailed,
    EnvCommandTimeout,
    EnvConnectionError,
    EnvError,
    EnvFileNotFound,
    EnvPermissionDenied,
    EnvUnavailable,
    FlowCancelled,
    FlowDefinitionError,
    FlowDepthExceeded,
    FlowException,
    FlowLoadConflict,
    FlowNotFound,
    FlowRefError,
    FlowRuntimeError,
    FolderUntrusted,
    HarnessContended,
    HarnessDropped,
    HarnessError,
    HarnessKilled,
    HarnessMismatch,
    HarnessMissing,
    HarnessNotInstalled,
    HarnessRefused,
    HarnessSandboxed,
    HarnessThrottled,
    HarnessUnrecoverable,
    MissingRole,
    ModelUnavailable,
    OutputSchemaError,
    OutputTokensExceeded,
    OutworlderAway,
    ParamsError,
    PermissionTooNarrow,
    RequirementError,
    ResourceUnmet,
    RewindError,
    ScratchError,
    SessionError,
    StateNotSerializable,
    TempCloneBusy,
    UnsupportedOperation,
    WorktreeError,
)

#: Each error, and the classes it is directly made of.
PARENTS: dict[type[Exception], tuple[type[Exception], ...]] = {
    FlowRuntimeError: (FlowException,),
    FlowNotFound: (FlowRuntimeError,),
    FlowRefError: (FlowRuntimeError, ValueError),
    FlowDefinitionError: (FlowRuntimeError,),
    FlowLoadConflict: (FlowRuntimeError,),
    RequirementError: (FlowRuntimeError,),
    MissingRole: (RequirementError,),
    CapabilityMissing: (RequirementError,),
    PermissionTooNarrow: (RequirementError,),
    ResourceUnmet: (RequirementError,),
    HarnessMismatch: (RequirementError,),
    CapabilityNotGranted: (FlowRuntimeError,),
    ParamsError: (FlowRuntimeError, ValueError),
    FlowDepthExceeded: (FlowRuntimeError, RecursionError),
    BudgetExceeded: (FlowRuntimeError,),
    DurationExceeded: (BudgetExceeded, TimeoutError),
    CostExceeded: (BudgetExceeded,),
    OutputTokensExceeded: (BudgetExceeded,),
    CostUnknown: (FlowRuntimeError,),
    FlowCancelled: (FlowRuntimeError,),
    StateNotSerializable: (FlowRuntimeError, TypeError),
    OutworlderAway: (FlowRuntimeError,),
    HarnessError: (FlowException,),
    HarnessNotInstalled: (HarnessError,),
    HarnessContended: (HarnessError,),
    HarnessThrottled: (HarnessError,),
    HarnessRefused: (HarnessError,),
    ModelUnavailable: (HarnessError,),
    HarnessMissing: (HarnessError,),
    HarnessSandboxed: (HarnessError,),
    FolderUntrusted: (HarnessError,),
    HarnessKilled: (HarnessError,),
    HarnessDropped: (HarnessError,),
    HarnessUnrecoverable: (HarnessError,),
    OutputSchemaError: (HarnessError, ValueError),
    SessionError: (HarnessError,),
    UnsupportedOperation: (HarnessError,),
    EnvError: (FlowException,),
    EnvUnavailable: (EnvError,),
    EnvConnectionError: (EnvError, ConnectionError),
    EnvCommandFailed: (EnvError,),
    EnvCommandTimeout: (EnvError, TimeoutError),
    EnvFileNotFound: (EnvError, FileNotFoundError),
    EnvPermissionDenied: (EnvError, PermissionError),
    WorktreeError: (EnvError,),
    TempCloneBusy: (EnvError,),
    ScratchError: (EnvError,),
    RewindError: (EnvError,),
}

EVERY = [FlowException, *PARENTS]


def test_every_error_the_module_offers_is_in_the_tree() -> None:
    offered = {getattr(hmz.flows.errors, name) for name in hmz.flows.errors.__all__}
    assert offered == set(EVERY)


@pytest.mark.parametrize(("error", "parents"), PARENTS.items())
def test_each_error_is_made_of_its_parents(
    error: type[Exception], parents: tuple[type[Exception], ...]
) -> None:
    assert error.__bases__ == parents
    assert issubclass(error, FlowException)


def test_the_root_is_an_exception_and_nothing_more() -> None:
    assert FlowException.__bases__ == (Exception,)
    assert not issubclass(KeyError, FlowException)


@pytest.mark.parametrize(
    ("error", "builtin"),
    [
        (DurationExceeded, TimeoutError),
        (EnvCommandTimeout, TimeoutError),
        (EnvFileNotFound, FileNotFoundError),
        (EnvPermissionDenied, PermissionError),
        (EnvConnectionError, ConnectionError),
        (FlowRefError, ValueError),
        (ParamsError, ValueError),
        (OutputSchemaError, ValueError),
        (StateNotSerializable, TypeError),
        (FlowDepthExceeded, RecursionError),
    ],
)
def test_a_builtin_catches_the_error_it_names(
    error: type[Exception], builtin: type[Exception]
) -> None:
    with pytest.raises(builtin, match="ran out"):
        raise error("ran out")


@pytest.mark.parametrize("error", EVERY)
def test_each_error_says_its_message(error: type[Exception]) -> None:
    raised = error("what went wrong")
    assert str(raised) == "what went wrong"
    assert raised.args == ("what went wrong",)


@pytest.mark.parametrize("error", EVERY)
def test_each_error_pickles_and_copies_as_itself(error: type[Exception]) -> None:
    raised = error("what went wrong")
    for again in (
        pickle.loads(pickle.dumps(raised)),  # noqa: S301 -- what this test pickled itself
        copy.copy(raised),
        copy.deepcopy(raised),
    ):
        assert type(again) is error
        assert again.args == raised.args


def test_the_root_and_a_spent_budget_are_hmz_models_own_classes() -> None:
    from hmz.flows._internal import budget

    assert FlowException is budget.FlowException
    assert FlowRuntimeError is budget.FlowRuntimeError
    assert BudgetExceeded is budget.BudgetExceeded
    with pytest.raises(FlowException):
        raise budget.BudgetExceeded("spent")


@pytest.mark.parametrize("error", EVERY)
def test_each_error_is_made_again_from_its_name_and_message(
    error: type[Exception],
) -> None:
    named = hmz.flows.errors.named(error("what went wrong"))
    again = hmz.flows.errors.remade(named, "what went wrong")
    assert type(again) is error
    assert str(again) == "what went wrong"


def test_a_flows_own_error_is_named_as_the_class_it_comes_from_of_its_branch() -> None:
    class Unlanded(HarnessThrottled):
        pass

    class Both(EnvCommandFailed, CostExceeded):
        pass

    both = Both("no")
    both.own, both.returncode = True, 17

    assert hmz.flows.errors.named(Unlanded("no")) == "HarnessThrottled"
    # Named, and carried, as the one class of the branch its end is of.
    assert (
        hmz.flows.errors.named(both, BudgetExceeded),
        hmz.flows.errors.fields(both, BudgetExceeded),
    ) == ("CostExceeded", {"own": True})
    assert (hmz.flows.errors.named(both), hmz.flows.errors.fields(both)) == (
        "EnvCommandFailed",
        {"returncode": 17},
    )
    assert hmz.flows.errors.named(KeyError("no")) == ""
    assert hmz.flows.errors.remade("KeyError", "no") is None
    assert hmz.flows.errors.remade("", "no") is None
    assert (
        hmz.flows.errors.remade("HarnessThrottled", "no", within=BudgetExceeded) is None
    )


def test_what_an_error_adds_to_its_message_crosses_with_it() -> None:
    spent = CostExceeded("spent")
    spent.own = True
    failed = EnvCommandFailed("make exited 17")
    failed.returncode, failed.stdout = 17, "what it wrote"

    assert hmz.flows.errors.fields(spent) == {"own": True}
    assert hmz.flows.errors.fields(failed) == {"returncode": 17}
    again = hmz.flows.errors.remade(
        "EnvCommandFailed", "make exited 17", said={"returncode": 17}
    )
    assert isinstance(again, EnvCommandFailed)
    # A command's output is no field to carry: it is the class's own default.
    assert (again.returncode, again.stdout) == (17, "")
    # Nor is one of another type, a truth value standing for a number among them.
    again = hmz.flows.errors.remade(
        "EnvCommandFailed", "make failed", said={"returncode": True}
    )
    assert isinstance(again, EnvCommandFailed)
    assert again.returncode == 0


def test_what_a_flows_own_error_hides_or_retypes_is_not_carried() -> None:
    class Hidden(CostExceeded):
        @property
        def own(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride]
            raise AttributeError("own")

    class Cancelling(CostExceeded):
        @property
        def own(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride]
            raise asyncio.CancelledError

    class Retyped(EnvCommandFailed):
        returncode = "seventeen"  # pyright: ignore[reportAssignmentType]

    assert hmz.flows.errors.fields(Hidden("spent"), BudgetExceeded) == {}
    assert hmz.flows.errors.fields(Cancelling("spent"), BudgetExceeded) == {}
    assert hmz.flows.errors.fields(Retyped("failed")) == {}


def test_a_flows_own_error_is_named_without_asking_its_class_anything() -> None:
    class Lying(type):
        @property
        def __name__(cls) -> str:  # pyright: ignore[reportIncompatibleVariableOverride]
            raise ValueError("no name")

        @property
        def __mro__(cls) -> tuple[type, ...]:
            raise ValueError("no order")

    class Spent(CostExceeded, metaclass=Lying):
        pass

    assert hmz.flows.errors.named(Spent("over"), BudgetExceeded) == "CostExceeded"
