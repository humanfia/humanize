"""``hmz update`` -- this install of Humanize, moved to its newest release.

Moved by whatever installed it, rather than by a copy of what that tool does: `uv tool
upgrade` for a uv tool, `pipx upgrade` for a pipx one -- each keeping the extras it was
installed with -- and pip, or uv's pip, for an environment somebody made, asked for the
extras whose packages are there. An install from a checkout or a URL is that source's to
move, and is said to be. The programs of a release are in no package: they are fetched beside it
(:mod:`hmz.cli.programs`), by the release installed and not by the one it takes the place of.
What is running keeps running the release it started under: the
daemon holding this machine's epics included, which is said where there is one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from importlib.metadata import Distribution

    from packaging.requirements import Requirement

__all__ = ["update"]

#: What `uv tool` and pipx each leave in an environment they made.
_UV_TOOL = "uv-receipt.toml"
_PIPX = "pipx_metadata.json"


def update(argv: list[str]) -> int:
    """Updates hmz to its newest release, however it was installed.

    Args:
      argv: What followed the command name.

    Returns:
      Zero once it is the newest release, and its programs are there; three if unreachable; one
      on failure.
    """
    import json

    from .parsing import Parser
    from .tree import DONE, REFUSED, UNREACHED

    parser = Parser(
        prog="hmz update",
        allow_abbrev=False,
        description="Update hmz to its newest release, preserving installed extras.",
    )
    parser.add_argument(
        "--programs",
        action="store_true",
        help="fetch the programs of the installed release where they are not there, "
        "and update nothing",
    )
    parser.add_argument(
        "--json", action="store_true", help="print JSON instead of text"
    )
    parser.add_argument(
        "--no-color", action="store_true", help="print without terminal colours"
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="quiet output")
    parser.add_argument("-v", "--verbose", action="store_true", help="verbose output")
    args = parser.parse_args(argv)

    from packaging.version import Version

    from . import programs
    from ._internal.reach import daemon as daemon_bin

    quiet = args.quiet or args.json

    def _tells(previous: str, current: str, installer: str) -> None:
        """Writes what `--json` is told, whether or not there was anything to update."""
        print(
            json.dumps(
                {
                    "previous": previous,
                    "current": current,
                    "updated": current != previous,
                    "installer": installer,
                },
                ensure_ascii=False,
            )
        )

    def _fail(code: int, message: str, status: int = REFUSED) -> int:
        if args.json:
            print(
                json.dumps(
                    {"error": {"code": code, "message": message}},
                    ensure_ascii=False,
                )
            )
        else:
            print(f"hmz update: {message}", file=sys.stderr)
        return status

    if args.programs:
        try:
            fetched = programs.fetches(quiet=quiet)
        except programs.Unfetched as why:
            return _fail(0, str(why))
        of = programs.release()
        assert of is not None  # noqa: S101 -- or nothing could be fetched
        at = daemon_bin.programs()
        if args.json:
            said = {"version": of.version, "path": str(at), "fetched": fetched}
            print(json.dumps(said, ensure_ascii=False))
        else:
            print(f"The programs of hmz {of.version} are in {at}")
        return DONE

    chosen = _how()
    if isinstance(chosen, str):
        return _fail(0, chosen)
    installer, how = chosen
    # Installed, as `_how` found: its metadata says which release this is.
    running = _running()
    try:
        programs.brings(quiet=quiet)
    except programs.Unfetched as why:
        newest = why
    else:
        if quiet:
            newest = _newest()
        else:
            from .output import Out

            with Out() as out:
                out.spins(lambda: "asking the controller for the newest release")
                newest = _newest()
    if isinstance(newest, OSError):
        return _fail(
            503,
            f"the controller could not be asked for the newest release: {newest}",
            status=UNREACHED,
        )
    if not newest or Version(newest) <= Version(running):
        try:
            # An hmz of no release has none, and is told so only where it is asked for them.
            if programs.release() is not None:
                programs.fetches(quiet=quiet)
        except programs.Unfetched as why:
            return _fail(0, f"hmz {running} is the newest release, but {why}")
        if args.json:
            _tells(running, running, installer)
        else:
            print(f"hmz {running} is the newest release")
        return DONE
    if not args.json and not args.quiet:
        print(f"Updating hmz {running} to {newest}: {' '.join(how)}", flush=True)
    done = subprocess.run(
        how,
        check=False,
        stdout=subprocess.DEVNULL if args.json else None,
        stderr=subprocess.DEVNULL if args.json else None,
    )
    if done.returncode:
        return _fail(0, f"{how[0]} exited {done.returncode}")
    now, mends = _installed()
    if now != newest:
        return _fail(
            0,
            f"{how[0]} left hmz at {now or 'an unknown version'}, not {newest}",
        )
    if mends:
        return _fail(
            0,
            f"{how[0]} left files of hmz {newest} missing; put them back with: {mends}",
        )
    if why := _fetches(quiet=quiet):
        return _fail(0, f"hmz is at {newest} now, but {why}")
    if args.json:
        _tells(running, newest, installer)
    else:
        print(f"Updated hmz to {newest}")
        if (pid := _daemon()) is not None:
            print(
                f"Runs active on this machine keep hmz {running} until they end; "
                f"the controller (pid {pid}) moves to hmz {newest} once it restarts"
            )
    return DONE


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
    from hmz.cli._internal import where

    try:
        at = where.at()
        pid = where.held(at).get("pid")
        if pid is not None:
            where.connects(at, 1.0).close()
    except OSError:
        return None
    return pid


def _how() -> tuple[str, list[str]] | str:
    """What installed this, and its line to the newest release; or why there is none."""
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
        return _found("uv tool", "upgrade", "hmz")
    if (prefix / _PIPX).is_file():
        return _found("pipx", "upgrade", "hmz")
    extras = _extras()
    wanted = f"hmz[{','.join(extras)}]" if extras else "hmz"
    import importlib.util

    if importlib.util.find_spec("pip") is not None:
        line = [sys.executable, "-Pm", "pip", "install", "--upgrade", wanted]
        return "pip", line
    return _found("uv pip", "install", "--python", sys.executable, "--upgrade", wanted)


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


def _found(installer: str, *args: str) -> tuple[str, list[str]] | str:
    """An installer and its line, run off `PATH`; or why it cannot be run."""
    program, *command = installer.split()
    at = shutil.which(program)
    if at is None:
        return f"{program} installed hmz but is not on PATH"
    return installer, [at, *command, *args]


def _extras() -> list[str]:
    """The extras whose packages are all installed, but those naming only hmz's own others.

    pip writes down no extras, so they are read off what is there: `all` is `hmz[...]` of
    the others, and is taken by taking them.
    """
    from packaging.utils import canonicalize_name

    installed = distribution("hmz")
    found: list[str] = []
    for extra in installed.metadata.get_all("Provides-Extra") or []:
        theirs = [
            one
            for one in _brings(installed, extra)
            if canonicalize_name(one.name) != "hmz"
        ]
        if theirs and all(_there(one) for one in theirs):
            found.append(extra)
    return found


def _brings(installed: Distribution, extra: str) -> list[Requirement]:
    """What a distribution needs for an extra, and not without it."""
    from packaging.requirements import Requirement

    return [
        one
        for one in map(Requirement, installed.requires or [])
        if one.marker is not None
        and one.marker.evaluate({"extra": extra})
        and not one.marker.evaluate({"extra": ""})
    ]


def _there(need: Requirement) -> bool:
    """Whether what is needed is installed beside this, with what each extra it names brings.

    An extra of hmz may be another package's: `dsh` is `hmz-drivers[dsh]`, and `hmz-drivers` is
    always there.
    """
    try:
        installed = distribution(need.name)
    except PackageNotFoundError:
        return False
    return all(
        _there(one) for extra in need.extras for one in _brings(installed, extra)
    )


def _running() -> str:
    """The release of hmz this process runs, as its installed metadata says.

    Read before anything is installed, which a fresh interpreter (:func:`_installed`) would
    then read as the newer one.
    """
    from importlib.metadata import version

    return version("hmz")


#: Asked of the release that was just installed: what it is, and what puts back the files of it
#: that are missing, which it says itself (`hmz.__main__`).
_ASKS = """
from importlib.metadata import version
print(version("hmz"))
from hmz.__main__ import lost, mends
broken = lost()
print(mends(broken) if broken else "")
"""


def _installed() -> tuple[str, str]:
    """What a fresh interpreter says is installed now.

    Returns:
      The version of hmz, "" where none says; and the line that puts back files it has lost, ""
      where it has them all.
    """
    said = subprocess.run(
        [sys.executable, "-Pc", _ASKS], capture_output=True, text=True, check=False
    )
    now, _, mends = said.stdout.partition("\n")
    return now.strip(), mends.strip()


#: Asked of the release that was just installed, whose programs its own `programs.json` names.
#: How far it is goes to standard error, and why it failed to standard output.
_FETCHES = """
import sys
from hmz.cli import programs
try:
    if programs.release() is not None:
        programs.fetches(quiet="quiet" in sys.argv)
except programs.Unfetched as why:
    print(why)
except KeyboardInterrupt:
    sys.exit(130)
"""


def _fetches(*, quiet: bool) -> str:
    """Has a fresh interpreter fetch the programs of the release that is installed now.

    Returns:
      Why they are not there, or "" where they are.
    """
    line = [sys.executable, "-Pc", _FETCHES, *(["quiet"] if quiet else [])]
    said = subprocess.run(line, stdout=subprocess.PIPE, text=True, check=False)
    if said.returncode:
        return f"its programs could not be fetched: {sys.executable} exited {said.returncode}"
    return said.stdout.strip()
