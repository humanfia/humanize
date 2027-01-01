"""Antigravity CLI held across ordinary turns through its official NDJSON protocol.

Slash commands and shaped turns use finite commands, preserving the CLI's print-mode
behavior. Native cumulative usage follows the conversation across both transports and
process restarts; each result here reports only its own turn's cost.

In a chat, a `/` line is the one native input it carries, and it carries it without a catalog:
a line whose first word is a command's shape (`/name`, `/name:sub`) is taken down the print
transport like any such prompt, and print mode is where `agy` expands its own commands and
skills (unless `disable_slash_commands` says otherwise). The catalog is left empty because
`agy` lists its commands nowhere a driver can read, and an empty catalog is what has a chat pass
every `/` line through as typed rather than refuse the ones it cannot name. Its `!` shell mode
and `@` file picker belong to its interactive prompt; neither the print nor the stream-json
transport is documented to read them, so a line opening with either is the words it is.
"""

# pyright: reportPrivateUsage=false

from __future__ import annotations

import functools
import json
import math
import os
import re
import sys
import threading
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.placed import (
    account_of,
    directory,
    is_here,
    is_online,
    is_permitted,
    is_there,
    writes,
)
from hmz.harnessdrivers.engine import (
    DRAIN_SECONDS,
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Edits,
    Event,
    Failed,
    Saying,
    SessionBase,
    StreamSessionBase,
    Unserved,
    Usage,
    snapshot,
)

from .agy_profile import PROFILE

if TYPE_CHECKING:
    import tempfile
    from collections.abc import Iterable, Iterator, Mapping

    from pydantic import BaseModel

    from hmz.harnessdrivers.engine import Loaded, Toolbox

#: What the CLI is installed as. The tarball calls the file `antigravity` and the installer
#: puts it down under this name, which is what a command line reaches for.
_COMMAND = "agy"

#: What a fenced turn is run with, whatever its fence writes, and said to no other turn:
#: `--dangerously-skip-permissions`,
#: the one flag of agy's where nothing is asked at all. Read off `agy --help`, last checked
#: against agy 1.2.2 on 2026-09-15. Nobody is there to answer in print mode, which soft-denies
#: every tool it would have asked about and names it under `denied_actions` instead -- so a turn
#: told anything less would be one whose commands are refused rather than held by its fence.
#: What the turn may change is the fence's to hold, put around agy from outside
#: (:class:`AntigravityCLIAgent`); what it may reach for is the agent it is started as
#: (:func:`_defined`). Neither of its modes is reached for: `--mode plan` writes the file it is
#: asked to all the same, checked against agy 1.2, and `--mode accept-edits` is one that asks.
#:
#: A turn nobody fenced, one driven by hand, is not given this or any other flag, and runs at
#: whatever `agy --print` runs at when it is started by hand: the CLI's own default approval and
#: the soft-denials its print mode makes in place of the questions it would have asked.
_UNASKED = ("--dangerously-skip-permissions",)

#: What keeps agy's own memory out of a process, the whole of it: the persistent Markdown memory
#: it reads into a session as it starts -- the user's global preferences and each project's
#: index -- and the notes its memory tools write and consolidate, whatever its `/config` and
#: `/memory` say, which 1.5.32 ranks below the flag. Said for an agent that keeps the CLI's
#: memory out (:attr:`~hmz.harnessdrivers.engine.AgentConfig.memory`); no admin setting of
#: agy's turns memory back on over it.
_FORGETS = "--disable-memory"

#: The file an organization puts its managed admin settings for agy in, on each platform: what
#: agy's own `defaultAdminSettingsPathForOS` names, read off agy 1.5.13 on 2026-11-24. Those
#: settings outrank `--dangerously-skip-permissions`, and a headless turn denies what they hold
#: for review rather than asking -- soft-denied under `denied_actions`, the turn still a success.
#: The same controls can also come from a Gemini Enterprise console, fetched once agy has
#: signed in, which no file says before a turn; what they refuse is read off the turn
#: (:meth:`AntigravityCLISession._record`).
_ADMIN = {
    "darwin": Path("/Library/Application Support/Antigravity/admin_settings.json"),
    "win32": Path(os.environ.get("PROGRAMDATA") or "C:\\ProgramData")
    / "Antigravity"
    / "admin_settings.json",
}.get(sys.platform, Path("/etc/antigravity/admin_settings.json"))


@dataclass(frozen=True)
class _Admin:
    """What an organization's admin settings hold agy to, of what a turn of Humanize's needs.

    Each policy is the name of its value with agy's enum prefix taken off, upper-cased:
    `require_review` and `TERMINAL_COMMAND_AUTO_EXECUTION_POLICY_REQUIRE_REVIEW` are both
    `REQUIRE_REVIEW`. Empty where nothing is said, which is `NOT_ENFORCED`.

    Attributes:
      where: The file it was read from.
      terminal: `adminControls.terminalCommandAutoExecutionPolicy`: `REQUIRE_REVIEW` holds
        every command for review, `PROCEED_IN_SANDBOX` runs each in agy's own terminal sandbox
        and holds the ones that would leave it.
      files: `adminControls.outsideWorkspaceFileAccessPolicy`: `DENY` or `ALWAYS_ASK` keeps
        agy's own file tools inside its workspace directories.
      plugins: Whether `pluginControls.pluginsDisabled` turns plugins off, the flow's
        callbacks' (:func:`_plug`) among them.
      mcp: Whether `mcpControls.mcpEnabled` turns MCP servers off, which is what those
        callbacks are served as.
    """

    where: Path
    terminal: str = ""
    files: str = ""
    plugins: bool = False
    mcp: bool = False


def _policy(value: object, prefix: str) -> str:
    """One policy's value, as :class:`_Admin` keeps it."""
    said = str(value or "").upper().replace("-", "_").removeprefix(prefix)
    return "" if said == "UNSPECIFIED" else said


def _admin(where: Path) -> _Admin | None:
    """What the admin settings in this file hold agy to, read without ever being written.

    Read again only once the file has changed, so that a daemon outliving an organization's
    change of mind is held to the change, and asking costs a `stat` otherwise.

    Args:
      where: The file (:data:`_ADMIN`).

    Returns:
      It, or None where there is no such file or agy could not read one either: it starts
      without settings it cannot parse rather than refusing to, and says so in its log.
    """
    try:
        stamp = where.stat().st_mtime_ns
    except OSError:
        return None
    return _administered(where, stamp)


@functools.cache
def _administered(where: Path, stamp: int) -> _Admin | None:
    """:func:`_admin`, for the file as it was at one modification time."""
    del stamp
    try:
        raw: object = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    said = cast("dict[str, Any]", raw)

    def section(name: str) -> dict[str, Any]:
        held = said.get(name)
        return cast("dict[str, Any]", held) if isinstance(held, dict) else {}

    controls = section("adminControls")
    return _Admin(
        where,
        terminal=_policy(
            controls.get("terminalCommandAutoExecutionPolicy"),
            "TERMINAL_COMMAND_AUTO_EXECUTION_POLICY_",
        ),
        files=_policy(
            controls.get("outsideWorkspaceFileAccessPolicy"), "FILE_ACCESS_POLICY_"
        ),
        plugins=section("pluginControls").get("pluginsDisabled") is True,
        mcp=section("mcpControls").get("mcpEnabled") is False,
    )


