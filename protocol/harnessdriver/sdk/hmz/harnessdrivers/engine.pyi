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
  `Unrecoverable`, `Usage`, `say`; and `Attempt`, one try of a turn, which what it spends is
  charged to (below).
- Hooks: `Moment`, `Occasion`, `Verdict`, `Gate`, `Hook`, `Hooks`, `Hung`, `Unhooked`,
  `EVERYWHERE`, `SUBAGENTS`, `WAITING`, `about`, `answers`, `arriving`.
- Starting a CLI: `popen`, `run`, `signalled`, `spawnable`, `program`, `elsewhere`,
  `runs_elsewhere`, `named`, `NativeCommand`, `Watchdog`, `BackgroundWait`,
  `BACKGROUND_WAIT`, `BACKGROUND_CLEANUP`, `snapshot`, and
  `supervises` (whether a turn can be supervised on this machine at all). Of a driver that says
  `starts` in its answer to driver.hello, `popen` (one held open, a `Process`), `run` (one run
  to its end) and `signalled` have the owner start or signal it (process.start, process.run and
  process.signal of protocol/harnessdriver/openrpc.json), and never this process; `Runs` is
  where and how it runs, as session.open says it; and `relayed` the command a library that
  starts its CLI itself is given in place of the CLI, which has the owner start it.
- Asking a CLI what it runs, what `CanListModels` answers: `loaded` (the one JSON object a
  CLI printed), `rungs` (the efforts one model takes: its CLI's ladder narrowed to what the
  CLI said of it, the whole ladder where it said nothing); and `strict` (a JSON Schema held
  closed with every property required, as a strict structured output takes it); and `Model` (one
  model at the rungs it takes) and `Way` (one way an account is made).
- Its home and the machine it works on: `Home`, `Virtual`, `merged`, `merger`, `Fence`,
  `inside`, `natives`, `AnchorConfig`, `AnchoredConfig`, and `fetched` (one file of the
  machine an anchor reaches, as that machine has it, or None where nothing is there). A
  merger is called with the home, what `merged` was given, and the agent's `readable` and
  `writable` judges, and copies the user's files only through `copied` (a directory copied
  for an agent through no link, of it what a judge lets the agent read), and makes a
  directory among them only through `unlinked` (a directory reached from `/` through no
  link, one missing on the way made where a judge lets it). `open_everywhere` says whether a
  fence holds nothing on any machine it is drawn on, rather than on this one alone. Of a driver
  that says `starts`:
  `Edits`, what a driver asks of the home its CLI is started in (home.open and home.write of
  protocol/harnessdriver/openrpc.json: `reads`, `rewrites`, `without`, `scoped`, `bare`,
  `files`, `own`, `copies`, `makes`); `Permit`, what the session is held to, asked by
  `reads(path)`, `writes(path)`, `online` and `fenced`; and `work_file` (one file of the
  machine of the work, or None where nothing is there).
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

What a turn spends is the driver's to report and the engine's to count, attempt by attempt:
each try of a turn at one agent is an `Attempt` -- every try again, every try of a stand-in the
turn falls back to, every goal -- opened before anything of it is sent, and what a failed
attempt spent counts as what a landed one did. A driver reports:

- Each request as it comes back, through `SessionBase._spends(usage, *, turn=True, model="",
  checks=True, to=None)`: what it cost, as a `Usage` by kind, and the model that served it --
  as the backend names that model, or "" where it does not say. `turn` is whether it is a
  request of its own rather than a settling of ones already reported; `checks=False` for a
  report made off the turn's own thread, by one reader serving every session of an agent,
  which counts it without reading the turn's budget there; `to` is the attempt it is of, as
  `SessionBase._attempting()` answered while that attempt's turn ran, for a report arriving
  after another attempt opened -- None for the last attempt opened in the session. Each report
  is of new spending: a request is reported once, never again in a later report, late ones
  included. A request whose model the backend has not named is reported naming none, never at
  a guess.
- What each answer cost, as the `result` it ends on states it -- one for a turn, and one for each
  answer of a `StreamSessionBase` turn to a word put in mid-turn -- or the `failed` event such a
  turn ends on instead: its `spent` by kind, its `tokens` by model, and, from a backend that
  tells the two apart, its `models`, each model's spending by kind. Where `models` is empty and
  `tokens` names one model, all of `spent` is that model's; naming several, it says nothing of
  which spent which kind. An answer's end is of the reports since the end before it. A
  `failed` event that says none of these says nothing of what its answer cost: it is no end of
  it, and settles nothing.
- Nothing about what it does not know. A kind a `Usage` names is reported, at 0 too; a kind it
  leaves out is not, and a `Usage` naming no kind reports nothing: a request known to have
  cost nothing is reported as its kinds at 0, never as an empty `Usage`.

The engine charges each answer, kind by kind, the larger of what was reported of it and what
its end stated, and each model the larger of what was reported of it and what the end said it
spent, so that an end repeating the reports adds nothing. What was reported naming no model is
taken to be what the end said a model spent beyond the reports of it; whatever the reports
leave unexplained is charged at the agent's own model. An end that states exactly what the
answer cost, model by model, as a backend's own cumulative totals do
(`Attempt.states(..., whole=True)`), supersedes what was reported of the answer instead. What
was reported of work an end says is still going on (`going`) is left to the end that counts it.
A report after an end is a later answer's, charged as it came until an end says it. What a
turn has spent is so what its attempts did; a limit it reached stays reached, and a budget
spent stays spent.

