# ruff: noqa: PYI021, F822 -- the docstrings state the behaviour; the names are __getattr__'s
"""What a harness driver's agent and sessions are written with: hmz's own engine, re-exported.

Every name `hmz.harnessdrivers.engine.__all__` lists is the very object hmz's own drivers
use, re-exported from hmz's engine so that a driver importing it from here keeps working when
the engine's modules move. Their behaviour is the engine's own and is not restated here; the
names, and what each is for, are:

- The bases: `AgentBase` (one CLI at one account, model and effort, holding sessions; a
  subclass implements `new(cwd)`), `SessionBase` (one conversation), `CommandSessionBase` (a
  CLI run once per turn: `_turn(prompt) -> (argv, stdin)`, `_reads(line, *, error)`,
  `_result(transcript) -> Event`, `_read_session_id(transcript) -> str`),
  `StreamSessionBase` (one held open over a stream: `_command`, `_write`, `_read`, `_stale`,
  `_restarted`), `AgentConfig` (what an agent is built from, a frozen dataclass a driver
  subclasses), `Meter`, `identifying`, `DRAIN_SECONDS`, `KEEPING`, `WINDOW`, `ended`,
  `programs`, `IN_SHAPE`, and the ACP driver `AcpAgent`, `AcpAgentConfig`, `AcpSession`,
  `McpServer` with `ACP_ALWAYS`, `ACP_ANSWERED`, `ACP_CAPABILITIES`, `ACP_GRANTS`,
  `ACP_SAYS`, `ACP_VERSION`, `acp_bridged`.
- Settings: `Budget`, `CUTOFFS`, `OUTCOMES`, `SERVICE_TIERS`, `Unfenced`, `Unserved`,
  `anchored`.
- What a turn yields: `Event` and `KINDS`, `Failed`, `Question`, `Saying`, `Stopped`,
  `Unrecoverable`, `Usage`, `say`.
- Hooks: `Moment`, `Occasion`, `Verdict`, `Gate`, `Hook`, `Hooks`, `Hung`, `Unhooked`,
  `EVERYWHERE`, `SUBAGENTS`, `WAITING`, `about`, `answers`, `arriving`.
- Starting a CLI: `popen`, `run`, `signalled`, `spawnable`, `program`, `elsewhere`,
  `runs_elsewhere`, `named`, `NativeCommand`, `Watchdog`, `snapshot`, and
  `supervises` (whether a turn can be supervised on this machine at all).
- Asking a CLI what it runs, what `CanListModels` answers: `loaded` (the one JSON object a
  CLI printed), `rungs` (the efforts one model takes: its CLI's ladder narrowed to what the
  CLI said of it, the whole ladder where it said nothing); and `strict` (a JSON Schema held
  closed with every property required, as a strict structured output takes it).
- Its home and the machine it works on: `Home`, `Virtual`, `merged`, `merger`, `Fence`,
  `inside`, `natives`, `AnchorConfig`, `AnchoredConfig`. A merger is called with the home, what
  `merged` was given, and the agent's `readable` and `writable` judges, and copies the user's
  files only through `copied` (a directory copied for an agent through no link, of it what a
  judge lets the agent read), and makes a directory among them only through `unlinked` (a
  directory reached from `/` through no link, one missing on the way made where a judge lets
  it). `open_everywhere` says whether a fence holds nothing on any machine it is drawn on,
  rather than on this one alone.
- The flow's own tools and skills: `Toolbox`, `serve`, `ReflectiveTool`, `ReflectiveCommand`,
  `Loaded`, `Skill` (one skill a CLI would load, what `CanListSkills.skills` answers),
  `SKILLS` (the directory of skills every CLI's home and project hold) and `shortened_skill`
  (a skill's description on one line, cut to what a row has room for).
- A trace's sessions, what `CanReadTraces.collect` answers: `Session`, `Action`, `label`,
  `mapping`, `records`, `summarize`, `text_of`, `title_of`, `truncate`, `wanted`; and `wire`,
  a module reading protobuf by field number, for a log kept with no schema to read it against.
  A CLI's home is one an agent's fence may write, so its files are read through no link:
  `records` (a JSON Lines log read as its records; none for a file it cannot open or read as
  a regular file reached from `/` through no link, gone or unreadable as much as a link),
  `opened` (such a file opened to be read, a descriptor the caller closes; `OSError` where it
  is none) and `reached` (whether a path is one as it is asked, for what is opened by its
  name, such as a database, which then opens whatever stands there).
- Whole modules: `backends`, `litellm_params` (a litellm account as litellm's own model string
  and parameters: `prefix`, `spelled`, `credentials`), `models`, `prices`, `providers`,
  `settings`.
"""

from typing import Any

__all__ = [
    "ACP_ALWAYS",
    "ACP_ANSWERED",
    "ACP_CAPABILITIES",
    "ACP_GRANTS",
    "ACP_SAYS",
    "ACP_VERSION",
    "CUTOFFS",
    "DRAIN_SECONDS",
    "EVERYWHERE",
    "IN_SHAPE",
    "KEEPING",
    "KINDS",
    "OUTCOMES",
    "SERVICE_TIERS",
    "SKILLS",
    "SUBAGENTS",
    "WAITING",
    "WINDOW",
    "AcpAgent",
    "AcpAgentConfig",
    "AcpSession",
    "Action",
    "AgentBase",
    "AgentConfig",
    "AnchorConfig",
    "AnchoredConfig",
    "Budget",
    "CommandSessionBase",
    "Event",
    "Failed",
    "Fence",
    "Gate",
    "Home",
    "Hook",
    "Hooks",
    "Hung",
    "Loaded",
    "McpServer",
    "Meter",
    "Moment",
    "NativeCommand",
    "Occasion",
    "Question",
    "ReflectiveCommand",
    "ReflectiveTool",
    "Saying",
    "Session",
    "SessionBase",
    "Skill",
    "Stopped",
    "StreamSessionBase",
    "Toolbox",
    "Unfenced",
    "Unhooked",
    "Unrecoverable",
    "Unserved",
    "Usage",
    "Verdict",
    "Virtual",
    "Watchdog",
    "about",
    "acp_bridged",
    "anchored",
    "answers",
    "arriving",
    "backends",
    "copied",
    "elsewhere",
    "ended",
    "identifying",
    "inside",
    "label",
    "litellm_params",
    "loaded",
    "mapping",
    "merged",
    "merger",
    "models",
    "named",
    "natives",
    "open_everywhere",
    "opened",
    "popen",
    "prices",
    "program",
    "programs",
    "providers",
    "reached",
    "records",
    "run",
    "rungs",
    "runs_elsewhere",
    "say",
    "serve",
    "settings",
    "shortened_skill",
    "signalled",
    "snapshot",
    "spawnable",
    "strict",
    "summarize",
    "supervises",
    "text_of",
    "title_of",
    "truncate",
    "unlinked",
    "wanted",
    "wire",
]

def __getattr__(name: str) -> Any:
    """One of the engine's names listed above."""