def _jails() -> bool:
    """Whether agy's terminal sandbox can start here, which takes an unprivileged user namespace.

    Linux can withhold one three ways -- Ubuntu's AppArmor restriction, Debian's sysctl, and
    no namespaces at all -- and agy's sandbox dies bringing its loopback up under any of them.
    """
    if sys.platform != "linux":
        return True
    for knob, forbids in (
        ("kernel/apparmor_restrict_unprivileged_userns", "1"),
        ("kernel/unprivileged_userns_clone", "0"),
        ("user/max_user_namespaces", "0"),
    ):
        try:
            if Path("/proc/sys", knob).read_text().strip() == forbids:
                return False
        except OSError:
            continue
    return True


#: The agent a turn is started as (`--agent`) where its fence writes nothing: one of Humanize's
#: own, whose toolset is the reading tools and the shell, and none of the CLI's other built-in
#: ones (`excludeDefaultComponents`) -- so that no tool it can reach for writes a file, and the
#: commands it runs are refused every write by the fence around it. Put where agy finds its own
#: agents, `agents/` under its home (:data:`_AGENTS`). An `--agent` agy cannot find is run as its
#: default agent without a word, which is every tool there is -- so a turn landing on another
#: machine, where that file is not, is refused rather than started, and the file is written
#: again before every turn that names it rather than trusted to still be there. Checked against
#: agy 1.5.9 on 2026-11-17: under a fence that writes nothing it ran a command and wrote no
#: file when asked to write one.
_READER = "hmz-read-only"

#: The same reader with the web to read as well, for a turn told it may search.
_BROWSER = "hmz-read-only-web"

#: The agent a turn that may not reach the web is started as wherever it may write, or is not
#: fenced at all. agy has no
#: flag or setting that takes a tool away, and no fence around its process holds its web
#: tools: from inside one whose proxy refuses every host but its model API's, `read_url_content`
#: still fetched the page, the fetch being made at the far end of that API rather than here. So
#: they are taken away the one way agy offers, an agent whose `tools` are its default ones less
#: those two -- a `tools` list is the whole of the toolset even with the CLI's own prompt kept.
#: Checked against agy 1.2.12 on 2026-09-29, whose default agent's model names `view_file`,
#: `run_command`, `manage_task`, `send_message`, `schedule`, `invoke_subagent`,
#: `define_subagent`, `manage_subagents`, `write_to_file`, `replace_file_content`,
#: `generate_image`, `read_url_content`, `search_web` and `ask_question`. The subagent tools and
#: the two that start work later or elsewhere go with the web's: what they start is not this
#: agent, and need not be without the web.
_OFFLINE = "hmz-offline"

#: The tools that reach the web: a page fetched, and a search.
_WEB = "read_url_content, search_web"

#: The tools that read this machine, which every agent of Humanize's has.
_READS = "view_file, grep_search, find_by_name, list_dir"

#: The shell, which a reader keeps: what it writes, the fence around agy refuses.
_SHELL = "run_command"

#: The rest of its default tools that stay this agent's own work: its commands, its edits, its
#: task list, its images and its questions.
_WORKS = (
    f"{_SHELL}, write_to_file, replace_file_content, manage_task, generate_image, "
    "ask_question"
)

#: Each agent of Humanize's, as the file agy reads it out of.
_DEFINED = {
    _READER: f"""---
name: {_READER}
description: Reads, and runs commands that change nothing.
tools: [{_READS}, {_SHELL}]
excludeDefaultComponents: true
subagent: false
---
# Reader

You may read files, search them, and run commands. You may not change anything: no tool here
writes a file, and any command that tries to write is refused. When asked to change something,
say that you cannot.
""",
    _BROWSER: f"""---
name: {_BROWSER}
description: Reads, the web included, and runs commands that change nothing.
tools: [{_READS}, {_SHELL}, {_WEB}]
excludeDefaultComponents: true
subagent: false
---
# Reader

You may read files, search them, run commands, and read and search the web. You may not change
anything: no tool here writes a file, and any command that tries to write is refused. When
asked to change something, say that you cannot.
""",
    _OFFLINE: f"""---
name: {_OFFLINE}
description: Works on this machine, without the web.
tools: [{_READS}, {_WORKS}]
subagent: false
---
# Offline

You have no tool that reaches the web, and the commands you run cannot reach it either.
""",
}


def _defined(agent: AgentBase, config: AgentConfig) -> str | None:
    """Which of Humanize's agents a turn at this config is started as, if any.

    Args:
      agent: The agent, which may be held by its owner.
      config: What it is to run at.

    Returns:
      :data:`_READER` where its fence writes nothing, or :data:`_BROWSER` there where web
      search was turned on and the fence does not cut the network; :data:`_OFFLINE` wherever
      else web search was turned off or the fence cuts the network, whose web tools no fence
      can hold; and None -- the CLI's own default agent -- otherwise, a turn nobody fenced
      included.
    """
    offline = config.web_search is False or not is_online(agent, config)
    if writes(agent, config) is False:
        return _BROWSER if config.web_search and not offline else _READER
    return _OFFLINE if offline else None


#: Humanize's agents where agy finds them: in the home that each process of a session is
#: started in.
#:
#: Under agy's own home, beside the skills a flow lodges there, rather than in a directory
#: added to the turn with `--add-dir`: agy runs the agent's commands in the first of its
#: workspace roots by name, so a directory of Humanize's added beside the session's took its
#: place whenever it sorted first -- checked against agy 1.2.12 on 2026-09-29, where `pwd`
#: answered `~/.hmz/agy`. Its home is also the one place every fence already lets it read.
#:
#: That home's `agents/` is made its own rather than a link to the user's: it holds a link to
#: each of the user's agents, and Humanize's beside them -- so the user's own directory is
#: never written, and goes on holding only what they put there.
#:
#: Its `log/` is the user's, made where they have none yet: why a turn failed is said in there
#: alone (`journal` of its profile), and is read once the home may be gone.
_AGENTS = Edits(
    own=(("agents", False),),
    makes=("log",),
    files={f"agents/{name}.md": text for name, text in _DEFINED.items()},
)


def _home(environment: dict[str, str], args: tuple[str, ...] = ()) -> Path:
    """Agy's own home: `~/.gemini/antigravity-cli`, or where `--app_data_dir` moves it.

    Args:
      environment: What the turn runs under, whose `HOME` it is under.
      args: What the account adds to the command line, which may name that flag.

    Returns:
      The directory.
    """
    home = Path(environment.get("HOME") or Path.home())
    directory = "antigravity-cli"
    for index, argument in enumerate(args):
        name, separator, value = argument.partition("=")
        if name != "--app_data_dir":
            continue
        if not separator and index + 1 < len(args):
            value = args[index + 1]
        # A flag with nothing after it names nothing. Left as it was rather than taken as
        # "": an empty data directory is `~/.gemini` itself, which is the whole of that home
        # walked and read every turn instead of the one directory under it.
        if value:
            directory = value
    return (home / ".gemini" / directory).resolve()