Exact, accounted or unknown (`Counting`, worst first `UNKNOWN`, `ACCOUNTED`, `EXACT`): a driver
charges an attempt only what it can say, and never apportions what it cannot. A driver that reads
both its backend's reports of each request and the backend's
own totals is exact only where the two reconcile: every request it settles is told apart by an
id, has the final usage its backend said, and was spent on one model whose total rose; and the
requests settled at each model add up, kind by kind, to exactly what its total rose by. Anything
else -- a request whose model, end or long-context line it cannot tell, or whether it is still
being written, one its backend never showed, a report charged at no model or at a nearer line
than its request went on past, totals found and not read, a counter that no longer counts from
where it was settled, totals saying a model bought what no token counts, such as a web search
-- leaves the attempt not known: the driver charges what it can say and calls
`Attempt.inexact()`. A driver that counts an attempt from its backend's own per-response records,
each response priced at the model its record names, under controls it verified for the session,
rather than from every token reported at the model that served it, calls `Attempt.accounted()`:
what the records cannot see is a residual it states, never a bound. Either is for good, and an
attempt's counting only ever falls (`Attempt.counting`); its charge is told it -- a `Charge`
takes the `Counting` beside what was charged -- and a strict finite cap takes an accounted
charge only under strict cost caps that take what is accounted, and one not known never. A
driver that verified, for the session an attempt is taken in, that its backend serves it under
a subscription sign-in whose plan includes its use -- a ChatGPT plan, or a claude.ai plan
that includes Claude Code's use -- rather than billing it per use, calls
`Attempt.subscribed()`, for good and never from the way an account was made alone: all the
attempt is charged is then API-equivalent
(`hmz.flows.Usage.api_equivalent`), its use priced at list rates, no less exact or accounted
for that (metered until then; a `Charge` takes that after the `Counting`). The
engine leaves an attempt not known for a try left -- failed, cut off, or its reader gone --
while some of what was reported of it is settled by no end, what an end said was still going on
included.

A conversation takes one turn or goal at a time: one asked for on the thread of a turn or goal
still being taken -- by a watcher of it, say -- is refused. A driver whose goal is a prompt of
its own takes it as a turn with `SessionBase._goal_turn(prompt)`.

`AgentBase.attributes` says whether every token an agent's turns spend is reported against the
model that served it. False, the engine's own answer, for an agent whose CLI can spend on models
of its own choosing -- its own subagents, a model it hands requests to -- without reporting what
each spent, and for one nobody has checked; True only where the driver reports every request at
the model that served it, as it lands or in what the attempt ends on. `AgentBase.counting` says
how well what an agent's turns spend can be known before any turn: `EXACT` where it attributes,
`UNKNOWN` otherwise, unless its driver counts its turns from its backend's own records for a
configuration that can be, which answers `ACCOUNTED`; `AgentBase.uncounted` says, in the words a
run's admission says it after the route, what keeps it from what the run's strictness takes, or
"" for nothing said, the engine's own answer. `AgentBase.strictness` (`Strictness`, `OFF` for an
agent driven by hand) is how strictly the run the agent is part of holds its finite cost limits,
set by whatever drives the flow before anything asks how well a turn can be counted, and given
to every stand-in: a driver whose turns can be accounted configures them for it.
`AgentBase.at(nous)` is the agent a turn at a concrete nous is taken by -- this one at its own,
else the stand-in made there and kept nowhere, starting and installing nothing -- to be asked
both. What an agent spends is taken for all it cost (`hmz.flows.Usage.cost_complete`) only where
it is exact, and for all it cost where what is accounted counts too
(`hmz.flows.Usage.cost_accounted`) only where it is exact or accounted.

`SessionBase.strictly_capped` says whether the turn about to be taken is held to a finite cost
limit under strict cost caps, as whatever drives the flow sets it before each turn or goal, and
the engine tells a stand-in taking that turn. A driver that finds, before it sends anything,
that it cannot count the turn as the run's strictness takes raises `Unrecoverable`, where the
turn is so capped, rather than send what would only be stopped once it had begun to spend, and
tells the attempt nothing, since it spent nothing; a turn no such limit holds goes on, its
attempt told `Attempt.inexact()`, not known.
"""

from typing import Any

__all__ = [
    "ACP_ALWAYS",
    "ACP_ANSWERED",
    "ACP_CAPABILITIES",
    "ACP_GRANTS",
    "ACP_SAYS",
    "ACP_VERSION",
    "BACKGROUND_CLEANUP",
    "BACKGROUND_WAIT",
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
    "Attempt",
    "BackgroundWait",
    "Budget",
    "CommandSessionBase",
    "Counting",
    "Edits",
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
    "Model",
    "Moment",
    "NativeCommand",
    "Occasion",
    "Permit",
    "Process",
    "Question",
    "ReflectiveCommand",
    "ReflectiveTool",
    "Runs",
    "Saying",
    "Session",
    "SessionBase",
    "Skill",
    "Stopped",
    "StreamSessionBase",
    "Strictness",
    "Toolbox",
    "Unfenced",
    "Unhooked",
    "Unrecoverable",
    "Unserved",
    "Usage",
    "Verdict",
    "Virtual",
    "Watchdog",
    "Way",
    "about",
    "acp_bridged",
    "anchored",
    "answers",
    "arriving",
    "backends",
    "copied",
    "elsewhere",
    "ended",
    "fetched",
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
    "relayed",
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
    "work_file",
]

def __getattr__(name: str) -> Any:
    """One of the engine's names listed above."""
