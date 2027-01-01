"""opencode: one ``opencode run`` per turn, reading the JSON it answers in.

Its command line says everything an agent is configured with -- the model, the variant that is
its reasoning effort, the session to carry on, the directory to work in -- so a turn is one run
of it rather than a conversation held open on a server. What it writes on stdout with
``--format json`` is a protocol rather than the agent talking: the events of the turn, one per
line, which is where the session it opened, what it reached for and what it spent all are.

mimocode is the same program under another name, and is driven by these classes, subclassed in
its own driver (`mimo`): what differs is what the command is
called and which of its own variables it takes.

On OpenCode 1 and MiMo, a `/` command and an `@` file are what a chat run can carry, each a flag of
``opencode run`` rather than words for it to read: a run sends its message to the server as
plain text, and it is the interactive prompt that turns `/review` into a command and `@a.py`
into a file. So `/<name> args` is ``--command <name>`` with the arguments as the message, the
server expanding the command as its own prompt would -- an `@path` among the arguments
included -- and an `@path` in a line that is not a command is ``--file <path>`` beside the line,
both served as `call` (:meth:`OpencodeSession.natives`). The commands are its built-ins and the
ones ``opencode debug config`` and ``opencode debug skill`` list: the commands it is configured
with, its command files among them, and its skills. Its MCP servers' prompts are commands too,
but only a running server lists them, so a run cannot be asked for them beforehand. `!` is not
reachable at all: its shell mode is the interactive prompt's, and a run has no flag for it.
OpenCode 2 can attach files but has no command flag. Its private server is started in the
turn's workspace and fence, never connected to the user's background service.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, cast

from hmz.harnessdrivers._shared.clouds import place
from hmz.harnessdrivers._shared.placed import (
    Reach,
    hosts_needed,
    is_here,
    is_online,
    reach,
    starts_in,
    users_own,
    writes,
)
from hmz.harnessdrivers.engine import (
    AgentBase,
    AgentConfig,
    CommandSessionBase,
    Event,
    Failed,
    NativeCommand,
    Unrecoverable,
    Unserved,
    Usage,
    mapping,
    run,
)

from . import DATABASE

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

#: What each kind of event reads as. A step beginning or ending is the turn's own plumbing,
#: and is read for what it cost rather than shown. `reasoning` arrives only where the turn was
#: asked for it: a bare ``opencode run`` streams the thinking nowhere, and `--thinking` is what
#: turns those parts into events. Which changes what a turn *shows* and nothing about what it
#: *counts* -- the reasoning tokens are in every step's own totals either way.
_SAYS = {"text": "text", "reasoning": "reasoning"}

#: What the tokens of one step are called, and what each of them is here. `reasoning` is
#: counted beside the output rather than inside it, so it is a kind of its own; the cache
#: counts arrive under `cache` rather than beside these.
_COUNTED = ("input", "output", "reasoning")
_CACHED = ("read", "write")

#: What a grant is, said the way opencode takes it: a permission apiece for editing a file and
#: running a command, each `allow`, `ask` or `deny`, keyed by whether the fence the agent runs in
#: writes anything at all (:func:`~hmz.harnessdrivers._shared.placed.writes`). A `deny` here is
#: the tool not being offered at all, which is the file-writing tools withheld from a grant that
#: writes nothing; the shell is kept, its writes being the fence's to refuse, so a grant that
#: writes nothing still runs commands and reads with them. A grant that writes somewhere is given
#: every tool, the fence holding where the writes land.
#:
#: The web is not in a row. Every web-reaching tool gets one answer, read off `web_search` and
#: the network the fence permits (:meth:`OpencodeSession._environment`), since more
#: than one of them is a way out and a grant that let one through while holding the others
#: would be a grant that means nothing. :attr:`OpencodeSession.reaches` names them, and
#: mimocode names one more than opencode does.
#:
#: `ask` is never emitted: a grant is never held by asking, and a
#: headless run answers one itself anyway. An agent with no fence has no row at all, which is
#: the whole of what there is to say about it: an agent driven by hand is one Humanize has no
#: business writing a permission for, and runs at whatever the person at this machine has
#: configured, as a bare ``opencode run`` does.
_GRANTED = {
    False: {"edit": "deny", "bash": "allow"},
    True: {"edit": "allow", "bash": "allow"},
}

#: What an account made by one of opencode's gateway ways is told apart by -- the URL every
#: one of them asks for -- the provider those ways write into its config, and the variable
#: that provider's one model is a key of `models` under. opencode refuses a turn at an id its
#: config does not list, and the endpoint lists more than the one the account was made with,
#: so a turn says which it runs at by setting that variable to it.
_GATEWAYED = "OPENCODE_GATEWAY_URL"
_GATEWAY = "gateway"
_GATEWAY_MODEL = "OPENCODE_GATEWAY_MODEL"


def standalone(version: str) -> bool:
    """Whether this OpenCode CLI uses the private-server run protocol."""
    found = re.search(r"(?m)^(?:opencode )?v?([12])\.\d+\.\d+", version)
    if not found:
        msg = "Cannot determine the installed OpenCode version"
        raise ValueError(msg)
    return found[1] == "2"


def _tabled(agent: AgentBase) -> bool:
    """Whether the variable this backend carries a grant in is written for this turn.

    Three answers go in it -- what the agent may do, whether it may read the web, and where
    its tools may reach under a fence -- and the variable is the only place this backend has
    to say any of them, so any of them said is a table to write. None said is nothing to put
    in one, and a variable set to that would be Humanize answering a question nobody put to
    it: the turn runs at whatever the person at this machine has configured, as a bare
    ``opencode run`` does.

    Args:
      agent: The agent.

    Returns:
      Whether the table goes into the environment. `permission_table` is the answer where the
      config carries one; where it does not -- left unsaid, or a config of another backend
      with no such field -- it is whether there was anything to carry.
    """
    config = agent.config
    said: bool | None = getattr(config, "permission_table", None)
    if said is not None:
        return said
    return config.web_search is not None or writes(agent) is not None


#: What opencode's own `read` table says about particular names beneath everything it lets be
#: read: a file of secrets is asked about first, and the example of one is not.
_GUARDED = (("*.env", "ask"), ("*.env.*", "ask"), ("*.env.example", "allow"))


def _worktree(directory: str) -> str:
    """The directory opencode reads the paths its file tools are asked about relative to.

    The top of the git checkout a session works in, found as opencode finds it -- the nearest
    `.git` above the directory, a file in a linked worktree and a directory in any other -- and
    `/` where there is none, which is where opencode puts a session outside every repository.
    A path a file tool is asked about is written relative to this in the `read` and `edit`
    permissions, so it is what a rule about an absolute path has to be written relative to too.

    Args:
      directory: Where the session works, absolute.

    Returns:
      The checkout's top, or `/`.
    """
    at = Path(directory)
    for one in (at, *at.parents):
        if (one / ".git").exists():
            return str(one)
    return os.sep


def _beneath(
    roots: tuple[str, ...],
    worktree: str,
    inside: str,
    *,
    guarded: tuple[tuple[str, str], ...] = (),
) -> str | dict[str, str]:
    """A `read` or `edit` permission that answers `inside` beneath the roots and `deny` elsewhere.

    Written in the patterns opencode asks those two in, which are paths relative to
    :func:`_worktree` rather than absolute ones, and read last rule first: the first key is
    what every path gets that nothing after it matches, and a `*` there matches across `/` as
    well as within a name. A root that holds the worktree holds everything that does not climb
    out of it, so it is said as the whole of the worktree less what climbs further than the
    root is above it; every other root is said as the path to it and everything beneath it.

    A table here comes after opencode's own and wins over it wherever both match, so what its
    own says about particular names beneath what is let through -- that a `.env` is asked
    about before it is read -- is said again after each root, or the fence would have
    loosened it.

    Args:
      roots: The absolute paths the answer is `inside` beneath.
      worktree: What the patterns are relative to.
      inside: The answer beneath them.
      guarded: Names, as patterns of their own, and what is answered for them beneath each
        root instead of `inside`.

    Returns:
      The permission: `inside` alone where a root is `/`, and a table of patterns otherwise.
    """
    held = [one for one in roots if Path(worktree).is_relative_to(one)]
    if os.sep in held:
        return inside
    rules = {"*": "deny"}

    def let(under: str) -> None:
        rules[f"{under}*"] = inside
        rules.update((f"{under}{name}", said) for name, said in guarded)

    if held:
        above = max(len(Path(os.path.relpath(worktree, one)).parts) for one in held)
        del rules["*"]
        let("")
        rules["../" * (above + 1) + "*"] = "deny"
    for one in roots:
        if one not in held:
            relative = os.path.relpath(one, worktree)
            rules[relative] = inside
            let(f"{relative}/")
    return rules


def _outside(roots: tuple[str, ...]) -> str | dict[str, str]:
    """The `external_directory` permission that lets a tool reach beneath the roots and no further.

    Asked, unlike `read` and `edit`, in absolute patterns: a file tool reaching outside the
    session's project asks it with the directory it reaches into and a `/*`, and the shell asks
    it the same way for each directory a command it runs names. One permission for reading and
    writing both, which is why it is only as narrow as what may be read. A root that is a
    single file -- `/etc/passwd`, `/dev/null` -- has nothing to say here, since what is asked
    is the directory it is in and that is more than the fence grants: a tool reaching for one
    is refused, and the shell and the kernel are what let a command read it.

    Args:
      roots: The absolute paths that may be reached.

    Returns:
      `allow` where one of them is `/`, and a table denying everything else otherwise.
    """
    if os.sep in roots:
        return "allow"
    return {"*": "deny"} | {
        f"{one}/*": "allow"
        for one in roots
        if not os.path.isfile(one)  # noqa: PTH113
    }


def _flagged(agent: AgentBase) -> bool:
    """Whether the flag that answers what the table left to be asked about goes on the line.

    The fence alone, where the two decisions part company: what the flag grants is editing and
    running commands, which is what the grant read off a fence says and what a web answer says
    nothing about. A turn that asked only for less -- `web_search=False` beside no fence -- would
    be granted those two on the strength of a restriction, and a restriction is not a reason to
    grant anything. The table still goes out for such a turn, the web answer having nowhere else
    to go; the flag does not, and what the CLI asks about is answered as that person's own
    configuration says.

    Args:
      agent: The agent.

    Returns:
      Whether the flag goes on the command line. `unattended` is the answer where the config
      carries one; where it does not, it is whether the agent runs in a fence at all.
    """
    said: bool | None = getattr(agent.config, "unattended", None)
    if said is not None:
        return said
    return writes(agent) is not None


#: How long listing what a run is configured with may take, in seconds: a run starting up,
#: which a catalog nobody can wait for is better off without.
_LISTING = 30

#: An `@` mention as opencode reads one out of a command's template: not inside a word or a
#: code span, and without the comma or the full stop a sentence puts after it.
_MENTION = re.compile(r"(?<![\w`])@(\.?[^\s`,.]*(?:\.[^\s`,.]+)*)")

#: What else a sentence closes a mention on, which a person's line has where a template would
#: not: taken off one whose path is not there with it.
_CLOSING = ")]}>'\"?!:;"


def _finite(said: str) -> float:
    """A number of a config read, refused where JSON cannot write it: an infinity or NaN.

    Refused as the config is read rather than as it is written, so that nothing laid over it
    afterwards stands in for the value that could not be written.

    Raises:
      ValueError: If it is not finite.
    """
    value = float(said)
    if not math.isfinite(value):
        raise ValueError(said)
    return value


class OpencodeSession(CommandSessionBase):
    """An opencode conversation, resumed by the id the first turn's events name it with.

    The id is minted by opencode as the session opens, so it is read back out of the turn that
    opened it and given to every turn after -- which is what keeps the conversation one
    conversation rather than a new one per run.
    """

    #: What it writes on stdout is the turn as events rather than the agent talking.
    protocol: ClassVar[bool] = True

    #: The command this backend is installed as, and the variable it is told what the agent
    #: may do in -- the two things mimocode differs by on the way in.
    command: ClassVar[str] = "opencode"
    permits: ClassVar[str] = "OPENCODE_PERMISSION"

    #: The variable it reads a config from, merged over every file of it: where the flow's own
    #: callbacks are said, so that nothing of the person at this machine's is written.
    configures: ClassVar[str] = "OPENCODE_CONFIG_CONTENT"

    #: The variable it is told the database its sessions are rows of by, and the name every
    #: turn is told, under its data directory. Said rather than left to the CLI because the
    #: CLI's own choice moves: `opencode.db` on the `latest`, `beta` and `prod` channels and
    #: `opencode-<channel>.db` on any other build (1.19.6), and wherever an `OPENCODE_DB` the
    #: person at this machine exported points -- and a session in a database nothing here reads
    #: is a session that ran and cannot be found. A name rather than a path, which the CLI
    #: puts under its data directory, so a turn in a home of its own keeps it there.
    stores: ClassVar[str] = "OPENCODE_DB"
    database: ClassVar[str] = DATABASE

    #: It takes a server of the flow's own in that config, started afresh by every run.
    takes_tools: ClassVar[bool] = True

    #: Which permissions of that table are the ways out of the workspace, and so the ones
    #: `web_search` is said in. Three here -- the tool that fetches a page it is given, the one
    #: that goes looking for pages it is not, and the one that looks up the APIs and libraries
    #: a turn is working against -- because any left allowed is an agent still reaching the
    #: web, and a switch that took only the first away would be one that lies.
    reaches: ClassVar[tuple[str, ...]] = ("webfetch", "websearch", "codesearch")

    #: The commands it serves of its own, which no configuration lists, with what it says of
    #: each: what ``opencode debug config`` leaves out of a run's catalog.
    builtins: ClassVar[tuple[tuple[str, str], ...]] = (
        ("init", "guided AGENTS.md setup"),
        ("review", "review changes [commit|branch|pr], defaults to uncommitted"),
    )

    def __init__(
        self, agent: AgentBase, cwd: str | os.PathLike[str] | None = None
    ) -> None:
        """Initializes a session that has run no turn yet.

        Args:
          agent: The agent whose config every turn of this session runs at.
          cwd: The directory this conversation works in, as for `SessionBase`.
        """
        super().__init__(agent, cwd)
        #: What the agent has said so far in the turn now running, and what went wrong with
        #: it if anything did.
        self._said = ""
        self._failed: str | None = None
        #: What the turn now running has cost, added up as each step of it comes back, and
        #: which parts of it have already been shown -- a part is written once here, but a
        #: turn that saw it twice would show it twice.
        self._spent = 0
        self._costing = Usage()
        self._shown: set[str] = set()
        #: The catalog, listed the first time it is asked for, under a lock of its own: a chat
        #: asking for it while a turn runs is not to wait for the turn.
        self._natives: list[NativeCommand] | None = None
        self._listing = threading.Lock()
        self._standalone: bool | None = None

    def _current(self) -> bool:
        """Identify the CLI on the harness machine before giving it any input.

        MiMo has its own release numbers and still implements the original run protocol.
        A failed run is never a version probe: its prompt may already have been acted on.
        """
        if type(self).command != "opencode":
            return False
        if self._standalone is None:
            version = self._query(["--version"], failing=True)
            if version is None:
                # Too slow this once: that says nothing of what it supports.
                raise Failed(1, [self.command], "", "Cannot ask OpenCode its version")
            try:
                self._standalone = standalone(version)
            except ValueError as error:
                raise Unrecoverable(1, [self.command], "", str(error)) from error
        return self._standalone

    def natives(self) -> list[NativeCommand]:
        """What a chat's line may open with here: a command of the CLI's, or `@`.

        Listed once per session, by asking the CLI what it is configured with -- two runs of
        it, so not on every line -- in the environment and the directory a turn has.

        Returns:
          A `/` entry per command, built in, configured or a skill, then `@`; both served by
          a flag of the turn's run (see the module).
        """
        with self._listing:
            if self._natives is not None:
                return list(self._natives)
            listed, whole = self._listed()
            if whole:
                # Kept only once both listings answered: a catalog of the built-ins alone
                # would have the chat refuse every configured command for good.
                self._natives = listed
            return listed

    def _listed(self) -> tuple[list[NativeCommand], bool]:
        """Asks the CLI which commands a run of it serves.

        Returns:
          The catalog -- where the CLI cannot be asked, its built-ins and `@` alone -- and
          whether both listings answered.
        """
        if self._current():
            return [
                NativeCommand(
                    "@", "", "A file or directory, attached to the turn", "call"
                )
            ], True
        named = dict(type(self).builtins)
        configured = self._debug("config")
        if isinstance(configured, dict):
            listed = cast("dict[str, Any]", configured).get("command")
            if isinstance(listed, dict):
                for name, said in cast("dict[str, Any]", listed).items():
                    # A configured command takes the place of a built-in of its name, as
                    # it does in the CLI.
                    named[name] = _about(said)
        skills = self._debug("skill")
        if isinstance(skills, list):
            for said in cast("list[object]", skills):
                if not isinstance(said, dict):
                    continue
                skill = cast("dict[str, Any]", said)
                if name := skill.get("name"):
                    # And a skill never does: a command of its name is that command.
                    named.setdefault(str(name), _about(skill))
        command = type(self).command
        return [
            *(
                NativeCommand("/", name, about or f"{command}'s /{name}", "call")
                for name, about in named.items()
            ),
            NativeCommand("@", "", "A file or directory, attached to the turn", "call"),
        ], configured is not None and skills is not None

    def _debug(self, what: str, *, strict: bool = False) -> object:
        """What one of the CLI's `debug` listings says, as the JSON it prints.

        Run as a turn's own process is, in its environment and its directory: a command file of
        the workspace's, or one a run's config content names, is only seen from there.

        Args:
          what: Which listing: `config` or `skill`.
          strict: Whether a turn that could not be started as it is set up is refused, as
            the turn itself would be, rather than taken as nothing said.

        Returns:
          What it printed, read as JSON, or None where it could not be run or said nothing
          readable.

        Raises:
          ValueError: If `strict` and the turn could not be started as it is set up: its
            config variable no object to add to, say.
        """
        args = ["debug", what]
        if self._standalone:
            args.append("--standalone")
        output = self._query(args, strict=strict)
        if output is None:
            return None
        try:
            return json.loads(output)
        except ValueError:
            return None

    def _query(
        self, args: list[str], *, strict: bool = True, failing: bool = False
    ) -> str | None:
        """A bounded, prompt-free CLI question under the turn's account and fence.

        With `failing`, a CLI that cannot be started or exits non-zero is raised as the turn's
        own run raises it, for the turn to say why, be tried again or go to another agent. Where
        it is `strict`, so is what the owner refuses it, which it refuses the turn as well.
        """
        try:
            argv, environ, home = self._spawning([type(self).command, *args])
        except OSError as why:
            if failing or (strict and getattr(why, "kind", "")):
                raise
            return None
        except ValueError:
            if strict:
                raise
            return None
        try:
            done = run(
                argv,
                cwd=starts_in(self),
                env=environ,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=_LISTING,
                check=False,
            )
        except OSError as why:
            if failing or (strict and getattr(why, "kind", "")):
                raise
            return None
        except (ValueError, subprocess.SubprocessError):
            return None
        finally:
            if home is not None:
                home.drop()
        if done.returncode != 0:
            if failing:
                raise Failed(done.returncode, argv, done.stdout, done.stderr)
            return None
        return str(done.stdout)

    def _native(self, argv: list[str], prompt: str) -> tuple[list[str], str]:
        """A chat's line as the flags a run carries it by, and the message left to send.

        Args:
          argv: The run's command line, as a turn of text would have it.
          prompt: The line.

        Returns:
          The command line and the message. A `/` line naming a command of the catalog is
          that command and its arguments; any other is sent as it is, with every `@path` in it
          that is there attached.
        """
        word, *rest = prompt.split(maxsplit=1) or [""]
        if self._standalone and word in {f"/{name}" for name, _ in self.builtins}:
            raise Unrecoverable(
                1, [self.command], "", "OpenCode 2 run does not support --command"
            )
        if word.startswith("/") and word[1:] in {
            one.name for one in self.natives() if one.sigil == "/"
        }:
            return [*argv, "--command", word[1:]], rest[0] if rest else ""
        where = self._workspace()
        attached: list[str] = []
        for named in dict.fromkeys(_MENTION.findall(prompt)):
            # A run resolves a path against its directory and nothing else, so a `~` the
            # interactive prompt would have read as the home is read so here; and a path
            # that is not there is tried again without what a sentence closed it on.
            for one in dict.fromkeys((named, named.rstrip(_CLOSING))):
                path = str(Path(one).expanduser()) if one.startswith("~/") else one
                if path and (Path(where) / path).exists():
                    attached += ["--file", path]
                    break
        return [*argv, *attached], prompt

    def _existing(self, session: str) -> None:
        """V2 creates missing IDs and MiMo exits zero. Check before sending input."""
        result = self._query(
            ["session", "export", "--standalone", "--sanitize", session]
            if self._standalone
            else ["export", session]
        )
        try:
            info: dict[str, Any] = json.loads(result or "{}")
            if info["info"]["id"] == session:
                return
        except (ValueError, KeyError, TypeError):
            pass
        raise Unrecoverable(
            1,
            [self.command],
            "",
            f"{self.command} could not verify session {session}; not starting a new conversation",
        )

    def _verify_policies(self) -> None:
        """Earlier config documents can override even an inline tool-use denial."""
        required = set(self._denied())
        if not required:
            return
        documents = self._debug("config", strict=True)
        if isinstance(documents, list):
            for document in cast("list[object]", documents):
                # First document wins; within it, the last matching rule wins.
                rules = mapping(mapping(document).get("info")).get("policies", [])
                if not isinstance(rules, list):
                    break
                for rule in reversed(cast("list[object]", rules)):
                    policy = mapping(rule)
                    if policy.get("action") != "tool.use":
                        continue
                    tool, _, scope = str(policy.get("resource", "")).partition(":")
                    if policy.get("effect") == "deny":
                        if scope == "*":
                            required.discard(tool)
                        if not required:
                            return
                    elif tool in required or "*" in tool or "?" in tool:
                        raise Unrecoverable(
                            1, [self.command], "", "Conflicting OpenCode tool policy"
                        )
        raise Unrecoverable(
            1, [self.command], "", "Cannot verify OpenCode tool policies"
        )

    def _turn(self, prompt: str) -> tuple[list[str], str | None]:
        """Build one run with the prompt on stdin, never interpreted as CLI flags.

        The process (or its anchor) already starts in the session workspace. Version
        2 uses that directory directly, and takes its variant as part of the model.
        """
        config = self._agent.config
        self._said, self._failed, self._spent, self._shown = "", None, 0, set()
        self._costing = Usage()
        model = f"{_GATEWAY}/{bare}" if (bare := self._gatewayed()) else config.model
        argv = [type(self).command, "run", "--format", "json"]
        if self._current():
            if getattr(config, "pure", False):
                raise Unrecoverable(
                    1, [self.command], "", "OpenCode 2 run does not support --pure"
                )
            self._verify_policies()
            argv += [
                "--standalone",
                "--model",
                f"{model}#{self.effort}" if self.effort else model,
            ]
        else:
            argv += ["--dir", self._workspace(), "--model", model]
            if self.effort:
                argv += ["--variant", self.effort]
        if named := str(getattr(config, "cli_agent", "")):
            argv += ["--agent", named]
        if getattr(config, "thinking", False):
            argv.append("--thinking")
        if getattr(config, "pure", False):
            argv.append("--pure")
        if session := self._id or self._forked_from:
            self._existing(session)
        if self._id is not None:
            argv += ["--session", self._id]
        elif self._forked_from is not None:
            # `--fork` forks the session it is given and carries on in the fork, so this run
            # lands in a conversation of its own that starts out knowing what that one knew.
            argv += ["--session", self._forked_from, "--fork"]
        if _flagged(self._agent):
            argv += self._unattended()
        if self.native_turn:
            return self._native(argv, prompt)
        return argv, prompt

    def _unattended(self) -> list[str]:
        """What tells this backend that nobody is there to answer it.

        A flow watches its agent rather than gating it, as Humanize's own flows do, and a turn
        waiting on an approval nobody is there to give is a flow that has stopped. It answers
        yes to everything that is not refused outright, which is why the grant is said as
        refusals: what the agent may not do is denied, and the flag is what carries the rest.

        What the flag is called is all this says. Whether a turn carries it at all is the
        agent's `unattended`, which where nobody has said comes to whether the agent runs in a
        fence at all. A turn that does not carry it gets the CLI's own answer instead -- a
        headless run refuses what it is asked rather than waiting to be told.

        Nothing an admin manages forbids it, so nothing is looked for before a turn. The
        managed config -- `opencode.json` under `/etc/opencode` or
        `/Library/Application Support/opencode`, or an MDM profile -- is merged under the
        permission variable rather than over it (1.19.6), and has no setting about the flag;
        what it may still deny is a tool the variable does not mention, which the turn is
        told it cannot use rather than failed on. mimocode reads the same files, the same way.
        """
        return ["--auto"]

    def _gatewayed(self) -> str:
        """The id a turn of a gateway account runs at, as that gateway names it.

        Named bare, the way the gateway's own catalogue lists it, or as `opencode models`
        lists it under the provider the account's config calls it -- one prefix, which comes
        off rather than being doubled.

        Returns:
          The id, or "" for a turn of any other account, which names its model as it is.
        """
        if not self._agent.environment().get(_GATEWAYED):
            return ""
        return self._agent.config.model.removeprefix(f"{_GATEWAY}/")

    def _starts(self) -> Mapping[str, Any]:
        """What each process of it reaches beyond the session's permission: its model's host."""
        agent = cast("OpencodeAgent", self._agent)
        hosts = hosts_needed(agent, agent.hosts, self._workspace())
        return {"needs": {"hosts": hosts}} if hosts else {}

    def _environment(self) -> dict[str, str]:
        """What the agent may do, which this backend takes as a variable rather than a flag.

        Set for this turn and for nothing else, rather than written into the settings file:
        two agents of one flow may be allowed different things, and neither is a reason to
        change what the person who started the flow has configured.

        A table the flow asked not to have written is not written at all, and the turn runs at
        whatever that person's own configuration says. `permission_table` is where that is
        said, and the config refuses it off beside a fence or a web switch whose withholding
        this was the only way of carrying.

        A table with nothing in it is not written either, and nobody has to ask for that: a
        config that has no fence and states no web switch has nothing to put in one, and a
        variable set to that would be Humanize answering a question nobody put to it.

        And, for a gateway account, which of the gateway's models its config lists: the one
        this turn names, in place of the one the account was made with.

        And, always, the database the session is kept in (:attr:`database`): the one its
        driver reads it back out of.

        And, where the flow is offering callbacks or this session carries skills of the flow's,
        the server they are reached through and where those skills are, in the config
        variable: see :meth:`_offering`.
        """
        environment = dict(super()._environment())
        environment[type(self).stores] = type(self).database
        if bare := self._gatewayed():
            environment[_GATEWAY_MODEL] = bare
        lodged = self._skilled()
        allowed = (
            self._permissions() if not self._standalone and _tabled(self._agent) else {}
        )
        # OpenCode 2 ignores OPENCODE_PERMISSION, including explicit denies. The
        # private server reads these rules from the inline config instead.
        inline = self._denied() if self._standalone else {}
        if inline or self._offers(lodged):
            environment[type(self).configures] = self._offering(
                environment, lodged, inline
            )
        if allowed:
            environment[type(self).permits] = json.dumps(allowed)
        return environment

    def _denied(self) -> dict[str, str]:
        """Only narrow v2 permissions. The OS fence enforces path-specific grants.

        V2 paths are not relative to the Git root as in v1. Replaying v1 allow
        patterns here could overwrite a user's denial or block a writable workspace.
        """
        if not _tabled(self._agent):
            return {}
        return {
            key: "deny" for key, value in self._permissions().items() if value == "deny"
        }

    def _permissions(self) -> dict[str, str | dict[str, str]]:
        """The same grant for both CLI dialects."""
        config = self._agent.config
        # The grant is read off what the flow permits, not off that widened by what the CLI
        # itself needs: its own state is written whatever the grant, and is not a write the
        # agent was granted.
        somewhere = writes(self._agent)
        granted = _GRANTED[somewhere] if somewhere is not None else {}
        # The web is said by `web_search`, which a flow sets off the network its grant
        # permits; where the switch is unstated the web stays out of the table as everything
        # else does, and a fence that cuts the network takes the web tools away below
        # whatever the switch says.
        reaching = (
            "deny"
            if config.web_search is False
            else ("allow" if config.web_search else "")
        )
        allowed: dict[str, str | dict[str, str]] = dict(granted)
        if reaching:
            allowed |= dict.fromkeys(type(self).reaches, reaching)
        if (widened := reach(self._agent)) is not None:
            allowed |= self._fenced(widened, granted)
        return allowed

    def _skilled(self) -> list[str]:
        """Where the flow's skills this session carries are, for a CLI started on this machine.

        Named to it under `skills.paths` in its config variable, which it reads at the user's
        level after every skill directory it finds on its own -- so a flow's skill of the same
        name as one of those is the one it loads, and nothing is written anywhere to say so,
        the workspace least of all. None for a CLI on another machine, where these paths are
        not: it runs without them.

        Returns:
          The directory holding each one's `SKILL.md`.
        """
        if not is_here(self._agent):
            return []
        return [str(one.at) for one in self._carrying() if one.name]

    def _offers(self, lodged: list[str]) -> bool:
        """Whether this turn writes the config variable (:meth:`_offering`).

        Args:
          lodged: Where the flow's skills this session carries are (:meth:`_skilled`).

        Returns:
          Whether the flow offers callbacks or this session carries skills of the flow's.
        """
        return bool(self._agent.toolbox.offered() or lodged)

    def _added(self, config: dict[str, Any]) -> dict[str, Any]:
        """The config this turn writes, with anything of the driver's own added to it.

        Args:
          config: The config, the flow's callbacks and skills added (:meth:`_offering`).

        Returns:
          It, as it is: opencode's driver adds nothing more.
        """
        return config

    def _offering(
        self,
        environment: Mapping[str, str],
        lodged: list[str],
        permissions: dict[str, str],
    ) -> str:
        """The config this turn runs under, with the flow's callbacks and skills added to it.

        Added to whatever that variable already says rather than in place of it: a gateway
        account says its provider there, and a person may have exported one of their own. A
        run is one process, so what is offered is said afresh every turn and nothing has to
        notice it changing. The skills go after any paths it already names. Read as the CLI
        reads it, comments and all, and written as strict JSON, which it reads as well.

        Args:
          environment: What this turn sets on top of this process's own.
          lodged: Where the flow's skills this session carries are (:meth:`_skilled`).
          permissions: The grant on CLIs taking it from config, empty otherwise.

        Returns:
          The config, as the JSON the variable holds.

        Raises:
          ValueError: If what the variable already says is not an object to add to, or holds
            a number JSON cannot write. Refused rather than replaced: the turn would otherwise
            run without what that config said.
        """
        import json5

        named = type(self).configures
        held = environment.get(named)
        if held is None and named not in self._agent.hushed():
            held = os.environ.get(named)
        try:
            said: object = (
                json5.loads(held, parse_float=_finite, parse_constant=_finite)
                if held
                else {}
            )
            if not isinstance(said, dict):
                # Named by its kind alone: what it holds may be a key.
                raise TypeError(type(said).__name__)  # noqa: TRY301 -- refused as below
            config = cast("dict[str, Any]", said)
            if permissions:
                prior = config.get("permission", {})
                if isinstance(prior, str):
                    prior = {"*": prior}
                if not isinstance(prior, dict):
                    raise Unrecoverable(
                        1,
                        [self.command],
                        "",
                        f"{named} has an invalid permission table",
                    )
                config["permission"] = {**cast("dict[str, Any]", prior), **permissions}
                # An agent or a resumed session may override ordinary permission
                # rules. A tool policy still vetoes those calls, even with --auto.
                policies = config.setdefault("policies", [])
                if not isinstance(policies, list):
                    raise Unrecoverable(
                        1, [self.command], "", "Invalid OpenCode policies"
                    )
                cast("list[object]", policies).extend(
                    {"action": "tool.use", "resource": f"{tool}:*", "effect": "deny"}
                    for tool in permissions
                )
            if self._agent.toolbox.offered():
                server = {
                    "type": "local",
                    "command": self._agent.toolbox.command(),
                    "enabled": True,
                }
                config["mcp"] = {**config.get("mcp", {}), "humanize": server}
            if lodged:
                skills = config.get("skills", {})
                config["skills"] = {
                    **skills,
                    "paths": [*skills.get("paths", []), *lodged],
                }
            return json.dumps(self._added(config), separators=(",", ":"))
        except (ValueError, TypeError, AttributeError) as why:
            raise ValueError(
                f"{named} is not a JSON object what the run says can be added to"
            ) from why

    def _fenced(
        self, reached: Reach, granted: dict[str, str]
    ) -> dict[str, str | dict[str, str]]:
        """What the table says about where the agent's own tools may reach under a fence.

        Not what holds the agent to the fence. opencode puts nothing around the commands its
        shell runs or around its own process, so those are held from outside by what it is
        started in whatever is written here -- which is why it is never held by itself, natively.
        What this is for is the agent being refused by its tool, in words it can read, rather
        than by the kernel in an error it may take for something else: its file tools told not to
        change what the fence does not let be written, not to read what it does not let be read,
        and its web tools taken away where the network is cut.

        Only ever narrower than the grant. An edit a grant that writes nothing denies stays
        denied outright, never widened to the paths the CLI writes for itself, and what the
        fence lets be written is answered `allow`. Reading is narrowed only where the fence
        does not let the whole system be read, and writing only where it does not let the whole
        of it be written, so the default permission says nothing here about reading at all.

        Args:
          reached: The whole of what the agent may reach.
          granted: The grant's row of :data:`_GRANTED`.

        Returns:
          The permissions to write over the grant's.
        """
        said: dict[str, str | dict[str, str]] = {}
        writable = reached.writes
        readable = (*reached.reads, *writable)
        worktree = _worktree(self._workspace())
        if os.sep not in writable and granted.get("edit") != "deny":
            said["edit"] = _beneath(writable, worktree, "allow")
        if os.sep not in readable:
            said["read"] = _beneath(readable, worktree, "allow", guarded=_GUARDED)
            said["external_directory"] = _outside(readable)
        if not is_online(self._agent):
            said |= dict.fromkeys(type(self).reaches, "deny")
        return said

    def _reads(self, line: str, *, error: bool) -> Iterator[Event]:
        """Reads one event opencode wrote, as the things it says the agent did.

        Args:
          line: The line, as written.
          error: Whether it came from stderr, which is opencode's own log rather than the
            turn -- kept for a failed turn's diagnostic and shown nowhere.

        Yields:
          What it said, which is nothing for a line saying nothing worth showing.
        """
        if error:
            return
        try:
            said: dict[str, Any] = json.loads(line)
        except json.JSONDecodeError:
            return  # not ours: the odd plain line among the JSON
        part: dict[str, Any] = said.get("part") or {}
        kind = str(said.get("type") or "")
        if self._id is None and (named := said.get("sessionID")):
            # Named on every line it writes: the run's from the first of them, whose log it
            # is whether or not the turn lands.
            self._tells(str(named))
        if kind == "error":
            failed: dict[str, Any] = said.get("error") or {}
            self._failed = json.dumps(failed) if failed else "the turn failed"
        elif kind == "step_finish":
            # Told as the step lands rather than once the run is over, which is what a rate
            # read while the turn is still running is made of.
            counted = self._cost(cast("dict[str, Any]", part.get("tokens") or {}))
            self._spent += int(counted.total)
            self._costing = self._costing + counted
            self._spends(counted)
        elif kind == "tool_use":
            yield from self._tool(part)
        elif (says := _SAYS.get(kind)) is not None:
            words = str(part.get("text") or "")
            marked = str(part.get("id") or "")
            if not words.strip() or (marked and marked in self._shown):
                return  # a part already shown is not the agent saying it twice
            self._shown.add(marked)
            if says == "text":
                # The last thing it says is what the turn answers with; the reasoning on the
                # way there is shown and nothing more.
                self._said = words
            yield Event(kind=says, text=words)

    def _tool(self, part: dict[str, Any]) -> Iterator[Event]:
        """Reads one tool call, as the one line a row of a transcript has room for.

        Args:
          part: The `tool` part, as read.

        Yields:
          What it reached for and what with, once per call.
        """
        marked = str(part.get("id") or "")
        if marked and marked in self._shown:
            return
        self._shown.add(marked)
        state: dict[str, Any] = part.get("state") or {}
        called: dict[str, Any] = state.get("input") or {}
        about = str(state.get("title") or "") or next(
            (
                str(value)
                for value in called.values()
                if isinstance(value, str) and value.strip()
            ),
            "",
        )
        yield Event(
            kind="tool", text=f"{part.get('tool') or 'tool'} {about}".strip()[:120]
        )

    def _cost(self, counted: dict[str, Any]) -> Usage:
        """What one step of a turn cost, by the kind each token went on.

        Every kind of token counts: what a rate is measuring is the traffic, and a cache read
        crosses the wire like anything else. Reasoning is counted beside the output here
        rather than inside it, which is why it is a kind of its own.

        Args:
          counted: The step's `tokens`, as read.

        Returns:
          What that step spent.
        """
        cached: dict[str, Any] = counted.get("cache") or {}
        return Usage(
            {
                name: float(counted.get(name) or 0)
                for name in _COUNTED
                if counted.get(name)
            }
            | {
                f"cache_{name}": float(cached.get(name) or 0)
                for name in _CACHED
                if cached.get(name)
            }
        )

    def _result(self, transcript: str) -> Event:
        """The turn's answer, and what it cost, out of the events it wrote.

        Args:
          transcript: The whole of stdout, already read event by event.

        Returns:
          The `result` the turn ends on.

        Raises:
          subprocess.CalledProcessError: If the turn failed. opencode leaves nonzero for the
            times it could not start at all and says everything else in its events, so a
            model that refused and a turn that said nothing whatever both come back as an
            exit of zero -- and a loop fed either as an answer would be running on it as the
            work of the turn.
        """
        said, failed, spent = self._said, self._failed, self._spent
        if failed is not None:
            raise Failed(1, [type(self).command], said, failed)
        if not transcript.strip():
            raise Failed(
                1, [type(self).command], "", f"{type(self).command} said nothing at all"
            )
        return Event(
            kind="result",
            text=said.strip(),
            tokens={self._agent.config.model: spent} if spent > 0 else {},
            spent=self._costing,
        )

    def _read_session_id(self, transcript: str) -> str:
        """Reads back the session opencode opened, which every event of the turn names.

        Args:
          transcript: Everything the turn printed.

        Returns:
          The session's id.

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
            if named := cast("dict[str, Any]", said).get("sessionID"):
                return str(named)
        raise ValueError(f"{type(self).command} named no session")


