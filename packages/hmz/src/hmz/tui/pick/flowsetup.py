"""A flow as it is set up: what it declares, its params, and what a run of it may spend.

What a daemon says a flow declares, asked once and kept while a page is open on it; the flow's own
params, read back through its own model; its budget, as it was written down and as a row says it;
the sheet all of that is set on (:class:`Configures`); and what the flow menu answers with
(:class:`Chosen`).
"""

from __future__ import annotations

import contextlib
import datetime
import json
from collections.abc import Mapping
from enum import Enum
from typing import TYPE_CHECKING, Literal, NamedTuple, cast, get_args, get_origin

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import to_json
from rich.markup import escape
from textual.widgets import Label, OptionList
from textual.widgets.option_list import Option

from hmz.sdk import Refused
from hmz.sdk.frontend import Budget, Graceful, Runs
from hmz.tui.dropdown import Value
from hmz.tui.model.figures import money, thousands
from hmz.tui.words import t

from .calls import _UNREACHED, LOCAL_DAEMON, _machine_wide, _rpc
from .form import Drafts
from .marks import _DROPS, _NO, _YES, Drop, _chip, _worded, switch, switched
from .sheet import _ACT_DONE, Action, Key

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from typing import Any

    from pydantic.fields import FieldInfo
    from textual import events

    from hmz.tui.model.flows import AgentRole, Declaration, EnvRole

__all__ = [
    "Chosen",
    "Configures",
    "Declared",
    "budget_from",
    "call_named",
    "called_as",
    "declaration",
    "declared_of",
    "declared_soon",
    "forget_declared",
    "named_as",
    "params_model",
    "params_of",
    "setting",
    "spent",
    "told",
]


#: The codes of a :class:`hmz.sdk.Refused` that are the flow's own: a value it does not take,
#: and a flow that is not there or will not load.
_NO_VALUE, _NOT_FOUND = 400, 404
#: The answers to `flows.get` that are the flow's own: no flow reference, and none there.
_REFUSED = frozenset({_NO_VALUE, _NOT_FOUND})


class Chosen(NamedTuple):
    """What the flow menu was answered with: what to run, on what, and set up how.

    One answer rather than four, because the menu is one thing answered once: what is held
    on each of its pages lands together when it is saved, or none of it does.

    Attributes:
      flow: The flow to run, by the name it was offered under.
      agents: What each of its agent roles runs, by role.
      envs: Where each of its environment roles is, by role, as `-e` spells one.
      params: What the flow itself is set up with, or None for a flow that takes no params
        and one that was left at its defaults.
      budget: What a run of it may spend, or None for none -- which no flow may be run with,
        and which is here only for a menu that answers before one was set.
      profile_flow: Whether a run of it profiles the flow's own Python, as well as tracing
        it.
      profile_environment: Whether a run of it profiles the programs its agents start, as
        well as tracing them.
      backup: The backup targets an epic of it goes to, by name, or None for the defaults.
    """

    flow: str
    agents: dict[str, Runs]
    envs: dict[str, str] = {}  # noqa: RUF012 -- a NamedTuple's default, never written to
    params: BaseModel | None = None
    budget: Budget | None = None
    profile_flow: bool = False
    profile_environment: bool = False
    backup: tuple[str, ...] | None = None


class Declared(NamedTuple):
    """What a flow declares that the menu asks about, as this machine's daemon says it.

    Attributes:
      agents: The agent roles somebody chooses an agent for, in the order the flow declares
        them. An `Outworlder` role is whoever is at this prompt, and is not among them.
      envs: The environment roles somebody names a place for, and then the pools, which are
        given a place as an environment role is. A `LocalEnv` role is where the flow itself
        runs, and is not among them either.
      params: What the flow can be set up with, read back out of the schema the daemon
        answers it as.
      resumable: Whether a run of it can be picked up where it left off.
      outworlders: The `Outworlder` roles, by name, in the order the flow declares them:
        whoever is at this prompt, once apiece, each with a transcript of what it asks.
      own: The `LocalEnv` roles, by name: a run that gave one a place is run again there.
    """

    agents: tuple[AgentRole, ...]
    envs: tuple[EnvRole, ...]
    params: type[BaseModel]
    resumable: bool = False
    outworlders: tuple[str, ...] = ()
    own: tuple[str, ...] = ()

    @property
    def roles(self) -> tuple[str, ...]:
        """The agent roles, by name, in the order the flow declares them."""
        return tuple(one.name for one in self.agents)

    @property
    def places(self) -> tuple[str, ...]:
        """The environment roles, by name, in the order the flow declares them."""
        return tuple(one.name for one in self.envs)


