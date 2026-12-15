"""``hmz update`` -- this install of Humanize, moved to its newest release.

Moved by whatever installed it, rather than by a copy of what that tool does: `uv tool
upgrade` for a uv tool, `pipx upgrade` for a pipx one -- each keeping the extras it was
installed with -- and pip, or uv's pip, for an environment somebody made, asked for the
extras whose packages are there. An install from a checkout or a URL is that source's to
move, and is said to be. What is running keeps running the release it started under: the
daemon holding this machine's epics included, which is said where there is one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

__all__ = ["update"]

#: What `uv tool` and pipx each leave in an environment they made.
_UV_TOOL = "uv-receipt.toml"
_PIPX = "pipx_metadata.json"


def update(argv: list[str]) -> int:
    """Updates hmz to its newest release, however it was installed.

    Args:
      argv: What followed the command name.

    Returns:
      Zero once it is the newest release; one where it could not be made so.
    """
    import argparse

    argparse.ArgumentParser(
        prog="hmz update",
        allow_abbrev=False,
        description="Update hmz to its newest release, with whatever installed it.",
    ).parse_args(argv)

    from packaging.version import Version

    how = _how()
    if isinstance(how, str):
        print(f"hmz update: {how}", file=sys.stderr)
        return 1
    # Installed, as `_how` found: its metadata says which release this is.
    running = _running()
    from .output import Out

    # A daemon being started takes seconds, and a line saying nothing for them looks like
    # one that did nothing.
    with Out() as out:
        out.spins(lambda: "asking the daemon for the newest release")
        newest = _newest()
    if isinstance(newest, OSError):
        print(
            f"hmz update: the daemon could not be asked for the newest release: {newest}",
            file=sys.stderr,
        )
        return 1
    if not newest or Version(newest) <= Version(running):
        print(f"hmz {running} is the newest release")
        return 0
    # Flushed: what the installer writes next goes to the same terminal, on its own.
    print(f"Updating hmz {running} to {newest}: {' '.join(how)}", flush=True)
    done = subprocess.run(how, check=False)
    if done.returncode:
        print(f"hmz update: {how[0]} exited {done.returncode}", file=sys.stderr)
        return 1
    now = _installed()
    if now != newest:
        print(
            f"hmz update: {how[0]} left hmz at {now or 'an unknown version'}, "
            f"not {newest}",
            file=sys.stderr,
        )
        return 1
    print(f"Updated hmz to {newest}")
    if (pid := _daemon()) is not None:
        print(
            f"Epics running on this machine keep hmz {running} until they end; "
            f"the daemon (pid {pid}) moves to hmz {newest} once it restarts"
        )
    return 0


def _newest() -> str | OSError:
    """The newest release this machine's daemon has learned, started where none runs.

    It is what the daemon tells every client as it says hello: a release newer than the one
    the daemon runs, asked of PyPI, or of where the setting `releases` points, at most once a
    day, and "" where it knows of none.

    Returns:
      The release, or "" for none newer; or why the daemon could not be asked.
    """
    from hmz.sdk.client import Client

    try:
        with Client.local(kind="cli", newest=True) as client:
            return client.newer
    except OSError as why:
        return why


def _daemon() -> int | None:
    """The pid of this machine's daemon, or None where none is listening.

    The daemon itself, whether or not it holds a host: it is what runs the old release.
    """
    from hmz import where

    try:
        at = where.at()
        pid = where.held(at).get("pid")
        if pid is not None:
            where.connects(at, 1.0).close()
    except OSError:
        return None
    return pid


def _how() -> list[str] | str:
    """The line that moves this install to the newest release, or why there is none."""
    try:
        installed = distribution("hmz")
    except PackageNotFoundError:
        return "hmz is not installed here, only run from its source"
    source = installed.read_text("direct_url.json")
    if source:
        import json

        url = _bare(json.loads(source).get("url", ""))
        return f"hmz was installed from {url}, not PyPI; update it there"
    prefix = Path(sys.prefix)
    if (prefix / _UV_TOOL).is_file():
        return _found("uv", "tool", "upgrade", "hmz")
    if (prefix / _PIPX).is_file():
        return _found("pipx", "upgrade", "hmz")
    extras = _extras()
    wanted = f"hmz[{','.join(extras)}]" if extras else "hmz"
    import importlib.util

    if importlib.util.find_spec("pip") is not None:
        return [sys.executable, "-Pm", "pip", "install", "--upgrade", wanted]
    return _found(
        "uv", "pip", "install", "--python", sys.executable, "--upgrade", wanted
    )


def _bare(url: str) -> str:
    """A URL with nothing signed into it: no user or password, no query, no fragment.

    What an install was made from is printed, and a private index or a repository is often
    reached with a token in its URL -- as the user, or as a query parameter.
    """
    from urllib.parse import urlsplit, urlunsplit

    try:
        split = urlsplit(url)
        host = split.hostname or ""
        port = split.port
    except ValueError:
        return "a URL that could not be read"
    if ":" in host:
        host = f"[{host}]"
    where = f"{host}:{port}" if port is not None else host
    return urlunsplit((split.scheme, where, split.path, "", ""))


def _found(program: str, *args: str) -> list[str] | str:
    """A line running a program on `PATH`, or why it cannot be run."""
    at = shutil.which(program)
    if at is None:
        return f"{program} installed hmz but is not on PATH"
    return [at, *args]


def _extras() -> list[str]:
    """The extras whose packages are all installed, but those naming only hmz's own others.

    pip writes down no extras, so they are read off what is there: `all` is `hmz[...]` of
    the others, and is taken by taking them.
    """
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    installed = distribution("hmz")
    needs = [Requirement(one) for one in installed.requires or []]
    found: list[str] = []
    for extra in installed.metadata.get_all("Provides-Extra") or []:
        theirs = [
            one
            for one in needs
            if one.marker is not None
            and one.marker.evaluate({"extra": extra})
            and not one.marker.evaluate({"extra": ""})
            and canonicalize_name(one.name) != "hmz"
        ]
        if theirs and all(_there(one.name) for one in theirs):
            found.append(extra)
    return found


def _there(name: str) -> bool:
    """Whether a distribution is installed beside this one."""
    try:
        distribution(name)
    except PackageNotFoundError:
        return False
    return True


def _running() -> str:
    """The release of hmz this process runs, as its installed metadata says.

    Read before anything is installed, which a fresh interpreter (:func:`_installed`) would
    then read as the newer one.
    """
    from importlib.metadata import version

    return version("hmz")


def _installed() -> str:
    """The version of hmz installed now, asked of a fresh interpreter, or "" where none says."""
    said = subprocess.run(
        [
            sys.executable,
            "-Pc",
            "from importlib.metadata import version; print(version('hmz'))",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return said.stdout.strip() if said.returncode == 0 else ""
