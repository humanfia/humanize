"""What `driver.info` answers: a harness's profile, and what else its driver can do."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from hmz.drivers.harnessdriving.kinds import reported
from hmz.harnessdrivers._engine import harnessed

if TYPE_CHECKING:
    from hmz.drivers._internal.model.accounts import Way
    from hmz.harnessdrivers._engine.harnessed import HarnessDriver
    from hmz.harnessdrivers.profile import Profile

__all__ = ["described", "profiled"]

#: The fields of a profile that are said as they are, a tuple as a list.
_PLAIN = (
    "name",
    "aliases",
    "home_var",
    "home_dir",
    "logs",
    "efforts",
    "home_in",
    "encodes",
    "sessions",
    "told",
    "skills",
    "shared",
    "config",
    "works",
    "rewrites",
    "outside",
    "lodges",
    "secures",
    "records",
    "home_flag",
    "beyond",
    "swarms",
    "searches",
    "silence",
    "restarts",
    "resumes",
    "shares",
    "forks",
    "preloads",
    "creds",
    "ambient",
    "endpoint",
    "journal",
    "installs",
    "hosts",
)


def described(driver: HarnessDriver) -> dict[str, Any]:
    """The whole of what a driver says it is, a capability it lacks being null or false."""
    return {
        "counts": reported(driver),
        "profile": profiled(driver.profile),
        "models": (
            {"advisory": list(driver.listing().advisory)}
            if isinstance(driver, harnessed.CanListModels)
            else None
        ),
        "accounts": (
            {
                "ways": (said := driver.accounting()).ways,
                "local": said.local,
                "unaccounted": said.unaccounted,
            }
            if isinstance(driver, harnessed.CanAccount)
            else None
        ),
        "mirror": (
            {
                "state_paths": list((kept := driver.mirroring()).state_paths),
                "launched": list(kept.launched),
            }
            if isinstance(driver, harnessed.CanMirror)
            else None
        ),
        "adoption": (
            {
                "carried": (held := driver.adoption()).carried,
                "package": held.package,
            }
            if isinstance(driver, harnessed.CanAdopt)
            else None
        ),
        "tally": (
            {
                "everywhere": (row := driver.tallying()).everywhere,
                "kinds": [list(pair) for pair in row.kinds],
            }
            if isinstance(driver, harnessed.CanTally)
            else None
        ),
        "install": (
            {
                "requirement": (needs := driver.installing()).requirement,
                "programless": needs.programless,
            }
            if isinstance(driver, harnessed.CanInstall)
            else None
        ),
        "traces": isinstance(driver, harnessed.CanReadTraces),
        "skills": isinstance(driver, harnessed.CanListSkills),
    }


def profiled(profile: Profile) -> dict[str, Any]:
    """A profile, field by field."""
    said = {name: _plain(getattr(profile, name)) for name in _PLAIN}
    said["hooks"] = (
        {"seam": profile.hooks.seam, "name": profile.hooks.name}
        if profile.hooks is not None
        else None
    )
    said["bundles"] = [
        {
            "path": one.path,
            "says": one.says,
            "digest": one.digest,
        }
        for one in profile.bundles
    ]
    said["ways"] = [_way(one) for one in profile.ways]
    said["signs"] = [{"fault": one.fault, "says": one.says} for one in profile.signs]
    said["launchers"] = [
        {"path": one.path, "keys": list(one.keys), "trust_only": one.trust_only}
        for one in profile.launchers
    ]
    return said


def _way(way: Way) -> dict[str, Any]:
    return {
        "name": way.name,
        "about": way.about,
        "argv": list(way.argv),
        "asks": [
            {
                "env": one.env,
                "about": one.about,
                "secret": one.secret,
                "keep": one.keep,
                "fixed": one.fixed,
            }
            for one in way.asks
        ],
        "sets": [list(pair) for pair in way.sets],
        "args": list(way.args),
        "stdin": way.stdin,
    }


def _plain(value: object) -> object:
    if isinstance(value, tuple):
        return [_plain(one) for one in cast("tuple[object, ...]", value)]
    return value