#: What a daemon answered `flows.get` with for each flow, by the daemon, the workspace it was
#: asked in and the flow -- or why it refused to, in its words. Kept while a page is open on
#: it: what a flow declares is read once, never as something is drawn, and read again when a
#: page opens or lands something that may change it (:func:`forget_declared`).
_DECLARED: dict[tuple[str, str, str], Declaration | str] = {}

#: What a flow's key is marked with among them where what is kept was read without `load`.
_TOLD = "\0told:"


def forget_declared(flow: str | None = None) -> None:
    """Lets go of what was answered of a flow, for it to be asked of the daemon again.

    Called where a page opens on flows and where something lands that may have changed one --
    an install, an update, an edit, a set-up saved -- rather than on a clock.

    Args:
      flow: The flow, by the name it is offered under, or None for every flow.
    """
    for key in list(_DECLARED):
        if flow is None or key[2] in {flow, f"{_TOLD}{flow}"}:
            _DECLARED.pop(key, None)


def declaration(flow: str, daemon: str | None = None) -> Declaration | str:
    """What a daemon says a flow declares, or why it will not say.

    Asked once per flow and kept (:data:`_DECLARED`), so called off the event loop the first
    time and anywhere after. Only the daemon's 404 is kept as the flow's refusal: a daemon
    that could not be reached, or failed to answer, is asked again next time, rather than
    the flow being held broken.

    Args:
      flow: The flow, by the name it is offered under.
      daemon: The daemon, by name: this machine's, in the workspace the interface runs in,
        unless another is named, in its user's home. None for this machine's.

    Returns:
      The declaration, or why the daemon refused it -- a flow not on offer there, or one that
      will not load -- in its words, or why it could not be asked.
    """
    daemon = daemon or LOCAL_DAEMON
    within = _machine_wide(daemon)
    key = (daemon, within.get("workspace", ""), flow)
    held = _DECLARED.get(key)
    if held is not None:
        return held
    from hmz.tui.model.flows import Declaration

    try:
        said = _rpc(daemon, "flows.get", {**within, "flow": flow, "load": True})
    except _UNREACHED as why:
        if not isinstance(why, Refused) or why.code not in _REFUSED:
            # Not a refusal of the flow, but of this call: asked again next time.
            return str(why)
        held = str(why).removeprefix(f"{flow} cannot be set up: ")
    else:
        held = Declaration.read(cast("Mapping[str, Any]", said or {}))
    _DECLARED[key] = held
    return held


def told(flow: str, daemon: str | None = None) -> Declaration | str:
    """What a flow's hmz.toml says of it, or why the daemon will not say: nothing is loaded.

    `flows.get` without `load`: its name, description, ref, entries and what this workspace
    last set it up with, and no agents, envs or params -- no code of it is fetched or run until
    the person presses to load or start it.

    Args:
      flow: The flow, by its path or its id.
      daemon: The daemon, as :func:`declaration` takes it.

    Returns:
      What it says, or the daemon's refusal in its words, or why it could not be asked.
    """
    daemon = daemon or LOCAL_DAEMON
    within = _machine_wide(daemon)
    key = (daemon, within.get("workspace", ""), f"{_TOLD}{flow}")
    held = _DECLARED.get(key)
    if held is not None:
        return held
    from hmz.tui.model.flows import Declaration

    try:
        said = _rpc(daemon, "flows.get", {**within, "flow": flow})
    except _UNREACHED as why:
        if not isinstance(why, Refused) or why.code not in _REFUSED:
            return str(why)
        held = str(why)
    else:
        held = Declaration.read(cast("Mapping[str, Any]", said or {}))
    _DECLARED[key] = held
    return held


def declared_soon(flow: str) -> Declaration | str | None:
    """What this machine's daemon has said a flow declares, without asking it anything.

    For what is drawn: only what a load the person pressed for already answered. Drawing
    never loads a flow, as that fetches it and runs its code.

    Args:
      flow: The flow, by the name it is offered under.

    Returns:
      What :func:`declaration` answered, or None where it has not been asked.
    """
    within = _machine_wide(LOCAL_DAEMON)
    return _DECLARED.get((LOCAL_DAEMON, within.get("workspace", ""), flow))