def _about(said: object) -> str:
    """What a command or a skill the CLI listed says of itself, on one line."""
    if not isinstance(said, dict):
        return ""
    about = cast("dict[str, Any]", said).get("description")
    return " ".join(str(about).split()) if about else ""


@dataclass(frozen=True, kw_only=True)
class OpencodeAgentConfig(AgentConfig):
    """What opencode is configured with: the common model and effort, and what it adds.

    The model is written as opencode writes it, `provider/id`, since a model here belongs to
    the provider that serves it and opencode is asked for the pair.

    The rest is the way in to what a turn would otherwise decide for itself. Every one of them
    defaults to what a bare ``opencode run`` does, so an agent that says none of them is that
    command with a protocol to read and a directory to read it in and nothing else added.

    Attributes:
      cli_agent: Which of the CLI's own agents a turn runs as, by name, or "" for the one it
        starts with. Its agents carry a prompt, a model and a tool list apiece, so this is the
        CLI's own way of saying what kind of turn this is. `cli_agent` rather than `agent`
        because an agent here is the thing being configured: what this names is one of the
        several the CLI ships under that word, and the two would otherwise read as each other.
        A name it does not know it warns about and runs the default for, which is a setting
        that quietly did nothing, so a name with a space in it -- the way one gets misspelled
        -- is refused here instead.
      thinking: Whether the turn says the thinking on the way to its answer. Off, as the CLI
        is: the reasoning parts become events only where `--thinking` asked for them. What the
        turn spent on reasoning is counted either way, being part of every step's own totals,
        so this buys the words and not the figure.
      pure: Whether the turn runs without the plugins installed around the CLI rather than in
        it. Off, as the CLI is, and on for a run that has to be answerable for what was in it:
        somebody else's plugin is somebody else's code inside the turn.
      unattended: Whether the turn carries the CLI's own auto-approve flag, which answers yes
        to everything the permission table has not refused outright. Unsaid, which is the flag
        wherever the agent runs in a fence and no flag at all where it runs in none: a grant is
        never held by asking, and a turn waiting on an approval nobody is there to give is a
        flow that has stopped -- but an agent nobody fenced is one driven by hand, which asked
        for the CLI as it comes, and that does not come carrying this. The fence and not the
        web switch beside it: what this grants is editing and running commands, and a turn
        that asked only for less has asked for neither. On is the flag whatever the config
        says. Off, the CLI answers its own asks by refusing them, which is a turn held to what
        it was allowed up front.
      permission_table: Whether the grant read off `fence` and `web_search` reach the CLI at
        all, as a table written for this turn in the variable it reads one from. Unsaid, which
        writes one wherever there is anything to put in it and leaves the variable alone where
        there is not: a config with no fence and no web switch is a turn run under whatever the
        person at this machine has configured, which is what a bare ``opencode run`` is. On
        says as much outright and comes to the same thing, this table holding those settings
        and nothing else -- asking for one where none was said is asking for an empty table.
        Off is that person's table for a turn that does have something to say, with
        `unattended` still deciding what becomes of anything that table leaves to be asked
        about. Off leaves this backend no way of withholding anything, so a fence that writes
        nothing, whose file-writing tools are withheld in this table and nowhere else, and web
        search switched off are both refused beside it: a setting the CLI never hears is a
        setting that lies. So is a fence that cuts the network, whose web tools are taken
        away in this table and nowhere else; a fence that writes somewhere and does not cut
        the network is still held whole from outside, and only loses the rules that let its
        tools refuse in words.
    """

    cli_agent: str = ""
    thinking: bool = False
    pure: bool = False
    unattended: bool | None = None
    permission_table: bool | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if any(letter.isspace() for letter in self.cli_agent):
            raise ValueError(
                f"cli_agent must be one of the CLI's own agent names, "
                f"not {self.cli_agent!r}"
            )
        # Of the refusal itself rather than of anything falsy: unsaid is not off, and a
        # config that answered neither question is the one config there is nothing here to
        # refuse -- what it asked for is this backend saying nothing, which is the table
        # being away.
        if why := self.withholds(
            nothing=self.fence is not None and not self.fence.writes,
            offline=self.fence is not None and not self.fence.online,
        ):
            raise Unserved(why)

    def withholds(self, *, nothing: bool, offline: bool) -> str:
        """What it leaves no way of keeping from the agent, or "" where there is nothing.

        Args:
          nothing: Whether the agent may write nothing.
          offline: Whether it may not reach the network.
        """
        if self.permission_table is not False:
            return ""
        said = [
            named
            for named, narrowed in (
                # `is False` rather than a truth test: a config that settles nothing about
                # the web says nothing to this table either, and nothing said is nothing
                # that can be withheld. The same rule the rest of this package reads the
                # three-answer `web_search` by.
                ("web_search=False", self.web_search is False),
                # A fence that writes nothing has its file-writing tools withheld here and
                # nowhere else, and one that cuts the network
                # takes the web tools away here whatever `web_search` says: a tool that runs at a
                # host the fence still passes would otherwise be a way out of it.
                ("a fence that writes nothing", nothing),
                ("a fence that cuts the network", offline),
            )
            if narrowed
        ]
        if not said:
            return ""
        return (
            "permission_table=False withholds the only table this backend hears "
            f"{' and '.join(said)} in"
        )


