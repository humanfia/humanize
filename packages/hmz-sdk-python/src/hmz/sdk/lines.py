"""An `hmz run` line, read: what `hmz run` and :meth:`hmz.sdk.Hmz.read` take.

The options are read here, and whatever of their values needs nothing of the machine to read:
`-p` and the budget (:mod:`hmz.model.budget`), and the items and roles of `-a` and `-e`
(:func:`hmz.model.role_items`). What `-a` and `-e` name -- a CLI by its profile, a virtual
nous, a driver there is, a runtime and the workdir it was saved with -- is the machine's to say,
so this machine's daemon reads them (`flows.parse`), for the workspace the line runs in: once,
and only for a line that has either. `--help`, and a line refused for anything else, reach no
daemon.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from hmz.sdk._internal.model import (
    AgentSpecError,
    EnvSpecError,
    Refused,
    SpecError,
    role_items,
)

if TYPE_CHECKING:
    import os

    from hmz.sdk._internal.model.budget import Budget
    from hmz.sdk._internal.model.kinds import AgentSpec, EnvSpec

__all__ = ["Line", "read", "validate_env_spec"]

#: Unified environment spec grammar: DRIVER[@MACHINE][/WORKDIR] or DRIVER@[ADDRESS]/WORKDIR.
_ENV_SPEC = re.compile(
    r"^(?P<driver>[a-z][a-z0-9-]*)"
    r"(?:@(?:\[(?P<host>(?:[^\s@/\[\]:]+@)?[^\s@/\[\]:]+(?::\d{1,5})?)\]"
    r"|(?P<machine>[A-Za-z0-9][A-Za-z0-9._-]*)))?"
    r"(?P<workdir>/[\x21-\x7e]*)?$"
)


def validate_env_spec(spec: str, option: str = "--flow-env") -> str:
    """Validates one env spec against the unified driver grammar.

    Args:
      spec: The env spec (`DRIVER[@MACHINE][/WORKDIR]` or `DRIVER@[ADDRESS]/WORKDIR`).
      option: Option name for diagnostics (`--flow-env` or `-e`).

    Returns:
      The validated spec string.

    Raises:
      EnvSpecError: If `spec` does not conform to the unified grammar.
    """
    if not spec or not _ENV_SPEC.match(spec):
        raise EnvSpecError(
            f"{option} {spec!r}: expected DRIVER[@MACHINE][/WORKDIR] or "
            "DRIVER@[ADDRESS]/WORKDIR"
        )
    return spec


class Line(NamedTuple):
    """An `hmz run` line, read.

    Attributes:
      flow: The flow, as the line named it.
      task: What it is to do.
      agents: What each agent role is given, in the order the line wrote them.
      envs: What each environment role is given, likewise.
      params: Each param as the line wrote it, which the flow's own model reads.
      budget: What the run may spend, as its `-p budget.<limit>=` said, or None where the
        line said nothing of it.
      profile_flow: Whether to sample the flow's own Python while the run goes.
      profile_environment: Whether to profile the programs the run's agents start, as well as
        trace them.
      resume: Whether to pick up the newest run of the flow here that can be.
      as_json: Whether a program is reading the run rather than a person.
      backup: The backup targets the epic goes to, by name, or None for the defaults.
    """

    flow: str
    task: str
    agents: tuple[AgentSpec, ...] = ()
    envs: tuple[EnvSpec, ...] = ()
    params: dict[str, str] = {}  # noqa: RUF012 -- a NamedTuple's default, never written to
    budget: Budget | None = None
    profile_flow: bool = False
    profile_environment: bool = False
    resume: bool = False
    as_json: bool = False
    backup: tuple[str, ...] | None = None
    flow_env: str | None = None


def read(
    argv: list[str],
    workspace: str | os.PathLike[str] | None,
    *,
    colour: bool = True,
) -> Line:
    """Reads an `hmz run` line.

    Only the line: which roles the flow has, and whether it needs a budget, are asked of the
    flow once it is checked, so that `--help` loads no flow and pays for no driver.

    Args:
      argv: What followed the command name.
      workspace: The workspace the line runs in, or None for wherever this is run: what `-a`
        and `-e` are read for, and only looked at where the line has either.
      colour: False to write its help and its errors without escapes, whatever reads them.

    Returns:
      The line.

    Raises:
      SystemExit: For a line that is not one, as argparse rejects it -- an unknown flag, no
        flow or task, or an `-a`, `-e` or `-p` that cannot be read.
      OSError: For a line with `-a` or `-e`, where this machine's daemon cannot be reached or
        started, or its session ends before it has answered.
      Refused: For a line with `-a` or `-e` the daemon refuses to read for anything but what
        they say, with its message and code.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="hmz run",
        description="Run an agent flow in this directory.",
        allow_abbrev=False,
    )
    if not colour:
        # Read by the versions of argparse that colour what they write, and by no other.
        vars(parser)["color"] = False
    parser.add_argument(
        "-f",
        "--flow",
        required=True,
        metavar="FLOW",
        help="the flow to run: a path (./DIR, ../DIR, /DIR, ~/DIR) or an id "
        "(github.com/OWNER/REPO[/DIR][@VERSION], HOST/REPO[//DIR][@VERSION]), with :ENTRY "
        "after it for an entry other than main",
    )
    parser.add_argument(
        "-a",
        "--agents",
        action="append",
        default=[],
        metavar="ROLE=SPEC[,...]",
        help="what an agent role runs: ROLE=CLI[@PROVIDER]/MODEL[:EFFORT], where CLI is "
        "e.g. claude or codex; comma-separate or repeat for more roles",
    )
    parser.add_argument(
        "-e",
        "--envs",
        action="append",
        default=[],
        metavar="ROLE=SPEC[,...]",
        help="environment role binding (including LocalEnv override): "
        "ROLE=DRIVER[@MACHINE][/WORKDIR] or ROLE=DRIVER@[ADDRESS]/WORKDIR",
    )
    parser.add_argument(
        "--flow-env",
        default=None,
        metavar="SPEC",
        help="flow execution environment: DRIVER[@MACHINE][/WORKDIR] or "
        "DRIVER@[ADDRESS]/WORKDIR",
    )
    parser.add_argument(
        "-p",
        "--params",
        action="append",
        default=[],
        metavar="KEY=VALUE[,...]",
        help="a flow param, read as its type or as JSON; budget.duration, budget.cost "
        "(USD), budget.output_tokens and budget.graceful -- or budget.graceful.<limit> "
        "for one limit -- set what the run may spend, which is required",
    )
    parser.add_argument(
        "--profile-flow",
        action="store_true",
        help="sample the flow's own Python while the run goes, so the run's trace shows "
        "where the flow spent its time between and around the turns",
    )
    parser.add_argument(
        "--profile-environment",
        action="store_true",
        help="sample the programs the agents start while the run goes, so the run's trace "
        "shows what each turn spent its time on beside the turn",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="pick up the newest run of this flow here, if the flow can be picked up",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="write the run to stdout as NDJSON, one object per event, for a program "
        "to read",
    )
    parser.add_argument(
        "--backup",
        action="append",
        metavar="NAME",
        help="a backup target in settings to back the epic up to, repeatable; none "
        "alone disables backups and cannot be combined with named targets; the "
        "default targets when not given",
    )
    parser.add_argument(
        "task",
        help="what the flow is to do, after -- if it starts with a dash",
    )
    args = parser.parse_args(argv)
    backup: list[str] | None = args.backup
    if backup is not None and "none" in backup:
        if set(backup) != {"none"}:
            parser.error(
                "--backup none cannot be combined with named targets; use --backup none "
                "alone to disable backups, or --backup NAME to select targets"
            )
        backup = []

    from hmz.sdk._internal.model.budget import parse_budget, parse_params

    try:
        params, budget = parse_params(args.params), parse_budget(args.params)
        # What needs nothing of the machine to refuse is refused before any daemon is asked.
        role_items(args.agents, "-a", AgentSpecError, allow_duplicates=True)
        for _role, item in role_items(args.envs, "-e", EnvSpecError):
            validate_env_spec(item.partition("=")[2], "-e")
        flow_env = (
            validate_env_spec(args.flow_env, "--flow-env")
            if args.flow_env is not None
            else None
        )
    except SpecError as bad:
        parser.error(str(bad))
    agents: tuple[AgentSpec, ...] = ()
    envs: tuple[EnvSpec, ...] = ()
    if args.agents or args.envs:
        from hmz.sdk._internal import where
        from hmz.sdk._internal.rpc import Code
        from hmz.sdk.client import Client

        at = where.workspace(workspace)
        try:
            with Client.local(kind="sdk") as client:
                parsed = client.flows.parse(args.agents, args.envs, workspace=at)
            agents, envs = parsed.agents, parsed.envs
        except Refused as why:
            if why.code == Code.REFUSED:
                parser.error(str(why))
            if why.code == Code.UNAVAILABLE:
                # A session that ended under the call is a daemon not reached.
                raise ConnectionError(str(why)) from why
            raise
    return Line(
        flow=args.flow,
        task=args.task,
        agents=agents,
        envs=envs,
        params=params,
        budget=budget,
        profile_flow=args.profile_flow,
        profile_environment=args.profile_environment,
        resume=args.resume,
        as_json=args.as_json,
        backup=None if backup is None else tuple(backup),
        flow_env=flow_env,
    )