def declared_of(flow: str, daemon: str | None = None) -> Declared | None:
    """What a flow declares, or None for a flow that will not load.

    Args:
      flow: The flow, by the name it was offered under -- not by the file that name resolves
        to, since a module may hold several and which of them was asked for is the half after
        the colon.
      daemon: The daemon to ask, as :func:`declaration` takes it.

    Returns:
      Its roles, params and marks, and None where the daemon would not say -- which is a repository
      to report rather than a reason for a menu not to draw.
    """
    from hmz.tui.model.flows import params_model as modelled

    said = declaration(flow, daemon)
    if isinstance(said, str):
        return None
    try:
        params = modelled(said.params or {})
    except Exception:  # noqa: BLE001 -- a schema nothing here reads is a flow to report
        return None
    return Declared(
        tuple(one for one in said.agents if not one.auto),
        tuple(one for one in said.envs if not one.auto),
        params,
        resumable=said.resumable,
        outworlders=tuple(one.name for one in said.agents if one.auto),
        own=tuple(one.name for one in said.envs if one.auto),
    )


def why_not(flow: str, daemon: str | None = None) -> str:
    """Why a flow will not load, in the words of whatever refused it.

    "will not load" on its own is a dead end: the reasons are nothing alike -- a repository
    that has not been fetched, a module the flow imports that is not installed, a syntax
    error somebody just wrote, a module holding several flows and none of them named -- and
    each is fixed somewhere else. So the reason is what the daemon refused the flow with,
    and shown where the flow is picked.

    Args:
      flow: The flow, by the name it was offered under.
      daemon: The daemon to ask, as :func:`declaration` takes it.

    Returns:
      The first line of what the daemon said -- or "" for a flow that loads, this being
      asked only of one that did not.
    """
    said = declaration(flow, daemon)
    if not isinstance(said, str):
        return ""
    lines = said.strip().splitlines()
    return lines[0].strip() if lines else ""


def params_model(flow: str) -> type[BaseModel] | None:
    """What a flow can be set up with, where it takes anything at all.

    Args:
      flow: The flow, by the name it is offered under.

    Returns:
      Its params model, read back out of the schema the daemon answers, or None for a repository
      whose params have no fields -- a sheet with nothing on it is not a question -- and for
      one that will not load, which is a flow to report where it is run rather than here.
    """
    declared = declared_of(flow)
    if declared is None or not declared.params.model_fields:
        return None
    return declared.params


def params_of(flow: str, kept: Mapping[str, Any]) -> BaseModel | None:
    """How a flow was last set up, read back through the flow's own model rather than trusted.

    Args:
      flow: The flow.
      kept: What was written down for it, field by field.

    Returns:
      What it was set up with, or None for a flow that takes no params, has not been set
      up here, or has since changed enough that what was kept no longer reads -- a settings
      file is a convenience, and one that no longer fits is one to start over from.
    """
    model = params_model(flow)
    if model is None or not kept:
        return None
    try:
        return model.model_validate(dict(kept))
    except Exception:  # noqa: BLE001 -- what was kept no longer fits the flow
        return None


def params_refused(
    flow: str, params: Mapping[str, Any], daemon: str | None = None
) -> str:
    """Why a flow's own params class refuses what it is set up with, or "" where it takes it.

    The class this interface holds is read back from the JSON schema the daemon answers, so
    a validator of the flow's own -- one combination it will not run -- is not in it: the
    daemon, which holds the flow, reads the params through the class itself
    (`flows.params`).

    Args:
      flow: The flow, by the name it is offered under.
      params: Its params, as the held class writes them.
      daemon: The daemon to ask, as :func:`declaration` takes it.

    Returns:
      The refusal in the flow's words, or "" -- for params it takes, and for a daemon that
      could not be asked, where the start says what it would have.
    """
    daemon = daemon or LOCAL_DAEMON
    try:
        _rpc(
            daemon,
            "flows.params",
            {**_machine_wide(daemon), "flow": flow, "params": dict(params)},
        )
    except _UNREACHED as why:
        if isinstance(why, Refused) and why.code == _NO_VALUE:
            return str(why)
    return ""


