"""The accounts and catalogues the owner sends, and what a harness says it runs under one."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any

from hmz.drivers._internal.model.accounts import Model, Provider
from hmz.drivers._internal.wire import Fault
from hmz.harnessdrivers._engine import providers

from .faults import raised, told, unrecoverable

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from hmz.drivers._internal.peer import Cancelled
    from hmz.harnessdrivers.profile import Profile

    from .params import Account, Listed

__all__ = ["lend", "models", "offers", "runner"]


def lend(account: Account, names: Sequence[str], harness: str) -> Provider:
    """Has this process use an account as it was sent, in place of any store on disk.

    Args:
      account: The account.
      names: Every name its harness answers to.
      harness: The harness's own name, which the account is lent under.

    Raises:
      Fault: That the harness cannot be configured at it, where it is another harness's.
    """
    if account.cli not in names:
        raise unrecoverable(
            f"{harness} cannot run as {account.name}, an account of {account.cli}"
        )
    one = Provider(
        cli=harness,
        name=account.name,
        way=account.way,
        env=dict(account.env),
        args=tuple(account.args),
        made=account.made,
    )
    at = None if account.directory is None else Path(account.directory)
    providers.lend(one, at)
    return one


def offers(harness: str, account: str, offered: Sequence[Listed] | None) -> None:
    """Says what an account was last known to run, nothing where the owner has no list."""
    providers.offers(
        harness,
        account,
        [Model(one.name, tuple(one.efforts), one.swarms) for one in offered or ()],
    )


def models(
    profile: Profile, account: str, *, kept: bool, cancelled: Cancelled
) -> list[dict[str, Any]] | None:
    """The models a harness runs under an account, or None for `kept` ones that stand.

    Raises:
      Fault: That the harness is not installed or could not say.
    """
    from hmz.harnessdrivers._engine import models as catalogue
    from hmz.harnessdrivers._engine.owned import Missing, Refused

    try:
        found = catalogue.listed(profile, account, kept=kept, runs=runner(cancelled))
    except Missing as why:
        raise told("HarnessNotInstalled", str(why.strerror)) from why
    except FileNotFoundError as why:
        raise told("HarnessNotInstalled", f"{profile.name}: {why}") from why
    except subprocess.TimeoutExpired as why:
        raise unrecoverable(
            f"{profile.name} did not say what it runs within {why.timeout:.0f}s"
        ) from why
    except Refused as why:
        raise raised(why, profile.name) from why
    except (OSError, ValueError) as why:
        raise unrecoverable(str(why)) from why
    if found is None:
        return None
    return [
        {"name": one.name, "efforts": list(one.efforts), "swarms": one.swarms}
        for one in found
    ]


def runner(
    cancelled: Cancelled,
) -> Callable[..., subprocess.CompletedProcess[Any]]:
    """Runs a command as the engine's own :func:`run` does, ended once given up."""
    from hmz.harnessdrivers._engine.launch import Launch

    def run(
        argv: Sequence[str],
        *,
        input: str,  # noqa: A002 -- as `subprocess.run` names it
        env: dict[str, str],
        timeout: float,
        capture_output: bool,
        text: bool,
        check: bool,
        cwd: str | None = None,
    ) -> subprocess.CompletedProcess[Any]:
        del capture_output, text, check  # Always so, as the one asking says.
        if cancelled:
            raise Fault.cancelled()
        launch = Launch.of(argv)
        start = launch.start()
        ran = start.owner.runs(
            start,
            launch,
            input=input.encode(),
            env=env,
            cwd=cwd,
            timeout=timeout,
            given_up=cancelled,
        )
        out, err = (
            io.TextIOWrapper(
                io.BytesIO(said), encoding="utf-8", errors="replace"
            ).read()
            for said in (ran.stdout, ran.stderr)
        )
        return subprocess.CompletedProcess(list(launch), ran.returncode, out, err)

    return run
