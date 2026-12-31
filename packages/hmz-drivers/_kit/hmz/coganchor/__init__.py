"""coganchor -- everything Humanize knows about driving a coding agent CLI.

The whole of the capability, so that the layers above it only ever schedule flows. What each
CLI *is* -- its name, its efforts, where it keeps its logs and its credentials, what it runs
-- is :mod:`hmz.coganchor.backends` and :mod:`hmz.coganchor.models`; driving one is
:mod:`hmz.coganchor.agents`; which account it runs as is :mod:`hmz.coganchor.providers`;
where its turns land is :mod:`hmz.coganchor.machines`; what it thinks with, and where a turn
goes when that cannot take it, is :mod:`hmz.coganchor.nous`; and what its tokens cost is
:mod:`hmz.coganchor.prices`.

And the anchor this package is named for: running an agent on one machine and having it act
on another. Two arrangements, and a session says which it is. Under :func:`connect` the agent
process stays local, keeping its credentials, its state directory and its link to its model
provider: a seccomp-filtered ptrace supervisor intercepts the cold syscalls that name a path,
spawn a process or open a socket, and the serving half replays them on the target machine.
Under :func:`drive` nothing stays local at all -- the CLI already installed on the target is
the one that runs, and this side is a pipe carrying its streams. Both halves of both are
`coganchor`, one program built from `coganchor/` (:mod:`hmz.coganchor.binary`); what
this package keeps of the anchor is the settings, the line that starts it, and the wire.

What the front door offers is fetched when it is named. The facts about a CLI are a leaf and
are read where a figure is drawn: naming this package to reach one must not cost the wire
the anchor is spoken over.
"""

import sys as _sys

# What Python says while it looks for what `-m` names, for which it imports this. The program that
# starts a CLI keeps nothing it compiles, and imports nothing before that is settled: not
# `__future__` either, which is a module that is compiled like any other.
if _sys.argv[:1] == ["-m"] and any(
    one.endswith("hmz.coganchor.launch") for one in _sys.orig_argv
):
    _sys.dont_write_bytecode = True

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from hmz.coganchor.anchor import AnchorConfig, check, connect, drive

    #: Humanize's version: the one `hmz/pyproject.toml` says, as the installed `hmz` carries it.
    __version__: str

__all__ = ["AnchorConfig", "__version__", "check", "connect", "drive"]

#: Which module each of them is written in. One entry per name this package offers, so that
#: `from hmz.coganchor import backends` costs the facts about the CLIs and none of the anchor.
_WRITTEN = {
    "AnchorConfig": "hmz.coganchor.anchor",
    "check": "hmz.coganchor.anchor",
    "connect": "hmz.coganchor.anchor",
    "drive": "hmz.coganchor.anchor",
}


def __getattr__(name: str) -> object:
    """Hands through what this package offers, out of the module it is written in.

    And the version, out of the installed package's metadata -- which is where the one copy of
    it, in `hmz/pyproject.toml`, ends up -- or else that of the release this was fetched for, kept
    here once it is read.

    Args:
      name: What was asked for.

    Returns:
      The same object that module holds, so that there is one of each however it was reached.

    Raises:
      AttributeError: If nothing here is called that, as for any other module.
    """
    if name == "__version__":
        # Asked for rather than read at import: reaching the metadata costs more than the rest
        # of this front door, and only a turn being started, or the archive it ships, asks.
        from importlib.metadata import PackageNotFoundError, version

        try:
            found = version("hmz")
        except PackageNotFoundError:
            from hmz.coganchor.binary import release

            # As the daemon fetched it, or a source tree run without being installed, which has a
            # version nowhere to read.
            found = release()
            found = "unknown" if found == "0.0.0" else found
        globals()[name] = found
        return found
    from importlib import import_module

    where_ = _WRITTEN.get(name)
    if where_ is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(where_), name)