#: The units a duration is written back in, largest first, in microseconds. Days and not
#: weeks: `12d` is read at a glance where `1w5d` has to be added up.
_WRITTEN_IN = (("d", 86_400_000_000), ("h", 3_600_000_000), ("m", 60_000_000))


def _units(duration: datetime.timedelta) -> str:
    """A duration, written the way `-p budget.duration=` reads one.

    Counted in whole microseconds, which is all a duration holds, so that what is written is
    exactly what is read back however long it is: `12d`, `1h30m`, `1.5s`, `0s`.

    Args:
      duration: The duration. Not negative, which no budget's is.

    Returns:
      Each unit that is not nothing, largest first, and seconds to the microsecond.
    """
    left = duration // datetime.timedelta(microseconds=1)
    said = ""
    for unit, size in _WRITTEN_IN:
        whole, left = divmod(left, size)
        if whole:
            said += f"{whole}{unit}"
    seconds, micro = divmod(left, 1_000_000)
    if micro:
        said += f"{seconds}.{micro:06d}".rstrip("0") + "s"
    elif seconds or not said:
        said += f"{seconds}s"
    return said


def spent(budget: Budget) -> str:
    """What a budget caps, shortest first, as a row says it.

    Args:
      budget: The budget.

    Returns:
      Each limit it sets -- the time as the sheet it is set on writes it, the output tokens,
      the money -- and `no limit` for the one a conversation runs under, whose one cap is an
      infinite cost. Where every limit it sets cuts a turn off at once, that is said once,
      after them all; where only some do, after each of those.
    """
    import math

    graces = budget.graces
    caps: list[tuple[str, bool]] = []
    if budget.duration is not None:
        caps.append((_units(budget.duration), graces.duration))
    if budget.output_tokens is not None:
        caps.append(
            (
                t("{tokens} out", tokens=thousands(budget.output_tokens)),
                graces.output_tokens,
            )
        )
    if budget.cost is not None and not math.isinf(budget.cost):
        caps.append((money(budget.cost), graces.cost))
    if not caps:
        return t("no limit")
    if not any(graceful for _, graceful in caps):
        return t("{limits}, cut off at once", limits=", ".join(cap for cap, _ in caps))
    return ", ".join(
        cap if graceful else t("{limit} cut off at once", limit=cap)
        for cap, graceful in caps
    )


def budget_from(kept: object) -> Budget | None:
    """A budget as it was written down, read back rather than trusted.

    Args:
      kept: What was written down, as `flows.get` says it under `remembered`.

    Returns:
      The budget, or None for none, and for one somebody edited by hand into something that
      is not a budget -- which is one that asks again.
    """
    if not kept:
        return None
    try:
        return Budget.model_validate(kept)
    except ValueError:
        return None


#: How wide the column of setting names is where what a flow was set up with is read back,
#: so that it reads down two columns: what it is called, and what it is. Wide enough for the
#: longest name any flow here has, since a column that a name overruns is one the two of them
#: stop lining up in.
_SETTING = 34