#: How long the CLI's own print-mode clock is given, in seconds, for a turn nobody has said
#: anything about. Its own default is five minutes, and since 1.1.28 a turn that reaches that
#: clock does not fail: agy says `print timeout after <duration> with turn in progress;
#: returning partial output` on stderr, hands back the part of the answer it has and exits
#: successfully. Half an answer arriving as a whole one is the failure nothing downstream can
#: see, and five minutes is well inside what an unattended turn takes.
#:
#: So the clock is left to the two a turn already runs under here, both of which end the
#: process rather than truncating what it was saying: the watchdog's silence window, which
#: the engine writes down per backend and which every word the turn says
#: pats, and whatever :class:`~hmz.harnessdrivers.engine.Budget` the turn was given. The
#: CLI's flag insists on a duration, so this is a day -- one set past any turn either of those
#: would still be waiting on, rather than a way of writing "no clock of its own at all".
_WAITS = 86400.0

#: The longest one that can be written down as a duration rather than spelled in exponents,
#: which is what a float wide enough to need one would reach the command line as. A century is
#: past anything anybody means, so the bound costs nobody a setting and buys a refusal said
#: where the number was chosen instead of one said by a process that would not start.
_LONGEST = 100 * 365 * 86400.0

#: What a step says it is doing, as the one line a row of a transcript has room for.
_THINKING = "THINKING"

#: What each kind of token is called in the counts Antigravity states, and what each of
#: them is here. Humanize's own names rather than the CLI's, as everywhere else a kind is
#: counted: the prices are per kind, so a usage written down under a spelling nothing else
#: knows is a lump nobody can put a figure on -- which is what these were until this table.
#: The thinking is counted beside the output rather than inside it, as its model family
#: counts it, so it is a kind of its own.
_KINDS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "reasoning": "thinking_tokens",
    "cache_read": "cache_read_tokens",
}

#: How a local command is written: one name, under a plugin's where it has one. A first word
#: carrying a directory of its own is a path rather than a name, which is the whole of the
#: difference the CLI itself can see -- so `/tmp` alone still reads as a command here, and
#: reads as one to the CLI too, which is the transport that has somewhere to say so.
_COMMANDED = re.compile(r"/[\w.-]+(?::[\w.-]+)*")


def _commanded(prompt: str) -> bool:
    """Whether this prompt is one of the CLI's own commands rather than work for the agent.

    Args:
      prompt: The input prompt for this turn.

    Returns:
      Whether to take it through the finite print transport, which is where the CLI expands
      its own commands. False for a prompt whose first word is a path -- `/tmp/build.log has
      the failure in it` is a task, and ending the process a conversation is held open on to
      run it as a command costs a cold start for nothing.
    """
    first = prompt.split(maxsplit=1)[:1]
    return bool(first) and _COMMANDED.fullmatch(first[0]) is not None


def _carried(model: str) -> bool:
    """Whether this model's own name already says how hard it thinks.

    Antigravity writes an effort into a model's id -- `gemini-3.7-flash-high` is that model at
    that effort -- and `agy models` lists those ids, which is what an agent of this backend is
    configured with. It also takes the effort beside the name, as `--effort`, and it is exact
    about which of the two a model wants: a name carrying a rung refuses the flag with `--model
    <name> conflicts with --effort=<rung>`, and a model with no variants at all refuses it with
    `--effort is not supported for model <name>` -- both checked against agy 1.2.2 on
    2026-09-15. A name carrying none but having variants refused to run without the flag then;
    since 1.3.4 it runs at the model's default rung instead, which is the flow's effort
    silently not asked for unless the flag goes with it. The rungs are agy 1.5.27's six,
    `xhigh`, `max` and `none` among them since 1.5.20.

    So there are two ways of saying one thing rather than a choice between them, and which one
    is right is the model's to say. This reads the name; :meth:`AntigravityCLISession._turn`
    sends the flag when the name has not already answered. The ladder itself is read off the
    one place it is written down rather than spelled again here, which is the same place
    :mod:`~.agy_listing` reads it to tell a listed id's rung from its
    model.

    Which leaves the third case, the model with no variants at all, reading from the outside
    exactly like a base name whose variants are chosen with the flag -- the CLI lists both
    without a rung on the end, and nothing here can tell them apart before asking. It is asked
    the same way, and one that takes none says so by name. That is the failure worth having:
    the alternative is withholding a flag the common case requires, and an effort a flow chose
    being silently no effort at all is what this codebase calls a setting that lies.

    Args:
      model: The model the agent is configured with, as `agy models` lists it.

    Returns:
      Whether its name ends in one of the rungs this backend has.
    """
    return any(model.endswith(f"-{rung}") for rung in PROFILE.efforts)


#: What a turn held by one of Humanize's agents is refused with under an account naming a
#: home of its own, where that agent is not.
_OWN_HOME = (
    f"{_COMMAND} cannot be held to reading or off the web under an account naming its own "
    "--app_data_dir: what holds it there is an agent of Humanize's, which is in a home of "
    "Humanize's"
)


def _homes_itself(args: Iterable[str]) -> bool:
    """Whether an account's arguments name agy a home of their own (`--app_data_dir`)."""
    return any(one.partition("=")[0] == "--app_data_dir" for one in args)


def _settled(config: AgentConfig) -> AntigravityCLIAgentConfig:
    """This backend's own settings, off a config that may not be one of its own.

    An agent of this backend is ordinarily made with the class its driver names as its
    `config` (:class:`~.AgyDriver`), which carries
    all four. One made with the common :class:`AgentConfig` -- a caller that named no backend,
    a record written before there was anything to name -- carries none of them, and what a
    turn of it runs as is the defaults rather than an attribute that is not there.

    Args:
      config: What the agent was configured with.

    Returns:
      It, where it is already this backend's own, and otherwise one carrying every common
      setting it was configured with and the defaults for the four. Every one of them rather
      than the handful a turn is built out of today: a field copied by name is a field the
      next reader of this finds at its default without anything saying so.
    """
    if isinstance(config, AntigravityCLIAgentConfig):
        return config
    return AntigravityCLIAgentConfig(
        **{one.name: getattr(config, one.name) for one in fields(AgentConfig)}
    )


