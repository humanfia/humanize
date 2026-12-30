"""What git is told of the user's sign-ins, by who named the repository it is started for.

A git started for a repository the user named has the environment this process has. For one
somebody else named -- the author of a flow, a flowverse or a driver -- it has what is kept for
the repository's host alone, and nothing that answers whichever host asks.

Apart from :mod:`verses`, which keeps the clones, because :mod:`hmz.runtime.envdriving` asks
this too, of the git that installing a driver's dependencies starts.
"""

from __future__ import annotations

import os
import re
import subprocess

from hmz.model.verses import signed_out

__all__ = ["QUIET", "failed", "is_github", "narrowed", "told", "unsigned"]

#: What git is run with: never a prompt for a password nobody is there to type.
QUIET = {"GIT_TERMINAL_PROMPT": "0"}

#: How long git has to say where the user's settings lead a URL, which asks no host.
_PATIENCE = 30.0

#: What answers whichever host asks: handed on for a repository the user named, and never for
#: one somebody else did. The last two are settings of git's own, one of which may be a password.
_ANSWERS = (
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
)
_SETTINGS = ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS")

#: And a program to ask that the user's settings name, for which git is told of none.
_ASKS_NOBODY = ("git", "-c", "core.askPass=")

#: A token of GitHub's own, which for what somebody else named is there only where GitHub has it.
_GITHUB = ("GH_TOKEN", "GITHUB_TOKEN")

#: What such a program needs to ask its user, and each setting there is said to be by its number.
_DISPLAY = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY")
_NUMBERED = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_")

#: What a URL says before its path: read as it is written, where `urlsplit` would leave
#: characters out and so come to another host than git does.
_NETLOC = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://([^/?#]+)/")


def told(theirs: str = "") -> tuple[list[str], dict[str, str]]:
    """The `git` a repository is asked with, and the environment it is started in.

    For a repository the user named, everything there is. For one somebody else named,
    whatever answers any host that asks is left out, and a token of GitHub's is there only
    where GitHub has the repository, at an `https` URL. What is kept for one host -- a
    credential helper, an ssh key -- is there for either.

    Args:
      theirs: The URL somebody else than the user named the repository by, or "" for one the
        user named.
    """
    if not theirs:
        return ["git"], {**os.environ, **QUIET}
    git = [*_ASKS_NOBODY]
    github = _signs(theirs)
    if github:
        # Git LFS signs in where the repository's own `.lfsconfig` says, unless git's settings
        # say where: beside the repository, which is what the token is there for.
        git += ["-c", f"lfs.url={_files(theirs)}"]
    return git, narrowed(github=github)


def narrowed(*, github: bool) -> dict[str, str]:
    """The environment of a git started for what somebody else than the user named.

    Args:
      github: Whether GitHub has all it is started for.
    """
    left = {*_withheld(github=github), *_DISPLAY}
    return {
        name: value
        for name, value in os.environ.items()
        if name not in left and not name.startswith(_NUMBERED)
    } | QUIET


def _withheld(*, github: bool) -> tuple[str, ...]:
    return (*_ANSWERS, *(() if github else _GITHUB), *_SETTINGS)


def unsigned(*, github: bool) -> str:
    """What to say after why git failed for what somebody else than the user named.

    The names of the variables with a sign-in that were not handed on, and what to do; "" where
    none is set.

    Args:
      github: Whether GitHub has all it was started for.
    """
    names = [name for name in _withheld(github=github) if os.environ.get(name)]
    if not names:
        return ""
    *most, last = names
    listed = f"{', '.join(most)} and {last}" if most else last
    return (
        f"; as somebody else than you named it, git was not given {listed}: a sign-in for "
        "it takes a credential helper set up for its host"
    )


def failed(said: str, theirs: str, *asked: str) -> OSError:
    """What is raised where git failed: what it said, and what it was not given.

    Args:
      said: Why, as git says it.
      theirs: The URL somebody else than the user named the repository by, or "".
      asked: The command, the URLs in it among its words: what signs in to one is not said.
    """
    said = signed_out(said, theirs, *asked)
    return OSError(said + (unsigned(github=_signs(theirs)) if theirs else ""))


def _signs(url: str) -> bool:
    """Whether a token of GitHub's signs in to a repository: GitHub has it, at an `https` URL.

    Git signs in to no other with a token, and where LFS does is then not known from the URL.
    """
    return is_github(url) and url.lower().startswith("https://")


def _files(url: str) -> str:
    """Where Git LFS is to ask for the files of a repository GitHub has.

    LFS leads it on by the user's `insteadOf`, as git does the URL. Below the repository there
    is something over http alone: over ssh, or on this machine, LFS is told the repository.
    Asked from no repository, as the settings of the one this process is in lead no clone.
    """
    try:
        leads = subprocess.run(
            [*_ASKS_NOBODY, "ls-remote", "--get-url", url],
            cwd=os.sep,
            stdin=subprocess.DEVNULL,
            env=narrowed(github=True),
            capture_output=True,
            text=True,
            check=False,
            timeout=_PATIENCE,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        leads = ""  # The git that is to ask it says why.
    if leads and not leads.startswith(("https://", "http://")):
        return leads
    return f"{url.rstrip('/').removesuffix('.git')}.git/info/lfs"


def _host(url: str) -> str:
    """The host git asks for a repository, in small letters, or "" for a path."""
    if (found := _NETLOC.match(url)) is not None:
        said = found[1]
    else:
        # `<user>@<host>:<path>`; one whose first `:` is after a `/` is a path.
        said, colon, _ = url.partition(":")
        if not colon or "://" in url or "/" in said:
            return ""
    # What signs in ends at the last `@`: a password may hold one.
    return said.rpartition("@")[2].partition(":")[0].lower()


def is_github(url: str) -> bool:
    """Whether a repository is on GitHub's own hosts, which a token of GitHub's is for."""
    host = _host(url)
    return host == "github.com" or host.endswith(".ghe.com")