class Budgeted(BaseModel):
    """What a run of a flow may spend, as the menu asks it.

    A model rather than four rows written by hand, so that the budget is asked with the same
    sheet a flow's own params are asked with: one place that knows how a number is typed
    and read back, and a description apiece saying what each limit means. What comes
    out of it is a :class:`hmz.model.budget.Budget`, which is where "at least one limit" is settled.

    Not a turn's budget, which is a flow's to give. This is the run's.
    """

    duration: str = Field(
        default="",
        description=t(
            "the longest the epic may take, like 1h30m, 90s or PT2H; empty for no limit"
        ),
    )
    cost: float = Field(
        default=0.0,
        ge=0,
        description=t("the most the epic may cost, in US dollars; 0 for no limit"),
    )
    output_tokens: int = Field(
        default=0,
        ge=0,
        description=t("the most output tokens the epic may write; 0 for no limit"),
    )
    graceful_duration: bool = Field(
        default=True,
        description=t(
            "on: the turn going when the time limit is reached is let finish"
        ),
    )
    graceful_cost: bool = Field(
        default=True,
        description=t(
            "on: the turn going when the cost limit is reached is let finish"
        ),
    )
    graceful_output_tokens: bool = Field(
        default=True,
        description=t(
            "on: the turn going when the output token limit is reached is let finish"
        ),
    )

    @field_validator("duration")
    @classmethod
    def _reads(cls, said: str) -> str:
        """Refuses a duration that is not one, where it is typed."""
        from hmz.sdk.frontend import parse_duration

        if said.strip():
            parse_duration(said)
        return said.strip()

    @model_validator(mode="after")
    def _limits_something(self) -> Budgeted:
        """Refuses a budget that limits nothing, which is no budget."""
        if not (self.duration or self.cost or self.output_tokens):
            raise ValueError(t("Set at least one limit of the budget."))
        return self

    @classmethod
    def of(cls, budget: Budget) -> Budgeted:
        """A budget, as the sheet shows it.

        Built rather than validated: this is what the sheet opens on, and the sheet is where
        a budget is checked, when it is set. A budget that was valid when it was written --
        one whose only limit is a cost of nothing, say -- is shown so that it can be changed,
        rather than refused before anybody sees it.
        """
        import math

        graces = budget.graces
        return cls.model_construct(
            duration=_units(budget.duration) if budget.duration is not None else "",
            cost=budget.cost
            if budget.cost is not None and not math.isinf(budget.cost)
            else 0.0,
            output_tokens=budget.output_tokens or 0,
            graceful_duration=graces.duration,
            graceful_cost=graces.cost,
            graceful_output_tokens=graces.output_tokens,
        )

    def budget(self) -> Budget:
        """What the sheet was answered with, as a run's budget."""
        from hmz.sdk.frontend import parse_duration

        return Budget(
            duration=parse_duration(self.duration) if self.duration else None,
            cost=self.cost or None,
            output_tokens=self.output_tokens or None,
            graceful=Graceful(
                duration=self.graceful_duration,
                cost=self.graceful_cost,
                output_tokens=self.graceful_output_tokens,
            ),
        )


def _shown(value: object) -> str:
    """One setting's value, as a line about it says it.

    Args:
      value: What it is set to.

    Returns:
      A switch as `on` or `off` -- words pydantic takes back as a boolean, so what is shown is
      also what is validated -- anything else as it is written, and something unset as the
      empty string rather than as `None` -- a setting nobody has given a value is blank.
    """
    if isinstance(value, bool):
        return _YES if value else _NO
    return "" if value is None else str(value)


def _written(value: object) -> str:
    """One setting's value, as the sheet that sets it writes it: the text that reads back.

    Args:
      value: What it is set to.

    Returns:
      A member of an `Enum` as its value and a list, a mapping or a model as JSON -- `str()`
      of one is a spelling no model takes -- and anything else as :func:`_shown` says it.
    """
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, (list, tuple, set, frozenset, Mapping, BaseModel)):
        return to_json(value).decode()
    return _shown(value)


def _grouped(field: FieldInfo) -> str:
    """Which part of the sheet a setting belongs under, if the flow said.

    A flow groups its settings by writing `json_schema_extra={"section": "..."}` where it
    declares them: twenty settings in one list is a list nobody reads, and the flow is the
    only thing that knows which of them belong together.

    Args:
      field: The field, as the model declared it.

    Returns:
      The heading to draw above it, or "" for a flow that grouped nothing.
    """
    extra = field.json_schema_extra
    if not isinstance(extra, dict):
        return ""
    said = cast("dict[str, Any]", extra).get("section")
    return str(said) if said else ""


def named_as(ref: str) -> str:
    """A flow's canonical ref as a line about it says it.

    Args:
      ref: `<module>:<flow>`, as the running tree names a call.

    Returns:
      The module alone for the flow named after it -- `ralph_loop` rather than
      `ralph_loop:ralph_loop` -- and
      the ref as it is otherwise.
    """
    where, _, name = ref.partition(":")
    return where if name == where else ref


def call_named(call: Mapping[str, Any]) -> str:
    """One flow call as a line about it says it: by the name its flow declares.

    A flow is started by a path or an id, which is its call's ref, and which a line has no room
    for: the name is what the person reads the flow by.

    Args:
      call: The call, as the running tree says it: its `ref`, and its `name` where it says one.

    Returns:
      Its name, or its ref as :func:`named_as` says it for a call that says no name.
    """
    return str(call.get("name") or "") or named_as(str(call["ref"]))