def _native(
    cwd: Path, environment: dict[str, str], args: tuple[str, ...] = ()
) -> bytes | None:
    """Fingerprints native customizations, including inherited external skill roots.

    Runtime databases, caches and logs are not configuration inputs. Missing roots are
    included so installing a new native skill between turns restarts the held process.
    """
    home = Path(environment.get("HOME") or Path.home())
    extra: list[Path] = []
    for index, argument in enumerate(args):
        name, separator, value = argument.partition("=")
        if name != "--add-dir":
            continue
        if not separator and index + 1 < len(args):
            value = args[index + 1]
        if value:
            extra.append(cwd / Path(value).expanduser())
    native = _home(environment, args)
    roots = {home / ".gemini/config", native}
    ancestors = (cwd, *cwd.parents, *extra)
    roots.update(parent / ".agents" for parent in ancestors)
    roots.update(parent / ".agent" for parent in ancestors)
    paths = {
        parent / name
        for parent in (*ancestors, home / ".gemini")
        for name in ("AGENTS.md", "GEMINI.md")
    }
    files = ("settings.json", "config.json", "mcp_config.json", "hooks.json")
    directories = ("skills", "plugins", "agents", "rules", "workflows")
    for root in roots:
        paths.update(root / name for name in (*files, *directories))
    paths.add(native / "builtin")
    pending = [
        root / name for root in roots for name in ("skills.json", "plugins.json")
    ]
    seen: set[Path] = set()
    repository = next(
        (parent for parent in ancestors if (parent / ".git").exists()), cwd
    )
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        paths.add(path)
        try:
            raw: object = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError, ValueError):
            return None
        if not isinstance(raw, dict):
            return None
        config = cast("dict[str, Any]", raw)
        for kind in ("entries", "inherits"):
            entries = config.get(kind, [])
            if not isinstance(entries, list):
                return None
            for entry in cast("list[object]", entries):
                if not isinstance(entry, dict):
                    return None
                value = cast("dict[str, Any]", entry).get("path")
                if not isinstance(value, str):
                    return None
                target = repository / Path(value).expanduser()
                paths.add(target)
                if kind == "inherits":
                    pending.append(target)
    return snapshot(paths)


#: Where a plugin of Humanize's sits under the directory it is carried in: a customization root's
#: `plugins/<name>/`, which agy reads in every workspace directory it is given.
_PLUGIN = Path(".agents", "plugins", "humanize")

#: That directory, among what is given the CLI to load.
_TOOLS = "~hmz.tools"


def _plug(root: Path, toolbox: Toolbox) -> None:
    """Puts the flow's callbacks where agy finds an MCP server: a plugin of Humanize's own.

    agy takes no MCP server on its command line, and the two files it does read one out of are
    the user's own -- `~/.gemini/config/mcp_config.json` and a workspace's `.agents/` -- which a
    driver does not write. What it also reads is a plugin, `plugins/<name>/mcp_config.json`
    under any customization root, and every directory added with `--add-dir` is one: so the
    plugin is written among what is given the CLI to load, which nothing it runs may write, and
    its directory there is added to the turn. Checked against agy 1.3.2 on 2026-10-12, which
    started the server, listed its tools (`server/discover`, `initialize`, `tools/list`) and had
    the model reach for one as `CallMcpTool` -- denied where nothing was said, as print mode
    denies every tool it would have asked about, and allowed where asking is skipped
    (:data:`_UNASKED`). A file already saying what it is to say is left alone, so that a turn
    changing nothing rewrites nothing.

    Args:
      root: The directory added to the turn.
      toolbox: The agent's callbacks, whose bridge the plugin names.
    """
    plugin = root / _PLUGIN
    plugin.mkdir(parents=True, exist_ok=True)
    for name, said in (
        ("plugin.json", {"name": "humanize"}),
        ("mcp_config.json", toolbox.config()),
    ):
        text = json.dumps(said)
        if not (plugin / name).is_file() or (plugin / name).read_text("utf-8") != text:
            (plugin / name).write_text(text, encoding="utf-8")


def _unheld(admin: _Admin) -> None:
    """Refuses a fenced agent whose every command agy's admin settings would have it deny.

    A headless turn denies what the settings hold for review, there being nobody to ask, and
    an agent of Humanize's keeps its shell whatever its fence writes: so settings holding every
    command, or every one outside a terminal sandbox this machine cannot start, leave no way of
    running it that works. Anything less is run, and said (:meth:`AntigravityCLIAgent._instead`).

    Args:
      admin: The settings.

    Raises:
      Unserved: If they leave the agent no command it may run.
    """
    if admin.terminal == "REQUIRE_REVIEW":
        held = "hold every command for review"
    elif admin.terminal == "PROCEED_IN_SANDBOX" and not _jails():
        held = (
            "hold every command outside agy's terminal sandbox for review, and that sandbox "
            "cannot start on this machine, which withholds unprivileged user namespaces"
        )
    else:
        return
    raise Unserved(
        f"{_COMMAND} cannot run its agent's commands: its admin settings ({admin.where}) "
        f"{held} (adminControls.terminalCommandAutoExecutionPolicy = {admin.terminal}), "
        "and a headless turn denies what is held"
    )


def _refused(denied: object) -> str:
    """What agy says it refused a turn told to ask nothing, as a notice says it.

    Args:
      denied: The result's `denied_actions`: a list of what was refused, each naming its tool
        and why where it says.

    Returns:
      The words.
    """
    named: list[str] = []
    for entry in cast("list[object]", denied) if isinstance(denied, list) else [denied]:
        if isinstance(entry, dict):
            one = cast("dict[str, Any]", entry)
            tool = str(one.get("tool_name") or one.get("tool") or json.dumps(one))
            why = str(one.get("reason") or "")
            named.append(f"{tool} ({why})" if why else tool)
        else:
            named.append(str(entry))
    return (
        f"{_COMMAND} refused {'; '.join(named)} although told to ask nothing: its "
        "organization's admin controls or a deny rule of the user's refused it, not the fence"
    )


