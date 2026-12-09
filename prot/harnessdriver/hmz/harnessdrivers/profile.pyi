# ruff: noqa: PYI021 -- the docstrings are the protocol's statement of behaviour
"""What is true of one coding agent CLI, as everything outside its driver needs to know it.

A harness driver's `profile` is a `Profile`: what the CLI is called and answers to, how hard it
thinks, where its home is and which files under it a session is logged to, and the rest each
field states (`hmz/src/hmz/harnessdrivers/profile.py` documents every field). `Sign`,
`Hooked`, `Launcher` and `Bundled` are the shapes some of its fields are written in; a `Way`
is `hmz.model.accounts.Way`, one way an account of the CLI is made.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

__all__ = [
    "ALIKE",
    "UNSAID",
    "Bundled",
    "Hooked",
    "Launcher",
    "Profile",
    "Sign",
    "alike",
]

type Way = Any

#: Every name one credential goes by, across the CLIs that read it.
ALIKE: tuple[tuple[str, ...], ...]

#: The one rung offered for a CLI that says nothing of its efforts: it takes any.
UNSAID: str

def alike(variable: str) -> tuple[str, ...]:
    """Every name one credential goes by, that one included."""

@dataclass(frozen=True, slots=True)
class Sign:
    """One thing a CLI says when a turn stops, and which kind of failure that makes it.

    Written down here, beside everything else that is true of a backend, rather than as a
    regex in whichever driver met it first: what a CLI says when it fails is a fact about that
    CLI, and a fact about a CLI is written down once.

    Attributes:
      fault: The kind, as :data:`FAULTS` names them.
      says: What to look for in what it said, as a regular expression read without case. It is
        searched for rather than matched, these being sentences inside a stream rather than
        the whole of one.
    """

    fault: str
    says: str

@dataclass(frozen=True, slots=True)
class Hooked:
    """How one CLI takes a table of hooks written for a single run of it.

    A hook table under the CLI's own home is everybody's: it fires for the turns a person takes
    at their own prompt as well as for a flow's, and a flow that wrote one there would be a
    flow that changed that machine. What is wanted is a table this run is told about and
    nothing else reads, which these CLIs offer in three different shapes -- so which shape it
    is, and what it is called, is written down here beside everything else that is true of a
    backend.

    Attributes:
      seam: Which way the CLI is told: `flag` for a table named on its command line, `env` for
        one named by a variable of its own, `config` for one set as a key of the settings a
        turn is started with. The three are the whole of it, so a fourth is a typo rather than
        a seam and is refused where a type checker reads this.
      name: What that flag, variable or key is called, exactly as the CLI spells it.
    """

    seam: Literal["flag", "env", "config"]
    name: str

@dataclass(frozen=True, slots=True)
class Launcher:
    """One file of a project's own that can make its CLI start a program, and where in it.

    A hook, an MCP server it spawns, a helper it asks for a key, a plugin it loads: each is a
    program the CLI starts on the machine the CLI runs on, because a project said so. Which is
    the work's machine wherever the CLI is too, and some other one wherever it is not -- see
    :mod:`hmz.coganchor.crossing`, which reads these.

    Attributes:
      path: The file, relative to a directory the CLI works in, in `/`-separated parts; or
        a directory, ending in `/`, of programs the CLI loads, which counts where it holds
        anything.
      keys: Where in it, as dotted key paths -- `hooks`, `mcpServers.*.command` -- `*` being
        any one key of a table or item of a list. One that is there and holds anything says
        the file starts something. Empty for a file whose being there at all says so, and
        for a directory.
    """

    path: str
    keys: tuple[str, ...] = ...

@dataclass(frozen=True, slots=True)
class Bundled:
    """One file inside a CLI's own install, and what says it is the file that was meant.

    A CLI shipped as a bundle is one file with the whole of it inside, minified and rewritten
    by whatever built it, so nothing about it is stable between releases: what was patched this
    morning is a different file tonight, under the same path. A fingerprint is what makes
    reaching into one safe -- a file that does not answer to this is one nobody here has seen,
    and is left alone rather than patched on the strength of its name.

    What it answers to is a shape rather than one build, and that is what keeps it true. A
    fingerprint written as the bytes of the release it was read off -- `VERSION:"2.1.269"` --
    is one that stops matching the morning the next release lands, and stops matching in
    silence: the patch reaches nothing, the run takes the shallower way in, and nobody is told
    the deeper road closed. The question a fingerprint is actually asked is whether the file at
    this path is the program this was written against rather than whatever the directory holds
    today, and what answers that is the bundle's shape -- that its graph parses, that it
    carries the constant a patch is written around, that the constant sits in one module a
    patch can be put in -- not which digits that constant happens to hold this week. So the
    shape is what is written down here, and which release is installed stops being a fact
    anybody has to keep up to date in order for the deeper road to stay open.

    Attributes:
      path: Where the file is, relative to the directory the CLI is installed in, as a glob:
        a bundle is versioned by the directory over it far more often than by its own name.
      says: A pattern -- a regular expression, matched against each module's source as bytes --
        that the module a patch is written into contains: the call being reached for or the
        constant beside it, spelled as the bundler leaves it and left open wherever a release
        varies it. A pattern rather than a literal, so bytes meant literally are escaped before
        they go in -- `re.escape` does it -- and a bracket that was left unescaped is refused
        below rather than quietly read as a group. Said rather than defaulted, since a bundle
        named by its path alone is the thing this exists to prevent.
      digest: The SHA-256 of that file whole, as it was last seen, and "" for a bundle
        recognized by what it contains rather than by being exactly one release -- which is
        most of them, a release a week being a digest a week.
    """

    path: str
    says: str
    digest: str = ...
    def __post_init__(self) -> None:
        """Refuses a fingerprint that is not a pattern, where it is written rather than read."""

@dataclass(frozen=True, slots=True)
class Profile:
    """One coding agent CLI, as everything outside its driver needs to know it.

    Attributes:
      name: What this backend is called here, which is the command it is installed as.
      aliases: What a command line may call it, this name included. A backend is named twice
        where both spellings are what people call it, and neither is ambiguous.
      home_var: The environment variable that moves its home directory.
      home_dir: Where that home is by default, under this user's own.
      home_in: What to look under inside the directory that variable names, for a backend
        whose variable is the one every program shares -- `XDG_DATA_HOME` says where all of
        them keep their data, and this one's is a directory of its own under it. Empty for a
        backend whose variable names its home outright, which is what a variable of its own
        does.
      logs: The files one session is logged to under that home, as globs taking `{ident}`.
        Claude gets two -- a sub-agent it starts writes its own transcript, and the tokens it
        spends are the run's.
      encodes: Whether those globs name a session by its id written in URL-safe base64 rather
        than by the id itself. MiniMax Code's is: a session's directory is named for the
        moment it opened and `session_` and the id encoded, and nothing under its home is
        named for the id as the CLI states it. Read by :meth:`logged`, so that whatever looks
        for a log asks one question whichever of the two spellings it is under.
      sessions: Where under that home a session is kept: everything one writes, and
        everything a resumed or forked one reads back -- the transcripts, the index they are
        found by, what the CLI keeps per conversation beside them. Paths relative to the home,
        any part of which may be a glob of one name (`state_*.sqlite*`, `projects/*/x`), a
        directory standing for everything inside it. These, and only these, are what a
        Humanize turn keeps in a directory of Humanize's own instead: the settings, the
        skills and the credentials stay the CLI's. Read off what a turn of each actually
        wrote and read, with a tracer, rather than off its documentation. Empty for a
        backend nothing is written down about, whose sessions stay where it keeps them.
      told: Whether its driver tells the CLI where to keep those, so that nothing has to be
        answered for it: dsh is started by Humanize's own SDK call, which names its session
        root outright.
      skills: The skill files under that home, as globs, each naming the `SKILL.md` of one
        skill -- which is where the CLI itself looks for the skills a user has installed.
        Empty for a backend that can be given no skills, and for one that offers no way of
        being told which of them to load: a list to choose from that nothing acts on is a
        list that lies.
      shared: The same, under the user's own home rather than under the backend's: `.agents`
        is the directory more than one of these has agreed to read, and a backend that reads
        it goes on reading it wherever `home_var` has moved its own home to.
      config: The same, under the directory every program keeps its configuration in --
        whatever `XDG_CONFIG_HOME` names, or `~/.config` where nothing has moved it. Each
        glob carries the backend's own directory under it, as `shared`'s carry `.agents`.
        Empty for a backend that keeps its skills beside its data, which is most of them:
        this is for opencode and mimocode, whose sessions and credentials are under the data
        home and whose skills are not, so that one `home_var` cannot name both.
      works: The same, under the workspace rather than under either home: a skill kept beside
        the project it is for. A backend may read more than one such directory.
      rewrites: What under its home it rewrites while it runs, relative to the home -- the
        configuration it keeps its own notes in, which is the user's. Non-empty for a CLI whose
        every process is started in a virtual home instead (:mod:`hmz.coganchor.homes`), where
        each of these is a copy of the user's that goes with the process and everything else
        is a link to theirs. Empty for a CLI started in the user's own home, which is every
        one that has not said otherwise.
      outside: For each of those it keeps outside its home while `home_var` is unset, where --
        `(path under the home, path under the user's own)`. Claude Code's `.claude.json` is
        at `~/.claude.json` until `CLAUDE_CONFIG_DIR` moves it inside: the copy is made of
        whichever of the two it would have read.
      lodges: Its user-level skills directory under that home, into whose virtual copy a
        flow's own skills are put beside links to the user's. Empty for a backend that can be
        given no skills of a flow's: a flow that brings skills brings that backend none,
        which is a turn run without them rather than a run that will not start. Never the
        workspace: Humanize places nothing of its own there.
      secures: A variable that keeps where it finds its sign-in where the user's own home
        would put it, for a CLI that names a keychain item or a credentials file after its
        home: set, in a virtual home, to the user's own value of `home_var`.
      records: Where it writes down a path of its own home that it reads back later, as
        `(database under its home, as a glob; table; column)`. One written in a virtual home
        names that home, which is gone once the process is: as the home is dropped, each is
        said again with its links followed (:meth:`hmz.coganchor.homes.Home.drop`).
      home_flag: The command-line flag that moves its home, for a CLI no variable moves --
        given the home relative to the directory `home_dir` is in, which is the only way agy's
        `--app_data_dir` takes one. What its virtual home is named to it by, in place of a
        `home_var` it has not got.
      efforts: How hard this backend can be asked to think, hardest first, in its own wording.
        The whole ladder it has words for; a model of it takes some of them, and which ones is
        the backend's to say when it is asked what it runs.
      beyond: The rungs of that ladder it takes but does not list -- a way of running a model
        that is real and undocumented. Written here because no listing of the backend's own
        will ever name one, so a model asked about would otherwise lose it.
      swarms: Whether a turn of this backend also runs as a fleet of subagents rather than as
        one agent. A property of the backend rather than of a model: it is a way of taking a
        turn, and every model that takes turns here takes them that way too.
      searches: Whether this backend can be told whether its agents may search the web. A
        property of the backend rather than of a model, for the reason `swarms` is: reaching
        the web is a tool the CLI hands its agent, and the CLI is what hands it. False for one
        with no way of being told, whose agents go on reaching the web exactly as that CLI
        lets them -- an agent configured not to search on a backend that cannot be told would
        be a setting that lies, so it is refused where it is written instead.
      silence: How long a turn of this backend may say nothing before it is worth looking at,
        in seconds. A fact about the CLI because it differs by CLI: one that streams its
        reasoning is never quiet while it thinks, and one that says nothing between tool calls
        is quiet for the whole of a long one. Generous everywhere -- a turn thinks for minutes
        and says nothing for most of them, so a window short enough to catch a wedge quickly
        is a window that kills healthy turns.
      restarts: Whether what holds a turn of this backend open may be put down and started
        again while the run continues. True for every CLI here: the transport is a process
        Humanize spawned or a runtime it opened, and either can be replaced. This is where a
        backend whose transport is somebody else's to end would say so, and a watchdog that
        found one leaves its turn alone rather than reaching into it.
      resumes: Whether a conversation of this backend survives that, being picked back up by
        the id it was opened under. True for every CLI here, each of which takes a session id
        on the way back in; false for one that can only ever open a new session, whose turn
        taken again is a turn taken from nothing.
      shares: Whether one transport serves every conversation with an agent rather than one
        apiece -- an app server, a daemon. It changes what putting that transport down costs:
        one wedged turn freed, and every other turn on that agent ended with it, which is
        something whoever is watching has to be told rather than left to discover.
      forks: Whether this backend can carry a conversation it is already holding into a
        second one of its own -- `claude --fork-session`, codex's `thread/fork`, `opencode
        run --fork`, `kimi fork` -- which is the whole of what a session clone is made
        of. A property of the backend for the reason `searches` is: the CLI is what keeps a
        conversation, so the CLI is what copies one. False for a backend that can only
        resume the id it minted, whose sessions refuse to be cloned rather than handing back
        a second handle on the one conversation -- two flows each continuing what they take
        to be their own is the failure nothing downstream could explain.
      hooks: How this CLI takes a hook table meant for one run of it, or None for one that
        takes none -- which is either a CLI with no hooks of its own or one whose only hooks
        are the table under its home, where a run's own would be everybody's. What is written
        here is the seam and its name; what goes through it is the layer that uses it.
      preloads: The environment variable this CLI's own runtime takes a preload through, for
        reaching what a turn does from inside the process rather than from outside it --
        `NODE_OPTIONS` for the several of these that are Node programs. Empty for a CLI
        shipped as a binary with no runtime to load anything into, and for one whose runtime
        ignores the variable when it re-execs itself. What is put in it is the layer's; that
        there is somewhere to put it is the fact.
      bundles: The files inside this CLI's install that a layer reaching into it patches, each
        with what says it is the one meant. Empty for a CLI nothing here patches, which is
        every one of them until a layer says otherwise: a bundle is rewritten release by
        release, so reaching into one without a fingerprint is patching whatever happens to be
        at that path today.
      creds: What a login to this backend leaves behind: the paths it reads its credentials
        back out of and writes its refreshed ones to. One under this backend's home per entry,
        one under the user's own home where the entry starts with `~/` -- which is where some
        of them keep a second file -- and one under whatever `XDG_CONFIG_HOME` names where it
        starts with `config/`, which is where a CLI that shares a vendor's account with the
        vendor's other programs keeps it. A directory names everything inside it. These are the
        paths, and only these, that a turn run under a provider is pointed somewhere else: the
        sessions, the settings and the skills are the same ones the CLI already has.
      ways: How credentials get into this backend, one entry per kind it offers -- the
        subscription it signs into, a key, a gateway, an account on a console. What a person
        is offered when they make a provider for it, and what says nothing at all for a
        backend nobody has written the ways of down yet.
      ambient: The other variables this backend would take an account from, which no way of
        its own uses: the vendor's own name for a key, an endpoint somebody exported once, a
        switch onto a cloud. Named so that a turn under a provider can be run without them --
        a key in a shell profile is a key this CLI would rather have than the one it was
        signed in with, and nothing about that reads as wrong until the bill arrives.
      endpoint: Which one of those variables says where a turn of this backend actually goes.
        Named on its own, out of the several base URLs a profile lists, because it is the one
        whose value can be asked what it serves: a CLI pointed at somebody's gateway answers
        with the models it ships rather than with the gateway's, so what a turn could name is
        what is at the other end of this. Empty for a backend whose endpoint's ids are not
        ids a turn of it could name -- one that spells a model `provider/id` out of several
        endpoints at once, or one whose endpoint speaks a protocol of its own -- whose own
        answer is already the account's. :mod:`hmz.coganchor.models` is what reads it.
      signs: What this CLI says when a turn stops that no other one says, and which kind of
        failure each of those makes it. Read before :data:`SIGNS`, which is what every one of
        them says. Empty for a backend whose failures read like everybody else's.
      journal: The files this backend writes its own log to under its home, as globs -- for a
        CLI that keeps why a turn stopped somewhere other than the two streams it answered on.
        Antigravity is the one that does: it exits with a generic error and puts the HTTP
        status in here, so a turn rate-limited by it reads as a turn that simply failed unless
        this is looked at. Empty for the backends that say what went wrong where it happened.
      installs: The one line that puts this CLI on this machine, for the failure where there
        is nothing to run. A turn that fails for a missing CLI is a turn whose whole answer is
        that line, and a person reading `agy: not installed` should not also have to go and
        look it up. Empty for a backend whose install nobody has written down here.
      hosts: The hosts this CLI cannot take a turn without reaching, each exact or a
        `*.suffix` wildcard: its model API, where its sign-in is refreshed, and telemetry only
        where the CLI refuses to run without it. What a flow granting no network still lets
        it reach, through the fence's proxy -- see :func:`reachable`, which adds whatever an
        account points it at instead. Read off each CLI's own bundle rather than off its
        documentation. Empty for a backend nothing is written down about, which such a flow
        then lets reach nothing at all.
      routes: Which of its own ways the local LiteLLM gateway is spoken to it through -- the
        way that points this CLI at somebody's endpoint, which the gateway then is. Every way
        litellm has in is a way in for a backend that names one: :func:`routed` makes them,
        and a turn under one of them is this CLI speaking its own protocol to a gateway on
        loopback that speaks the account's onward. Empty for a backend nobody has said which
        of its ways that is, which is offered none of them.
      launchers: The files of a project's own this CLI reads that can make it start a
        program -- its hooks, the MCP servers it spawns, the helpers it asks -- searched for
        in the directory it works in and every one above it up to the workspace. Empty for a
        CLI that reads none, or one nobody has written down.
      formerly: What a release before kept somewhere it no longer does, as `(path under the
        user's own home, path under the directory this process keeps this backend's home
        in)`: each moved there the first time this process asks for the home -- never into one
        already there, which would be two of everything, and left where it is if it cannot be
        moved. Empty for a backend whose home has never moved, which is every CLI's.
    """

    name: str
    aliases: tuple[str, ...]
    home_var: str
    home_dir: str
    logs: tuple[str, ...]
    efforts: tuple[str, ...]
    home_in: str = ...
    encodes: bool = ...
    sessions: tuple[str, ...] = ...
    told: bool = ...
    skills: tuple[str, ...] = ...
    shared: tuple[str, ...] = ...
    config: tuple[str, ...] = ...
    works: tuple[str, ...] = ...
    rewrites: tuple[str, ...] = ...
    outside: tuple[tuple[str, str], ...] = ...
    lodges: str = ...
    secures: str = ...
    records: tuple[tuple[str, str, str], ...] = ...
    home_flag: str = ...
    beyond: tuple[str, ...] = ...
    swarms: bool = ...
    searches: bool = ...
    silence: float = ...
    restarts: bool = ...
    resumes: bool = ...
    shares: bool = ...
    forks: bool = ...
    hooks: Hooked | None = ...
    preloads: str = ...
    bundles: tuple[Bundled, ...] = ...
    creds: tuple[str, ...] = ...
    ways: tuple[Way, ...] = ...
    ambient: tuple[str, ...] = ...
    endpoint: str = ...
    signs: tuple[Sign, ...] = ...
    journal: tuple[str, ...] = ...
    installs: str = ...
    hosts: tuple[str, ...] = ...
    routes: str = ...
    launchers: tuple[Launcher, ...] = ...
    formerly: tuple[tuple[str, str], ...] = ...
    def takes(self, effort: str) -> bool:
        """Whether this backend has a word for a rung by that name."""
    def logged(self, ident: str) -> tuple[str, ...]:
        """The globs one session is logged to under this backend's home."""
    def directory(self, environment: Mapping[str, str] | None = ...) -> Path:
        """Where this backend keeps its state and its logs, wherever it has been moved to."""
    @staticmethod
    def configuration() -> Path:
        """The directory programs keep their configuration in, wherever it has been moved to."""
    def accounts(self) -> frozenset[str]:
        """Every variable this backend would take an account from, whoever set it."""
    def hushes(self) -> frozenset[str]:
        """`accounts()`, and every other spelling of each that names the same credential."""
    def credentials(self) -> tuple[tuple[str, str], ...]:
        """Every path this backend keeps a credential at, and where it is kept relative to."""
    def kept(
        self, at: Path, environment: Mapping[str, str] | None = ...
    ) -> tuple[tuple[str, str], ...]:
        """Every place one of its sessions is kept, and where a Humanize turn keeps it instead."""