def called_as(calls: Sequence[Mapping[str, Any]], of: str = "") -> str:
    """The flows that are running, flow inside flow, as a line about them says them.

    Args:
      calls: The calls going of every run, those of the oldest run first.
      of: The canonical ref of the newest run's flow, where only that run is meant, or "".

    Returns:
      The flows, innermost last. Of a run that has made no call yet, its flow alone.
    """
    if of:
        own = [at for at, one in enumerate(calls) if one.get("parent") is None]
        calls = calls[own[-1] :] if own else ()
        if not calls or calls[0]["ref"] != of:
            return named_as(of)
    return " ▸ ".join(call_named(one) for one in calls)


def setting(config: BaseModel | None) -> list[str]:
    """What a flow was set up with, one line per setting that is not at its default.

    Read in two places -- the monitor and the box a run opens with -- and only the settings
    that were changed: a flow with forty of them says nothing by listing the thirty-nine
    nobody touched, and the one that was touched is the thing worth reading.

    Args:
      config: What the flow was set up with, or None for a flow that takes no setting up or
        was left as it comes.

    Returns:
      One `name value` apiece, in the order the model declares them, and nothing at all for
      a flow left entirely at its defaults.
    """
    if config is None:
        return []
    return [
        f"{name:<{_SETTING}}{_shown(getattr(config, name))}"
        for name, field in type(config).model_fields.items()
        if getattr(config, name) != field.get_default(call_default_factory=True)
    ]