class AntigravityCLISession(StreamSessionBase):
    """An Antigravity conversation, resumed by the id its first turn reported.

    The id is minted by `agy` as the conversation opens and named on the line the stream opens
    with, so it is read back out of the turn that opened it and given to every turn after --
    it takes no id of its own choosing.
    """

    #: What it writes on stdout is the turn as events rather than the agent talking.
    protocol: ClassVar[bool] = True

    #: `--json-schema` is a setting of the run: the answer comes back under `structured_output`
    #: rather than being asked for in the prompt.
    shapes: ClassVar[bool] = True

    #: The flow's callbacks reach it as a plugin of Humanize's (:func:`_plug`).
    takes_tools: ClassVar[bool] = True

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has run no turn yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: What the agent answered with, and what went wrong with it if anything did.
        self._said = ""
        self._failed: str | None = None
        #: How much of the process's stderr its turns that landed had said: the process keeps
        #: it across turns, and an earlier turn's is not a failed one's to be judged by.
        self._earlier = 0
        #: The deltas it answers in, gathered into the answers they are pieces of: a step
        #: says its words a token at a time, and a paragraph is worth one row rather than
        #: one row a word.
        self._saying = Saying()
        #: What the turn now running has cost, which it reports once, at the end.
        self._costing = Usage()
        self._previous = Usage()
        self._announced: str | None = None
        self._launched: tuple[object, ...] | None = None
        #: Where the plugin of the process started last is, where not among what it is given.
        self._apart: tempfile.TemporaryDirectory[str] | None = None
        self._requested: tuple[object, ...] = ()

    def _stream(
        self, prompt: str, *, schema: type[BaseModel] | None = None
    ) -> Iterator[Event]:
        """Keeps ordinary turns warm and preserves print-only command behavior."""
        with self._lock:
            agent = cast("AntigravityCLIAgent", self._agent)
            if (instead := agent._instead()) is not None:  # noqa: SLF001 -- its own agent's
                yield Event(kind="notice", text=instead)
            try:
                # A commanded prompt goes down the finite transport because that is where the
                # CLI expands its own commands -- so an agent told not to expand them has
                # nothing to go there for, and the process it is already holding serves.
                expands = not _settled(self._agent.config).disable_slash_commands
                if schema is not None or (expands and _commanded(prompt)):
                    self._shut()
                    yield from CommandSessionBase._stream(  # noqa: SLF001 -- shared transport
                        cast("CommandSessionBase", self), prompt, schema=schema
                    )
                else:
                    self._requested = self._settings()
                    yield from super()._stream(prompt)
            except BaseException:
                self._shut()
                if self._id is None:
                    self._previous = Usage()
                raise

    def _command(self) -> list[str]:
        """Starts the official stream driver without a finite --print prompt."""
        argv, _ = self._turn("")
        return [*argv[:-2], "--input-format", "stream-json"]

    def _settings(self) -> tuple[object, ...]:
        """Remembers the configuration and resources read when the CLI starts."""
        environment = self._environ() or dict(os.environ)
        provider = self._agent.node()
        native = _native(Path(self.cwd), environment, provider.args)
        # The account is here and its credential files are not: what a provider points the
        # CLI's own paths at is read as the turn goes rather than settled when it starts, so
        # a token refreshing on its own schedule must not end the conversation's process.
        # An account that actually moved is `elsewhere`, which restarts on its own.
        return (
            self._agent.config,
            "" if _carried(self._agent.config.model) else self.effort,
            self._carrying(),
            # Names rather than the tools, as Claude's driver compares them: agy reads what a
            # server has when it starts it, so a different set is a process to start again --
            # as is a toolbox reached another way, which the plugin of the one up does not say.
            self._offered(),
            environment,
            provider,
            native if native is not None else object(),
        )

    def _stale(self) -> bool:
        """Restarts before changed native or flow inputs can become stale."""
        return self._launched is not None and self._launched != self._requested

    def _restarted(self) -> None:
        """Records process inputs; native usage survives --conversation resumes."""
        self._launched = self._requested
        self._earlier = 0

    def _write(self, text: str, ticket: str = "") -> str:
        """Encodes one prompt in Antigravity's event-tagged NDJSON format."""
        del ticket
        return json.dumps({"event": "user", "message": {"content": text}}) + "\n"

    def interject(self, text: str) -> None:
        """Keeps steering unsupported: the native protocol has no receipt ticket."""
        SessionBase.interject(self, text)

    def _read(self, line: str) -> Iterator[Event]:
        """Reads one native event and commits its conversation only on success."""
        try:
            raw: object = json.loads(line)
        except ValueError:
            return
        if not isinstance(raw, dict):
            return
        said = cast("dict[str, Any]", raw)
        yield from self._record(said)
        if named := said.get("conversation_id"):
            self._announced = str(named)
        if said.get("event") == "result":
            try:
                result = self._result(line)
            except Failed as failed:
                # Raised from inside the read, which is past where a turn is given what the
                # agent said on stderr. That is where agy puts what went wrong in words a
                # sign reads -- `AGY_ERROR: {"short_error": "... timeout ..."}` -- where the
                # result says only that it could not reach the server. Ended first, as the
                # turn would be: a process still up holds stderr open. This turn's lines
                # only, and the result's own words last, where a long stderr cannot push
                # them out of what a sign reads.
                self._shut()
                if self._draining is not None:
                    self._draining.join(timeout=DRAIN_SECONDS)
                complained = "".join(self._complaints[self._earlier :])
                failed.stderr = "\n".join(filter(None, (complained, failed.stderr)))
                raise
            self._earlier = len(self._complaints)
            if self._id is None:
                self._adopt(self._announced or self._read_session_id(line))
            yield result

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        """Builds the `agy -p` one turn is.

        Args:
          prompt: The input prompt for this turn.

        Returns:
          The command, and None because the prompt is inside it: Antigravity CLI reads no
          prompt off stdin.
        """
        self._said, self._failed = "", None
        self._costing, self._saying = Usage(), Saying()
        self._announced = None
        config = _settled(self._agent.config)
        argv = [
            _COMMAND,
            "--output-format",
            "stream-json",
            "--model",
            config.model,
            # Its own clock is five minutes and a turn that reaches it comes back short and
            # successful, so what it is set to is `_WAITS` rather than left where it was.
            # Spelled out to the millisecond: a float written as it repr's itself reaches a
            # wide enough value in exponents, which is not a duration anything can parse.
            "--print-timeout",
            f"{config.print_timeout:.3f}s",
            *(_UNASKED if is_permitted(self._agent) else ()),
            *(() if config.memory else (_FORGETS,)),
        ]
        # How hard to think is said one of two ways here and the model chooses which: a name
        # that already carries the rung refuses the flag, and one that does not requires it.
        # An agent with no effort at all is left to be told so by the CLI, which names the
        # rungs that model takes -- a flag carrying nothing would be answered with less.
        if not _carried(config.model) and self.effort:
            argv += ["--effort", self.effort]
        if (defined := _defined(self._agent, config)) is not None:
            # Found in the home the process is started in, which is built with it (`_edits`).
            argv += ["--agent", defined]
        offered = bool(self._agent.toolbox.offered())
        # Pinned too where tools are carried: the plugin's directory is a workspace of agy's
        # and must not be the only one there is (:meth:`_plugin`).
        if config.add_workspace or self._agent.works_afar or offered:
            # Project selection can replace the CLI's initial cwd with a scratch directory.
            # Keep this session's workspace explicit, beside any provider-supplied roots --
            # and as the CLI will find it, which for an anchored turn is the mirror rather
            # than the path on the machine the work lands on. Which is why an anchored turn
            # is pinned whatever the agent says: the mirror is the only directory whose files
            # reach the target, and a turn left to find a project of its own would be one
            # whose edits land nowhere anybody is watching.
            argv += ["--add-dir", self._workspace()]
        if offered:
            argv += ["--add-dir", self._plugin()]
        if config.sandbox:
            argv.append("--sandbox")
        if config.disable_slash_commands:
            argv.append("--disable-slash-commands")
        if (schema := self._shaping) is not None:
            argv += ["--json-schema", json.dumps(schema.model_json_schema())]
        if self._id is not None:
            # Since agy 1.5.20 an id it has no conversation for is refused before anything
            # starts -- `conversation "<id>" not found`, exit 1, in a `result` of status
            # `ERROR` -- where earlier ones started a fresh conversation under a new id and
            # exited 0. So a conversation gone from under its home (`agy conversations clean`
            # among the ways) fails the turn saying so, rather than going on as a stranger to
            # everything said before it. Checked against 1.5.27.
            argv += ["--conversation", self._id]
        # Its flags are Go's, which take the next word whatever it starts with, so a prompt
        # opening with a dash is still a prompt.
        return [*argv, "--print", prompt], None

    def _edits(self) -> Edits | None:
        """Humanize's agents (:data:`_AGENTS`), in every home that is built for it.

        None for an account that names a home of its own (:meth:`AntigravityCLIAgent.virtual`),
        and for the target's own agy, which runs in its own there: only a flag moves it.
        """
        agent = self._agent
        # Asked where it runs first, as that has a machine of the work brought up that is to say.
        if _homes_itself(agent.node().args) or (not is_here(agent) and is_there(agent)):
            return None
        if agent.runs is None and not is_here(agent):
            # On a third machine, where only an owner writes into a home: nothing is asked of it
            # where the turn is started as none of them.
            return None if _defined(agent, agent.config) is None else _AGENTS
        return _AGENTS

    def _starts(self) -> Mapping[str, Any]:
        """With the plugin to read, where that is not among what the CLI is given."""
        if self._apart is None or not self._offered():
            return {}
        return {"needs": {"read": [str(Path(self._apart.name).resolve())]}}

    def close(self) -> None:
        """Ends the conversation, and takes away the directory made for its plugin."""
        super().close()
        with cast("AntigravityCLIAgent", self._agent).plugging:
            if self._apart is not None:
                self._apart.cleanup()
                self._apart = None

    def offers(self, tools: Iterable[Any] | None) -> None:
        """Says which of the flow's callbacks the agent may reach for, as every session does.

        Raises:
          Unserved: If agy's admin settings turn off plugins or MCP servers, the way those
            callbacks reach it (:func:`_plug`): refused where they are offered rather than at
            a turn that would run without them.
          NotImplementedError: If agy runs on another machine, which has no file of this one: its
            owner may open the session again with the CLI on this one.
        """
        agent = cast("AntigravityCLIAgent", self._agent)
        if tools and not is_here(agent, agent.config):
            raise NotImplementedError(
                f"{_COMMAND} is offered the flow's mcp-mode tools only where this machine "
                "starts it; pass no harness_env, or a LocalEnv"
            )
        admin = agent._policed(agent.config)  # noqa: SLF001 -- its own agent's
        if tools and admin is not None and (admin.plugins or admin.mcp):
            off = (
                "plugins (pluginControls.pluginsDisabled)"
                if admin.plugins
                else "MCP servers (mcpControls.mcpEnabled)"
            )
            raise Unserved(
                f"{_COMMAND} cannot be offered the flow's tools: its admin settings "
                f"({admin.where}) turn off {off}, and the tools reach it as an MCP server "
                "in a plugin"
            )
        super().offers(tools)

    def _offered(self) -> tuple[object, ...]:
        """What the flow's callbacks are for the process: their names, and what reaches them."""
        toolbox = self._agent.toolbox
        names = toolbox.names()
        return (names, toolbox.relay) if names else ()

    def _plugin(self) -> str:
        """The directory carrying the flow's callbacks, as it is added to the turn.

        agy runs the agent's commands in the first of its workspace directories by name, so
        this one has to sort after the session's: among what the CLI is given to load, where that
        does, and in a directory of its own under the temporary one otherwise. That is made anew for
        each process, as the programs of the agent's may write there, and is left as it is while
        the one that was given it is up: every turn asks for its command line, and only the
        first of a process is started with it.

        Returns:
          Its path.

        Raises:
          Unserved: If it would sort first, which is a turn whose commands would run in it
            rather than in the session's directory.
        """
        agent = cast("AntigravityCLIAgent", self._agent)
        working = Path(self._workspace())

        def sorts_first(one: Path) -> bool:
            # Both as said and as resolved: which of the two agy sorts is its own business.
            return any(str(one) < str(at) for at in (working, working.resolve()))

        with agent.plugging:
            if self._apart is not None:
                if self._proc is not None and self._proc.poll() is None:
                    return str(Path(self._apart.name).resolve())
                self._apart.cleanup()
                self._apart = None
            root = agent.given().resolve() / _TOOLS
            if sorts_first(root):
                made = directory(prefix="~hmz.")
                root = Path(made.name).resolve()
                if not sorts_first(root):
                    self._apart = made
                else:
                    made.cleanup()
            if not sorts_first(root):
                _plug(root, agent.toolbox)
        if sorts_first(root):
            # The mirror of work elsewhere is Humanize's own, which says nothing to anyone.
            where = "the mirror of its work" if agent.works_afar else str(working)
            raise Unserved(
                f"{_COMMAND} cannot be offered tools in {where}: it runs commands in the "
                f"first of its directories by name, which would be {root} rather than it"
            )
        return str(root)

    def _reads(self, line: str, *, error: bool) -> Iterator[Event]:
        """Reads one line Antigravity CLI wrote, as the things it says the agent did.

        Args:
          line: The line, as written.
          error: Whether it came from stderr, which is its own log rather than the turn --
            kept for a failed turn's diagnostic and shown nowhere.

        Yields:
          What it said, which is nothing for a line saying nothing worth showing.
        """
        if error:
            return
        try:
            raw: object = json.loads(line)
        except ValueError:
            return
        if isinstance(raw, dict):
            yield from self._record(cast("dict[str, Any]", raw))

    def _record(self, said: dict[str, Any]) -> Iterator[Event]:
        """Shares native event parsing between persistent and finite transports."""
        if self._id is None and (named := said.get("conversation_id")):
            # Named on the events it writes as the turn goes: the run's from the first of
            # them, whose log it is whether or not the turn lands.
            self._tells(str(named))
        kind = str(said.get("event") or "")
        # The payload sits under a key of the event's own name rather than beside it.
        told = cast("dict[str, Any]", said.get(kind) or {})
        if kind == "step_update":
            yield from self._step(told)
        elif kind == "result":
            # The turn is over, so the last step's words are whole: nothing follows them to
            # close them, and words held back for a boundary that never came are words lost.
            yield from self._saying.rest()
            self._said = str(told.get("response") or "")
            if self._shaping is not None and "structured_output" in told:
                # Display text includes rejected finish calls and native tool metadata.
                # Only the final structured value is the answer to the requested schema.
                self._said = json.dumps(told["structured_output"])
            cumulative = self._cost(cast("dict[str, Any]", told.get("usage") or {}))
            self._costing = self._delta(cumulative)
            # Local commands such as /help report zeros, without resetting the resumed
            # conversation's cumulative usage. Omitted counters retain their baseline.
            self._previous = Usage({**self._previous, **cumulative})
            # It says how the run ended in a word rather than only in its exit status, and a
            # run that was cancelled or refused is not a turn that landed.
            if is_permitted(self._agent) and (denied := told.get("denied_actions")):
                # Told to ask nothing, what agy still refuses is not the fence's doing but an
                # organization's admin controls -- the console's, which no file shows before
                # the turn, included -- or a deny rule of the user's. Said rather than left a
                # success that did less than it was asked.
                yield Event(kind="notice", text=_refused(denied))
            status = str(told.get("status") or "")
            if failed := str(told.get("error") or ""):
                self._failed = failed
            elif status and status != "SUCCESS":
                self._failed = status

    def _delta(self, cumulative: Usage) -> Usage:
        """This turn's own cost, out of a counter kept for the whole conversation.

        Args:
          cumulative: What the conversation has spent by the end of this turn, as read.

        Returns:
          What this turn spent. A counter that went backwards is a count that started again
          -- a restarted process, an account this turn fell back to -- and the whole of it is
          this turn's: read as a smaller difference, or clamped to nothing, a turn would be
          charged as free. Started again once is started again for every kind at once, since
          it is the count that restarted rather than one column of it: deciding a column at a
          time would charge the kinds that happened to pass their old total as differences.
        """
        restarted = any(
            value < self._previous.get(name, 0.0) for name, value in cumulative.items()
        )
        return Usage(
            {
                name: value if restarted else value - self._previous.get(name, 0.0)
                for name, value in cumulative.items()
            }
        )

    def _step(self, told: dict[str, Any]) -> Iterator[Event]:
        """Reads one step of the turn, which is a piece of an answer or a tool going by.

        Args:
          told: The `step_update` payload, as read.

        Yields:
          What that step said, which is nothing for one that only moved a state along.
        """
        if words := str(told.get("text_delta") or ""):
            kind = (
                "reasoning" if str(told.get("step_type") or "") == _THINKING else "text"
            )
            self._saying.delta(kind, words)
            return
        # A tool is shown as it starts rather than once per state it passes through.
        named = str(told.get("tool_name") or "")
        if named and str(told.get("state") or "") != "DONE":
            # What it said before reaching for something is what says why it reached.
            yield from self._saying.upto()
            about: dict[str, Any] = told.get("tool_info") or {}
            first = next(
                (
                    str(value)
                    for value in about.values()
                    if isinstance(value, str) and value.strip()
                ),
                "",
            )
            yield Event(kind="tool", text=f"{named} {first}".strip()[:120])

    def _cost(self, counted: dict[str, Any]) -> Usage:
        """What the turn cost, by the kind each token went on.

        Args:
          counted: The `usage`, as read.

        Returns:
          What it spent.
        """
        return Usage(
            {
                kind: float(counted.get(named) or 0)
                for kind, named in _KINDS.items()
                if counted.get(named)
            }
        )

    def _result(self, transcript: str) -> Event:
        """The turn's answer, and what it cost, out of the lines it wrote.

        Args:
          transcript: The whole of stdout, already read line by line.

        Returns:
          The `result` the turn ends on.

        Raises:
          subprocess.CalledProcessError: If the turn failed, which it says in a word of its own
            as well as in its exit status.
        """
        if self._failed is not None:
            raise Failed(1, [_COMMAND], self._said, self._failed)
        if not transcript.strip():
            raise Failed(1, [_COMMAND], "", f"{_COMMAND} said nothing at all")
        spent = int(self._costing.total)
        return Event(
            kind="result",
            text=self._said.strip(),
            tokens={self._agent.config.model: spent} if spent > 0 else {},
            spent=self._costing,
        )

    def _read_session_id(self, transcript: str) -> str:
        """Reads back the conversation it opened, which the line it opens with names.

        Args:
          transcript: Everything the turn printed.

        Returns:
          The conversation's id.

        Raises:
          ValueError: If nothing the turn wrote names one, which is a turn that landed
            somewhere nobody can find again.
        """
        for line in transcript.splitlines():
            try:
                said: object = json.loads(line)
            except ValueError:
                continue
            if not isinstance(said, dict):
                continue
            held = cast("dict[str, Any]", said)
            # Named at the top of the line it opens with, and again inside the one it ends on.
            named = held.get("conversation_id") or cast(
                "dict[str, Any]", held.get("result") or {}
            ).get("conversation_id")
            if named:
                return str(named)
        raise ValueError(f"{_COMMAND} named no conversation")


