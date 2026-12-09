"""What a turn did, read from inside the runtime the CLI is running on.

Four of the CLIs driven here are Node programs -- kimi, qwen, mimo and pi -- and Node reads
`NODE_OPTIONS` before it reads the program. So a file can be in the process before the CLI has
run a line, and from in there the calls a turn actually makes are ordinary functions to patch:
the processes it spawns, the files it reads and writes, the connections it opens. That file is
the cog's: a turn started with `--preload` (`coganchor(1)`) has it written into the turn's own
directory and named in the variable the backend takes it through, and what it observes comes
back over the turn's callbacks as a connection of kind `said`
(:mod:`hmz.coganchor.agents.callbacks`). This is the other end of it -- what those reports
become here.

Which is near-syscall fidelity without a supervisor, and only where a runtime will have it: a CLI
shipped as a compiled binary -- claude and opencode are Bun executables, and codex, grok and agy are
native, agy being Go -- has no Node to load anything into.
:attr:`hmz.harnessdrivers.profile.Profile.preloads` is where it is written down which CLIs take a
preload and through which variable.
Four backends of eleven is the honest ceiling, which is why this supplements the hooks a CLI offers
rather than replacing them.

What is watched is the CLI rather than the process it started in, and rather than everything
under the turn: the preload passes down the name of the package the program it was loaded for
belongs to, and a process belonging to some other package reports nothing and hands nothing on.
One consequence is measured and worth knowing: mimocode's entry point starts a native binary, so
what is watched there is the launcher and the spawn of the binary, and nothing inside it.

Two more things worth knowing before hanging a hook. The question is asked where a CLI's process
is started, so a hook hung later is picked up on the next turn -- except on kimi, whose one
daemon is started once and holds every session of the agent, so a hook hung after that gets
nothing from it. And a report reaches a hook on a thread of its own rather than on the thread
taking the turn, as a watcher's events do: a hook that touches what the flow is touching answers
for that itself.

What the reports become is the agent's own moments: one
:class:`~hmz.coganchor.agents.hooks.Occasion` at `PreToolUse` per thing observed, named `spawn`,
`read`, `write` or `connect` after what the runtime did rather than after any tool the CLI has -- so
a flow that wants only these hangs its hook with `tool="spawn"`, and one hung on a tool of the CLI's
own never sees them. They are told rather than asked: this layer is behind the call it is reporting,
so a hook that refuses one would be refusing something that has already happened, and nothing here
acts on a verdict. A flow that means to *stop* an agent doing something hangs its hook where the CLI
asks first.

Nothing is loaded unless somebody is listening: an agent with nothing hung on `PreToolUse` is an
agent whose turns are the turns they always were, with no patched runtime.
"""

from __future__ import annotations

import contextlib
import json
import weakref
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from hmz.coganchor.agents.hooks import Hooks

__all__ = ["Watch", "reported"]


def reported(line: str) -> tuple[str, str] | None:
    """What one line a runtime wrote says its process did.

    Written as a function of the line so that what the runtime says is one thing to read and
    one thing to test, whatever carried it.

    Args:
      line: The report, as JSON: what the runtime did, and what it did it to.

    Returns:
      What it did -- `spawn`, `read`, `write`, `connect`, or `quiet` for a process that has
      said all it is going to -- and what it did it to. None for a line that is not a report at
      all, which is a runtime writing something nothing here can read rather than a failure.
    """
    try:
        held: object = json.loads(line)
    except ValueError:
        return None
    if not isinstance(held, dict):
        return None
    said = cast("dict[str, Any]", held)
    did, what = said.get("did"), said.get("what")
    if not isinstance(did, str) or not did:
        return None
    return did, what if isinstance(what, str) else ""


class Watch:
    """What one agent's preloaded runtimes report becomes: its hooks, told.

    One per agent rather than one per session, for the reason an agent's hooks are its own: a
    hook is hung on an agent, and what is reported here is a process rather than a conversation
    -- a backend that holds every session of an agent open in one server has one runtime for
    all of them, and nothing in it says which conversation a `spawn` belonged to.
    """

    def __init__(self, hooks: Hooks) -> None:
        """Initializes a watch.

        Args:
          hooks: What is hung on the agent's moments, which is where a report goes and what
            says which agent it happened to. Held weakly: an agent reachable from here would be
            one that is never collected.
        """
        self._hooks = weakref.ref(hooks)

    def tells(self, line: str) -> None:
        """Tells the agent's hooks what one line a runtime wrote says its process did.

        Args:
          line: The report, as the runtime wrote it. One that says nothing readable is
            dropped: a runtime is another program's, and what comes off it is read rather
            than trusted.
        """
        from hmz.coganchor.agents.hooks import Moment, Occasion

        said = reported(line)
        if said is None:
            return
        did, what = said
        # A hook is the flow's own code, and one that raises has said nothing -- including the
        # stop `fire` lets through, which has nowhere to go on a thread of this one's: there is
        # no turn here to end, the turn being in another process entirely.
        hooks = self._hooks()
        if hooks is None:
            return
        with contextlib.suppress(Exception):
            hooks.fire(
                Occasion(
                    moment=Moment.PRE_TOOL_USE,
                    agent=hooks.agent,
                    tool=did,
                    about=what,
                )
            )