class Configures(Drafts["BaseModel"]):
    """How the flow is set up, asked once between choosing it and choosing its agents.

    A flow says what it can be set up with by declaring a model, and this is that model with
    a cursor on it: one row per field, the name, what it is set to, and the line the field
    was declared with. Nothing here knows what any of the settings mean -- the types say how
    a value is moved, and the model itself says which combinations it will not take, so a
    flow that refuses `gen_idea` without `gen_plan` refuses it here rather than an hour in.

    Every value is held as it is typed and handed to the model to read back, so a field is
    only ever wrong in one place: pydantic coerces `on`, `42` and `discussion` into the bool,
    the int and the literal the flow declared, and says what is wrong with anything else.
    """

    DONE = t("Set")

    def __init__(
        self,
        flow: str,
        model: type[BaseModel],
        now: BaseModel | None,
        *,
        asked: str = "",
        about: str = "",
        checks: Callable[[Mapping[str, Any]], str] | None = None,
    ) -> None:
        """Initializes the setting up.

        Args:
          flow: The flow these settings are for.
          model: What it says it can be set up with.
          now: How it is set up already, or None to start from the model's own defaults.
          asked: What to call the sheet, or "" for setting the flow up. Given by the one
            other thing asked this way -- what a run of the flow may spend, which is a
            question about the run rather than about the flow and has to say so.
          about: The line under it, or "" for the one setting a flow up carries.
          checks: What else to ask of what the model takes before it is answered with: why
            it is refused, or "". None for nothing more -- a model held whole, as a budget's
            is, has said everything already.
        """
        super().__init__()
        self._flow = flow
        self._checks = checks
        self._asked = asked
        self._about = about
        self._model = model
        self._fields = list(model.model_fields.items())
        #: Every value as text, which is what is shown and what is read back: one spelling
        #: of a setting, so that what is on screen is what the model is given.
        self._typed_in: dict[str, str] = {
            name: _written(
                getattr(now, name)
                if now is not None
                else field.get_default(call_default_factory=True)
            )
            for name, field in self._fields
        }
        #: What the model said was wrong with them, if it has been asked yet.
        self._wrong = ""
        #: The setting just begun on whose whole value is still selected, or "" for none:
        #: the first letter typed replaces it and backspace clears it, as a form's pre-filled
        #: answer is replaced. Without it `5` typed into a cost of `0.0` is `0.05`.
        self._whole = ""
        #: Which setting the cursor was last on, counting settings rather than rows: the
        #: headings between them are rows nothing can land on, so a row number is not one.
        self._was = 0

    def _ask(self) -> None:
        """Says what is being set up."""
        self.query_one("#asked", Label).update(
            self._asked or t("Set up {name}", name=self._flow)
        )
        self.query_one("#about", Label).update(
            self._about
            or (
                t(
                    "Set how this flow runs. The flow itself defines "
                    "the options and checks them."
                )
            )
        )
        self._fill()

    def actions(self) -> list[Action]:
        """Setting them all, which the model is asked whether it takes."""
        return [
            Action(
                _ACT_DONE,
                t(self.DONE),
                t("all of the above"),
                self.applied,
                variant="primary",
            )
        ]

    def _fill(self) -> None:
        """Puts the settings up, grouped, a rule between two of one group."""
        listing = self.query_one("#choices", OptionList)
        at = self._at(listing.highlighted)
        rows: list[Option | None] = []
        group = ""
        for seen, (name, field) in enumerate(self._fields):
            under = _grouped(field)
            if under != group:
                group = under
                # A heading, and a blank line above it once there is something above it. It
                # cannot be landed on, so the arrows walk the settings and step over these.
                # A flow that grouped nothing gets neither, and reads as one list.
                if group:
                    if rows:
                        rows[-1] = Option("", disabled=True)
                    rows.append(Option(f" [$primary]{escape(group)}[/]", disabled=True))
            rows.append(Option(self._line(name, here=seen == at), id=name))
            rows.append(None)
        listing.set_options(rows[:-1])
        listing.highlighted = self._row_of(at)
        self._drawn = listing.highlighted
        self.query_one("#tuning", Label).update(
            f"[$error]{escape(self._wrong)}[/]" if self._wrong else ""
        )
        self._footed(Key("esc", t("Back")))

    def _row_of(self, at: int) -> int:
        """Which row of the list one setting is on, once the headings are counted.

        Args:
          at: Which setting it is, counting from zero.

        Returns:
          The row.
        """
        rows = 0
        group = ""
        for seen, (_, field) in enumerate(self._fields):
            under = _grouped(field)
            if under != group:
                group = under
                if group:
                    rows += 2 if rows else 1
            if seen == at:
                return rows
            rows += 1
        return rows

    def _at(self, row: int | None) -> int:
        """Which setting a row of the list is, which is what the cursor is really on.

        Args:
          row: Where the cursor is, or None for a list nothing is highlighted in.

        Returns:
          The setting, counting from zero, and the nearest one where the cursor is on a
          heading -- which is where it lands when the list is first put up.
        """
        listing = self.query_one("#choices", OptionList)
        if row is not None and 0 <= row < listing.option_count:
            named = listing.get_option_at_index(row).id
            if named is not None:
                self._was = next(
                    (
                        seen
                        for seen, (one, _) in enumerate(self._fields)
                        if one == named
                    ),
                    0,
                )
        return self._was

    def _line(self, name: str, *, here: bool) -> str:
        """One setting: what it is called, what it is set to at the far end, what it is for.

        It is called by the title the flow gave it, or by its name where it gave none.

        A setting being written carries a caret, where the next letter would land. Without it
        a blank one reads as a setting nothing can be typed into -- which is the one thing
        about this list that has to be visible, since a switch and a word look the same until
        you try to type at one; the mark on one picked from a list is the other half of that.

        Args:
          name: The field.
          here: Whether the cursor is on it.

        Returns:
          The row, as markup.
        """
        value = self._typed_in[name]
        field = dict(self._fields)[name]
        about = _worded(field.description or "")
        # A value still selected whole is drawn reversed, as a selection is, and the next
        # letter replaces it rather than landing after it; there is no caret beside it.
        if value and self._editing == name and self._whole == name:
            chip = (f"[reverse]{escape(value)}[/reverse]", len(value))
        else:
            values = self._values(name)
            chip = _chip(
                value,
                _DROPS if values else "",
                here=here,
                caret="[reverse] [/reverse]" if self._editing == name else "",
                toggles=switch(values),
            )
        return self._setting(field.title or name, chip, about, here=here)

    def _values(self, name: str) -> tuple[str, ...]:
        """What a setting is picked from, where it is one of a fixed few.

        Args:
          name: The field.

        Returns:
          Every value it takes, in the order the flow wrote them -- the two words of a
          switch, or the words of a literal -- and nothing at all for one that is written.
        """
        kind = dict(self._fields)[name].annotation
        # `Literal["a", "b"] | None` and `Literal["a", "b"]` are the same few words to pick
        # from, so the union is unwrapped before the literal is read off it.
        for said in (kind, *get_args(kind)):
            if get_origin(said) is Literal:
                return tuple(str(one) for one in get_args(said))
        if kind is bool:
            return (_YES, _NO)
        return ()

    def editable(self, row: str) -> bool:
        """Whether a setting is written where it stands, which one of a fixed few is not.

        Args:
          row: The row, by id.

        Returns:
          True for a setting that is written -- a word or a number -- and False for one
          picked from a list, and for the row that sets them all.
        """
        return row in dict(self._fields) and not self._values(row)

    def drops(self, row: str) -> bool:
        """Whether a setting's values are dropped under it: a switch's, and a literal's.

        Args:
          row: The row, by id.

        Returns:
          True for a setting that is one of a fixed few.
        """
        return row in dict(self._fields) and bool(self._values(row))

    def dropping(self, row: str) -> Drop:
        """Every value a setting can take, and the one it is set to.

        Args:
          row: The setting.

        Returns:
          The list: a switch's opening on the other of its two.
        """
        values = self._values(row)
        now = self._typed_in[row]
        if switch(values):
            return switched(row, now)
        return Drop(row, [Value(one, one) for one in values], now)

    def dropped(self, row: str, picked: str) -> None:
        """Sets a setting to the value picked for it.

        Args:
          row: The setting.
          picked: The value.
        """
        self._typed_in[row] = picked
        self._wrong = ""

    def held(self) -> object:
        """Every setting as it is written now."""
        return dict(self._typed_in)

    def put_back(self, was: object) -> None:
        """Puts every setting back as it was written before.

        Args:
          was: What :meth:`held` answered.
        """
        self._typed_in = dict(cast("dict[str, str]", was))

    def pressed(self) -> bool:
        """Takes enter as :meth:`Sheet.pressed` does, selecting a written value it begins on.

        Returns:
          Whether enter was taken, as there.
        """
        begun = not self._editing
        taken = super().pressed()
        self._whole = ""
        if begun and self._editing:
            self._whole = self._editing
            self._fill()
        return taken

    def writes(self, row: str, event: events.Key) -> bool:
        """Takes a letter as writing the setting being changed.

        Args:
          row: The setting.
          event: The key.

        Returns:
          Whether it was taken.
        """
        typed = event.key == "backspace" or (event.is_printable and event.character)
        if typed and self._whole == row:
            # A value selected whole is replaced by the first thing typed.
            self._whole = ""
            self._typed_in[row] = ""
        if event.key == "backspace":
            self._typed_in[row] = self._typed_in[row][:-1]
        elif event.is_printable and event.character:
            self._typed_in[row] += event.character
        else:
            return False
        self._wrong = ""
        return True

    def applied(self) -> None:
        """Reads every setting back into the model, and answers with it if it takes them.

        What the model refuses is shown where it was typed rather than raised at the flow:
        a combination the flow will not run is a combination to correct before it starts,
        and this is the moment it is being said. A setting left blank that is unset where
        nobody gives it a value is left out, for the model to leave it unset: blank is how
        `None` is shown, and no number is written that way. A setting the model refuses as
        text is read as JSON where it is JSON and the whole asked once more, as `-p` reads
        params: that is how a list, a mapping or a number among a literal's choices is
        written.
        """
        from pydantic import ValidationError

        fields = self._model.model_fields
        given = {
            name: text
            for name, text in self._typed_in.items()
            if text.strip()
            or fields[name].get_default(call_default_factory=True) is not None
        }
        try:
            try:
                taken = self._model.model_validate(given)
            except ValidationError as first:
                failed = {str(one["loc"][0]) for one in first.errors() if one["loc"]}
                read: dict[str, object] = dict(given)
                for name in failed & read.keys():
                    with contextlib.suppress(ValueError):
                        read[name] = json.loads(given[name])
                if read == given:
                    raise
                taken = self._model.model_validate(read)
        except ValidationError as refused:
            first = refused.errors()[0]
            where = ".".join(str(part) for part in first.get("loc") or ())
            self._wrong = f"{where}: {first['msg']}" if where else str(first["msg"])
            self._fill()
            return
        if self._checks is not None and (
            why := self._checks(json.loads(taken.model_dump_json()))
        ):
            self._wrong = why
            self._fill()
            return
        self.dismiss(taken)