@dataclass(frozen=True, kw_only=True)
class AntigravityCLIAgentConfig(AgentConfig):
    """What Antigravity CLI is configured with: the common settings, and the four it adds.

    The model is written as `agy models` lists it, which is a slug of its own -- and for most
    of them the effort is part of that slug, `gemini-3.7-flash-low` being that model at that
    effort. The common `effort` is sent as `--effort` for a model whose name has not already
    said it, and withheld for one whose name has: see :func:`_carried`.

    The four here are the rest of what this CLI takes that nothing else does. Each defaults to
    what a turn of it already ran as, so an agent nobody has configured behaves exactly as it
    did before there was anything to configure.

    Four of its flags are deliberately not here. `--project` and `--new-project` choose the
    project whose directory `add_workspace` exists to stop replacing the session's, so a field
    for them would be a field for undoing the one above it. `--agent` picks a custom agent
    definition, which is a system prompt and a toolset chosen behind the flow's back -- the one
    Humanize picks itself is the one that holds a turn whose fence writes nothing to reading.
    `--log-file` moves the log a failed turn's real reason is read out of, and what reads it --
    the engine -- finds the newest under this backend's home
    rather than being told a path per turn, so naming one would move the log away from the
    only thing that looks at it.

    Attributes:
      add_workspace: Whether the session's own directory is pinned as a workspace root with
        `--add-dir`. On, and imposed rather than the CLI's own doing: agy resolves a project
        for the session and can put its initial working directory somewhere else entirely, so
        a turn that was not told would be a turn reading a scratch directory. Off is the bare
        CLI's behaviour, for whoever wants the project it would have chosen -- and is not
        taken for an agent whose turns land on another machine, where that root is the mirror
        the work is read and written through and letting the CLI pick another would be edits
        that never reach the target.
      print_timeout: How long the CLI's own print-mode clock runs, in seconds. Defaults to
        :data:`_WAITS` rather than to the CLI's five minutes, because a turn that reaches that
        clock comes back as a short answer that reads exactly like a whole one.
      disable_slash_commands: Whether the CLI is told not to expand its own commands and
        skills in print mode, so that a prompt opening with `/deploy` reaches the model as the
        words it is. Off, which is the CLI's own default. Turning it on also turns off the
        routing that sends a commanded prompt down the finite transport, there being no
        expansion left there to want.
      sandbox: Whether the turn runs under the CLI's own sandbox, which restricts what its
        terminal may do. Off, which is the CLI's own default, and orthogonal to the fence's
        grant: the agent it is started as says what it may reach for, and this says what the
        machine will carry out. Not what a `fence` is held with, and no stand-in for one: see
        :class:`AntigravityCLIAgent`.

    Raises:
      ValueError: If the print timeout is not a finite positive number of seconds. What that
        turns into on the command line is a duration, and a value with no digits to write --
        an infinity, a not-a-number, a count of seconds too large to spell without an exponent
        -- would be a turn that failed at the process rather than at the config that named it.
    """

    add_workspace: bool = True
    print_timeout: float = _WAITS
    disable_slash_commands: bool = False
    sandbox: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        if (
            not math.isfinite(self.print_timeout)
            or not 0 < self.print_timeout < _LONGEST
        ):
            raise ValueError(
                f"print_timeout must be a positive number of seconds under "
                f"{_LONGEST:.0f}, not {self.print_timeout!r}"
            )