class OpencodeAgent(AgentBase):
    """opencode, driven through its own command line, one run per turn."""

    #: What it counts, read off the same tables its driver reads a step's usage with. Every
    #: kind there is: opencode counts its reasoning beside the output rather than inside it,
    #: and says what a cache read and a cache write came to on their own. All five of them
    #: whether or not the turn was asked to say its thinking -- a step reports what it spent
    #: on reasoning either way, and `thinking` only decides whether the words come too.
    counts: ClassVar[frozenset[str]] = frozenset(_COUNTED) | {
        f"cache_{named}" for named in _CACHED
    }

    #: What its configuration is called, in its directory under `$XDG_CONFIG_HOME`.
    configured: ClassVar[str] = "opencode"

    @classmethod
    def has(cls, at: Path, session_id: str) -> bool:
        """Whether a file is named for it, or one of the databases there holds it."""
        from .opencode_rows import has

        return super().has(at, session_id) or has(at, session_id)

    def refuses(self, fence: Any) -> str:
        """Refuses what only the table carries, of a config that has none written.

        Whoever starts its CLI holds it to its fence, which its config then says nothing of.
        """
        config = cast("OpencodeAgentConfig", self._config)
        said = config.withholds(nothing=not fence.writes, offline=not fence.online)
        return super().refuses(fence) or said

    def fenced(self) -> Any:
        """The fence of a CLI this process starts, with :meth:`hosts` let through."""
        fence = super().fenced()
        if fence is None:
            return None
        return fence.granting(hosts=self.hosts(self._environ() or os.environ))

    def hosts(self, environ: Mapping[str, str], work: str | None = None) -> list[str]:
        """The host of the model API that its configuration points the model at.

        What pi's `models.json` is to pi, its config is here: a provider of its own, at a
        `baseURL` written there and in no variable. A gateway declared there would be cut off at
        `network=False` with every other host, and the turn could not reach its own model. Only
        the provider the model is named under, and nothing where no config declares it.

        Read as the CLI reads its config, every source over the one before, so the `baseURL`
        let through is the one the CLI will use: `config.json`, `<name>.json` and
        `<name>.jsonc` in its directory under `$XDG_CONFIG_HOME`, the file `<NAME>_CONFIG`
        names, then `<NAME>_CONFIG_CONTENT` itself -- each JSON with comments, and with its
        `{env:VAR}` said as the variable. Not a project's own config: a host a repository's file
        named would be one the repository, or the agent writing into it, opened past a cut
        network.

        Args:
          environ: What the CLI finds its config by.
          work: Where the session works, for what its user's own files say alone, or None for
            whatever files those are.
        """
        import json5

        named, variable = self.configured, self.configured.upper()
        at = Path(environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / named
        files = [at / "config.json", at / f"{named}.json", at / f"{named}.jsonc"]
        if chosen := environ.get(f"{variable}_CONFIG"):
            files.append(Path(chosen))
        texts: list[str] = []
        for one in files:
            # A file that is not there is one the CLI skips too.
            with contextlib.suppress(OSError, UnicodeError):
                if (text := users_own(one, work)) is not None:
                    texts.append(text)
        if content := environ.get(f"{variable}_CONFIG_CONTENT"):
            texts.append(content)
        provider = self.config.model.partition("/")[0]
        host = ""
        for text in texts:
            said = re.sub(r"\{env:([^}]+)\}", lambda m: environ.get(m[1], ""), text)
            try:
                url = json5.loads(said)["provider"][provider]["options"]["baseURL"]
            # A config that does not declare the provider leaves the one before it standing.
            except (ValueError, KeyError, TypeError):
                continue
            # Of a whole address alone: the CLI calls none that names no scheme.
            host = place(str(url)) if "://" in str(url) else ""
        return [host] if host else []

    def new(self, cwd: str | os.PathLike[str] | None = None) -> OpencodeSession:
        """Opens a new opencode session, in the directory it is given or in this one."""
        return OpencodeSession(self, cwd)
