"""What a Python program does to the file system, told by the program, and what a manifest allows.

A path is told whole, also where it is opened, made or removed by a name in a directory held open.
"""

from __future__ import annotations

import itertools
import os
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

#: Has a program put in `told` each path it lists, reads, writes, makes or deletes, or only looks
#: at, with which of these it is.
TELLS = """\
import os, sys

told = []
_AT_FDCWD = -100

def _held(fd):
    if sys.platform == "darwin":
        import fcntl
        return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).rstrip(bytes(1)))
    return os.readlink(f"/proc/self/fd/{fd}")

def _whole(at, within=None):
    if isinstance(at, int):
        return _held(at)
    at = os.fsdecode(at)
    if within in (None, -1, _AT_FDCWD) or os.path.isabs(at):
        return os.path.abspath(at)
    return os.path.join(_held(within), at)

def _tells(event, args):
    if event in ("os.listdir", "os.scandir"):
        told.append(("read", _whole(args[0] or ".")))
    elif event == "os.mkdir":
        told.append(("create", _whole(args[0], args[2])))
    elif event in ("os.remove", "os.rmdir"):
        told.append(("delete", _whole(args[0], args[1])))
    elif event in ("os.rename", "os.link"):
        if event == "os.rename":
            told.append(("move", _whole(args[0], args[2])))
        told.append(("create", _whole(args[1], args[3])))
    elif event == "os.symlink":
        told.append(("create", _whole(args[1], args[2])))
    elif event in ("os.chmod", "os.truncate"):
        told.append(("write", _whole(args[0], args[2] if event == "os.chmod" else None)))
    elif event == "subprocess.Popen":
        told.append(("exec", os.path.basename(os.fsdecode(args[0]))))
    elif event == "open" and isinstance(args[0], (str, bytes)) and args[1] is not None:
        _opens(args[0], args[2])

def _opens(at, flags, within=None):
    # A directory opened is one gone through, or is told of as it is listed.
    if flags & os.O_DIRECTORY:
        return
    kind = "write" if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT) else "read"
    told.append((kind, _whole(at, within)))

def _watched(name, tells):
    asked = getattr(os, name)
    def asks(at, *args, dir_fd=None, **more):
        tells(at, args, dir_fd)
        return asked(at, *args, dir_fd=dir_fd, **more)
    for known in (os.supports_dir_fd, os.supports_follow_symlinks, os.supports_fd):
        if asked in known:
            known.add(asks)
    setattr(os, name, asks)

# Opening tells an audit nothing of the directory, and looking at a path tells it nothing at all.
_watched("open", lambda at, args, within: _opens(at, args[0], within))
_watched("stat", lambda at, _, within: told.append(("look", _whole(at, within))))
_watched("lstat", lambda at, _, within: told.append(("look", _whole(at, within))))
sys.addaudithook(_tells)
"""

_BRACES = re.compile(r"(\$?)\{([^{}]*)\}")


def named(
    entries: Iterable[object], env: Mapping[str, str], values: Mapping[str, list[str]]
) -> dict[str, re.Pattern[str]]:
    """What matches exactly the paths that each entry of a manifest names, in one environment.

    Args:
      entries: The entries, as a manifest has them.
      env: What a `${NAME}` in one stands for.
      values: What a `{name}` in one stands for; another holds alternatives, set apart by commas.
    """
    found: dict[str, re.Pattern[str]] = {}
    for entry in entries:
        said = str(entry)
        parts: list[list[str]] = []
        at = 0
        for one in _BRACES.finditer(said):
            parts.append([said[at : one.start()]])
            at = one.end()
            name = one[2]
            if one[1]:
                parts.append([env.get(name, "/none")])
            else:
                parts.append(values.get(name) or name.split(","))
        parts.append([said[at:]])
        whole = ("".join(one).rstrip("/") for one in itertools.product(*parts))
        found[said] = re.compile("|".join(map(_pattern, whole)))
    return found


def _pattern(said: str) -> str:
    escaped = re.escape(said).replace(r"\*\*", ".+")
    return escaped.replace(r"\*", "[^/]+").replace(r"\?", "[^/]")


def undeclared(
    told: Iterable[Any], files: Mapping[str, dict[str, re.Pattern[str]]]
) -> set[tuple[str, str]]:
    """What was done that a manifest names for nothing of the kind.

    What is written or made is read as well. One made may be written, and one moved is deleted
    where it was.
    """
    allowed = {
        "read": ("read", "write", "create"),
        "write": ("write", "create"),
        "create": ("write", "create"),
        "move": ("delete",),
        "delete": ("delete",),
    }
    return {
        (kind, at)
        for kind, at in told
        if kind in allowed
        and at != os.devnull
        and not any(
            pattern.fullmatch(at)
            for of in allowed[kind]
            for pattern in files[of].values()
        )
    }