class AntigravityCLIAgent(AgentBase):
    """Antigravity CLI, driven through its own persistent stream-json protocol.

    None of what it is held to is agy's own to hold, and a fence is put around it from outside
    in full: `runs.native` is never heeded. agy has a sandbox, `--sandbox`, and it holds no part
    of a fence. It is `exebox`, a jail agy builds out of a user namespace, a network namespace
    with its own loopback and a seccomp user-notify filter -- and it is a *terminal* sandbox, in
    its own words: it holds the commands the agent runs and nothing else. Its own file tools run
    in the CLI's process, outside it, and write wherever that process may: checked against agy
    1.2.12 on 2026-09-29, where a turn under `--sandbox` wrote a file in the home directory with
    `write_to_file`. Nor does it start on a machine that restricts unprivileged user namespaces,
    which is Ubuntu's default: its server dies bringing that loopback up (`bringLoopbackUp:
    ioctl SIOCSIFFLAGS: operation not permitted`) and every command the agent runs fails with
    it. The hosts a sandboxed command may reach and the commands it may run outside are the
    desktop app's settings (`sandbox_allow_network`, `sandbox_system_allowlist`), which the CLI
    takes no flag or file for.

    What the fence cannot hold, agy is told instead: its web tools, which fetch at the far end
    of its model API, are taken off an agent fenced off the network (:func:`_defined`).
    """

    #: What it counts, read off the same table its driver reads a usage with, so that what
    #: a run is told this backend reports is what its driver actually parses.
    counts: ClassVar[frozenset[str]] = frozenset(_KINDS)

    def __init__(self, config: AgentConfig, *, name: str | None = None) -> None:
        """Initializes an agent that has opened nothing yet, as every backend's is."""
        super().__init__(config, name=name)
        #: Held while the plugin of the flow's callbacks is written, which its sessions share.
        self.plugging = threading.Lock()

    def _fixed_effort(self) -> str:
        model = self.config.model
        return model.rpartition("-")[2] if _carried(model) else ""

    def _takes_rung(self, model: str, rung: str, offered: tuple[str, ...]) -> bool:
        return rung in offered or (bool(offered) and _carried(model))

    def _serves(self, config: AgentConfig) -> None:
        """Refuses an agent of Humanize's where no home of Humanize's would carry it.

        Here rather than in the config, because what an agent may do is the flow's: a flow
        declaring a reviewer that may not write settles a fence onto whatever agent it was
        handed, which is a `reconfigure` rather than a config anybody wrote out. A refusal
        raised where the config is built would come out of that settling as something the
        flow layer does not answer for; raised here, it is the refusal every other backend's
        is, said before the first turn and in the flow's own words.

        Args:
          config: What its turns are to run at.

        Raises:
          Unserved: If a turn would be started as one of Humanize's agents -- under a fence
            that writes nothing, or kept off the web -- where no virtual home of Humanize's
            carries that agent, and agy would run its default agent in its place: the target's
            own agy, driven natively, which runs in its own home there; and an account naming
            a home of its own with `--app_data_dir` (:meth:`virtual`), refused here as well as
            where a turn is spawned, so that it is said before the first turn rather than at
            it. And a fenced agent whose commands agy's admin settings would deny every one of
            (:func:`_unheld`), said when the session opens rather than at each command.
        """
        super()._serves(config)
        if (
            writes(self, config) is not None
            and (admin := self._policed(config)) is not None
        ):
            _unheld(admin)
        if _defined(self, config) is None:
            return
        if is_there(self, config):
            raise Unserved(
                f"{_COMMAND} cannot be held to reading or off the web natively on another "
                "machine: what holds it there is an agent of Humanize's, which is in a home "
                "of Humanize's, and a native turn runs in the target's own"
            )
        # The account it is on now, where it has been read; before then, the one it names.
        # This machine's own sign-in carries no arguments.
        account = getattr(self, "_at", None) or account_of(self, config)
        if account is not None and _homes_itself(account.args):
            raise Unserved(_OWN_HOME)

    #: Where agy reads its organization's admin settings on this machine (:data:`_ADMIN`).
    admin: ClassVar[Path] = _ADMIN

    #: Whether what agy's admin settings make of a fenced turn has been said, which is once.
    _instead_said: bool = False

    def _policed(self, config: AgentConfig) -> _Admin | None:
        """The admin settings agy runs under, where they are this machine's to read.

        Args:
          config: What its turns are to run at.

        Returns:
          Them, or None where there are none, or where agy runs on another machine -- natively
          on the target or as a harness put elsewhere -- whose settings are its own.
        """
        return _admin(self.admin) if is_here(self, config) else None

    def _instead(self) -> str | None:
        """What a fenced agent runs at instead, its admin settings having said so: said once.

        Returns:
          The words, the first time there are any; None every other time, for an agent
          nobody fenced, and where the settings hold it to nothing.
        """
        if self._instead_said or not is_permitted(self):
            return None
        if (admin := self._policed(self.config)) is None:
            return None
        held: list[str] = []
        if admin.terminal == "PROCEED_IN_SANDBOX":
            held.append(
                "runs its commands in its own terminal sandbox, and is refused any that would "
                "leave it (adminControls.terminalCommandAutoExecutionPolicy)"
            )
        if admin.files in ("DENY", "ALWAYS_ASK"):
            held.append(
                "is refused its file tools outside its workspace directories "
                "(adminControls.outsideWorkspaceFileAccessPolicy)"
            )
        if not held:
            return None
        self._instead_said = True
        return f"{_COMMAND} {', and '.join(held)}, as its admin settings ({admin.where}) say"

    def virtual(
        self,
        skills: Iterable[Loaded] | None = None,
        merges: Iterable[tuple[str, str]] = (),
    ) -> Any:
        """The home a process of agy starts in, or None for one that names its own.

        As every CLI's (:meth:`AgentBase.virtual`), named to agy by `--app_data_dir` rather
        than by a variable.

        None for an account that names a home of its own with that flag, which is the home the
        process starts in, as it always was: one flag is all agy takes. Its turns run without
        the flow's skills, and one that would be started as an agent of Humanize's is refused,
        that agent being nowhere agy would look.

        Args:
          skills: The flow's skills the process is to carry, or None for every one.
          merges: What its session merges into it besides.

        Returns:
          It, or None for an agy started somewhere it is not built.

        Raises:
          Unserved: If the account names a home of its own and the turn would be started as
            an agent of Humanize's.
        """
        if _homes_itself(self.node().args):
            # Said before the first turn too (:meth:`_serves`); here for an account a step
            # down its chain has changed to since.
            if _defined(self, self.config) is not None:
                raise Unserved(_OWN_HOME)
            return None
        return super().virtual(skills, merges)

    def new(self, cwd: str | os.PathLike[str] | None = None) -> AntigravityCLISession:
        """Opens a new Antigravity conversation, in the directory it is given or in this one."""
        return AntigravityCLISession(self, cwd)
