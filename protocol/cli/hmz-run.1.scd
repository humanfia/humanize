hmz-run(1)

# NAME

hmz-run - run, follow, and manage flows

# SYNOPSIS

*hmz run* *-f* _REF_ [*-a* _AGENTS_]... [*-e* _ENVS_]... [*--flow-env* _SPEC_]
\[*-p* _PARAMS_]... [*--profile-flow*] [*--profile-environment*] [*--resume*]
\[*--backup* _TARGET_]... [*--json*] [*--no-color*] [*--*] _TASK_

*hmz run start* _REF_ [_TASK_] [*-a* _AGENTS_]... [*-e* _ENVS_]...
\[*--flow-env* _SPEC_] [*-p* _PARAMS_]... [*--profile-flow*]
\[*--profile-environment*] [*--resume* | *--resume-from* _EPIC_]
\[*--backup* _TARGET_]... [*--no-backup*] [*--remember*] [*--scratch*] [*--away*]
\[*--follow*] [*--slot* _SLOT_]

*hmz run list* [*--status* _STATUS_] [*--flow* _NAME_] [*--search* _TEXT_]
\[*--offset* _N_] [*--limit* _N_]

*hmz run show* _NAME_

*hmz run stop* [*--force*] [*--slot* _SLOT_]

*hmz run quit* [*--slot* _SLOT_]

*hmz run export* _NAME_ [*-o* _FILE_] [*--artifacts*]

*hmz run import* _FILE_ [*--there*]

*hmz run attach* [*--slot* _SLOT_] [*--no-replay*]

*hmz run say* _TEXT_ [*--to* _WHO_] [*--slot* _SLOT_]

*hmz run answer* [_TEXT_] [*--question* _ID_] [*--value* _JSON_] [*--slot* _SLOT_]

*hmz run face* _QUESTION_ [*--slot* _SLOT_]

*hmz run board* [_KEY_ [_VALUE_]] [*--remove*] [*--slot* _SLOT_]

*hmz run claim* [_ROLE_...] [*--take*] [*--no-replay*] [*--slot* _SLOT_]

*hmz run release* _ROLE_ [*--slot* _SLOT_]

*hmz run afk* [_ROLE_] [*--back*] [*--slot* _SLOT_]

*hmz run status* [*--slot* _SLOT_]

*hmz run trace* _NAME_

*hmz run timeline* _NAME_ [*--spans*]

*hmz run span* _NAME_ _ID_ [*--layout* _LAYOUT_]

*hmz run usage* [*--days* _N_]

Every form but *hmz run -f* also takes global options *-t*/*--target* _NAME_,
*--json*, *--no-color*, *-q*/*--quiet* and *-v*/*--verbose*. *list* and *usage*
also take *--workspace* _DIR_, and *start*, *stop*, *quit*, *attach*, *say*,
*answer*, *face*, *board*, *claim*, *release*, *afk* and *status* also take
*-w*/*--workspace* _DIR_.

# DESCRIPTION

*hmz run* both executes agent flows as epics and manages existing epics.
*hmz run -f* runs on this machine's controller; every other form acts on the
target controller (*-t*/*--target*, *local* by default).

## Streaming flow execution

*hmz run -f* _REF_ ... _TASK_ runs the flow _REF_ names as one new epic in the
current directory and follows it until it ends. A task beginning with *-*
follows *--*.

Each *-a*, *-e* and *-p* is split into items at every *,* outside *[ ]* that is
followed, after optional white space, by _KEY_*=* or *budget.*_KEY_*=*; the
items of every occurrence of one option form one list. An empty item is a
usage error.

## Grammar

```
flow-ref   = own / path [":" entry] / id [":" entry]
own        = ":" entry                       ; in `load` alone
path       = "." / ".." / ("./" / "../" / "/" / "~/") text
             ; text: *(any but NUL and control characters), spaces included
id         = github / other
github     = "github.com/" segment "/" segment *("/" segment) ["@" version]
other      = host "/" segment *("/" segment) ["//" segment *("/" segment)] ["@" version]
host       = name *("." name) "." top [":" port] / name *("." name) ":" port
             ; small letters; not github.com, with a port or without
top        = %x61-7A [*(lower-alnum / "-") lower-alnum]
             ; begins with a letter: an address in digits is given with its port
name       = lower-alnum [*(lower-alnum / "-") lower-alnum]
port       = 1*5DIGIT
segment    = 1*(ALPHA / DIGIT / "." / "_" / "-" / "~")
             ; not ".", "..", ".git", nor beginning "-";
             ; in `github` nor beginning "~", and its repository does not end in ".git"
version    = a whole commit id, or a tag or branch name that git-check-ref-format(1) allows
             ; and that holds no character of the Unicode category Cf:
             ; invisible, or turning the direction of the text
entry      = (ALPHA / DIGIT / "_") *(ALPHA / DIGIT / "_" / "." / "-")
agent      = role "=" (harness ["@" account] "/" model [":" effort] / agent-alias)
env        = role "=" flow-env
flow-env   = driver ["@" (machine / "[" address "]")] [workdir]
driver     = %x61-7A *(%x61-7A / DIGIT / "-")
address    = [login "@"] hostname [":" 1*5DIGIT]
workdir    = "/" *VCHAR
param      = key "=" value / "budget." limit "=" value
key        = (ALPHA / DIGIT / "_") *(ALPHA / DIGIT / "_" / "." / "-")
limit      = "duration" / "cost" / "output_tokens"
           / "graceful" ["." ("duration" / "cost" / "output_tokens")]
```

- The entry of a path is what follows its last `:`, where that holds no `/`:
  `./a:b/` names the directory `a:b`.
- The version of an id goes from its first `@` to the next `:`; git allows no
  `:` in a name, so nothing is escaped.
- On `github.com` the first two segments are the repository; elsewhere
  everything before `//` is. No other host is ever added.
- `3.20/M` is no id, as its last label begins with a digit: a price in a chat
  after `$` stays text.
- Two addresses of one repository, as after a renaming, are two flows: nothing
  follows a redirect to find the name.
- `~` alone is no path; `/`, `./` and `~/` are. A path may hold characters of
  Cf: names in Persian and in Indian scripts do.
- The repository is asked for at `https://<host>/<repository>`, through the
  user's own `insteadOf` where there is one.
- *-f* takes a _flow-ref_ but _own_: a path, or an id. Any other text, a
  name as earlier releases took one among them, exits 2 before a daemon is
  called, with a message that gives the form of an id and *hmz flow list*
  first and, only where the current directory has a directory of that name
  holding an *hmz.toml*, *./*_NAME_ as the code of this directory, not the
  published flow. Where a _flow-ref_ names no entry, it is *main*.
- A path is read on the machine of the flow env, a relative one from its
  directory; nothing of this machine is sent to another, so a *~* meant there
  is quoted. An id is fetched on that machine, and what was fetched is written
  to standard error. *hmz run* installs nothing.
- _role_ is a Python identifier, given at most once across *-e*, and across
  *-a* at most once for scalar roles or repeated in order for sequence roles
  (`list[Agent]`, `tuple[Agent, ...]`, `Sequence[Agent]`). A rest with no */*
  names a configured agent alias (*hmz-agent*(1)).
- _driver_ is the *id* of an env driver (*local*, *ssh*, *docker*, *swarm*,
  *apple-container*, *slurm*, or an installed driver package).
- *budget.duration* takes seconds, unit-suffixed numbers (*w d h m s*), ISO
  8601 duration or *HH:MM:SS*; *budget.cost* US dollars (optionally with *$*)
  or *inf*; *budget.output_tokens* a whole number (with *\_*, *k* or *m*);
  *budget.graceful*[*.*_LIMIT_] a boolean. A budget setting none of *duration*,
  *cost* and *output_tokens* is a usage error, and a run with no budget is
  refused.

## Output and signals

Without *--json*, the answer of each turn is written to standard output and
progress to standard error. With *--json*, standard output receives an NDJSON
stream of events conforming to *protocol/cli/schemas/run-event.schema.json*, each
flushed as written.

On *SIGINT*, *SIGTERM* or *SIGHUP* during a foreground streaming run, *hmz run*
stops its epic, waits until it has ended, and exits with 128 plus the signal
number. A second *SIGINT* forces the epic and exits within 5 seconds.

## Epic management subcommands

*start*
	Starts the flow _REF_ names as a new epic on the target controller in
	*-w*/*--workspace* (current directory by default), and returns as soon as it
	has started; with *--follow*, writes the epic as *attach* does until it ends.
	Without _TASK_, the epic's task is empty.

*list*
	Lists matching epics newest first: name, status, flow, start time and task.

*show*
	Shows one epic's full metadata and outcome fields.

*stop*
	Gracefully stops the running epic of the host that *-w* and *--slot* name;
	with *--force*, also closes every session that has a turn open.

*quit*
	Closes the host that *-w* and *--slot* name, with every epic it runs. Its
	process ends within 15 seconds; the epics' records are kept.

*export*
	Exports the epic as a *.hmzepic* archive, copies it to this machine
	atomically (mode 0600), and writes its absolute path. What the run's flow
	registered is always in it as records; with *--artifacts*, the bytes of
	those files are carried too. An archive carries only what its manifest's
	*artifacts.carried* says it does.

*import*
	Copies _FILE_ to the controller (or reads it directly on the controller with
	*--there*) and imports the epic. The bytes of the files the run registered
	are checked against the archive's manifest and records, and kept with the
	epic; an archive whose bytes are not what it says it carries is refused,
	and a backup never carries them. Refused if an epic of that name already
	exists.

*attach*, *say*, *answer*, *face*, *board*, *claim*, *release*, *afk*, *status*
	Attach to and steer a running epic host: stream host events (*attach*),
	send text (*say*), answer waiting questions (*answer*, *face*), inspect or
	update board entries (*board*), claim/release human roles (*claim*,
	*release*), mark roles away (*afk*), or show host state (*status*).

*trace*, *timeline*, *span*, *usage*
	Inspect an epic's session trace, process/track timeline, single span, or
	aggregate token/cost usage across epics and chats over *--days*.

# OPTIONS

*-f*, *--flow* _REF_
	Flow to run: a path or an id (see *Grammar*).

*-a*, *--agents* _ROLE_=_SPEC_[,...]
	Agent binding for a role. Repeatable.

*-e*, *--envs* _ROLE_=_SPEC_[,...]
	Environment binding for a role, including binding or overriding a flow's
	*LocalEnv* role as well as any other declared environment role. Repeatable.

*--flow-env* _SPEC_
	Bind the flow's execution environment using the unified
	*DRIVER[@MACHINE][/WORKDIR]* or *DRIVER@[ADDRESS]/WORKDIR* spec grammar,
	forwarded as *flow_env* to *epic.start* and *flows.check*.

*-p*, *--params* _KEY_=_VALUE_[,...]
	Flow parameter or *budget.* limit. Repeatable.

*--profile-flow*, *--profile-environment*
	Enable flow or environment profiling.

*--resume*, *--resume-from* _EPIC_
	Resume the newest resumable epic of this flow in the workspace, or
	(*start*) the explicit epic _EPIC_.

*--backup* _TARGET_, *--no-backup*
	Backup targets for the epic (repeatable), or (*start*) disable backups,
	which *--backup none* does for *hmz run -f*.

*--force*, *--follow*
	*stop*: force-stop the epic; *start*: follow events until the epic ends.

*--remember*, *--scratch*, *--away*
	*start*: remember setup for the workspace; start in a folderless scratch
	workspace; start with every role away.

*--slot* _SLOT_
	Host slot on the workspace (*""* by default; *exec:* allocates a new slot).

*--status* _STATUS_
	*list*: filter by *running*, *done*, *failed*, *stopped* or *unfinished*.

*--flow* _NAME_
	*list*: filter by flow name.

*--search* _TEXT_
	*list*: filter by substring in task, flow or name.

*--offset* _N_, *--limit* _N_
	*list*: pagination offset and limit (1–200, default 50).

*-o*, *--output* _FILE_
	*export*: destination file or directory.

*--artifacts*
	*export*: carry the bytes of the files the run registered, not only the
	records of them; those bytes are not scrubbed.

*--there*
	*import*: read _FILE_ from the controller's own filesystem.

*--no-replay*, *--to* _WHO_, *--question* _ID_, *--value* _JSON_, *--remove*, *--take*, *--back*, *--spans*, *--layout* _LAYOUT_, *--days* _N_
	Subcommand-specific options for steering and inspection.

*-t*, *--target* _NAME_, *-w*, *--workspace* _DIR_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, flow returned, or budget stopped the epic.

*1*
	Refused, runtime error, or epic ended *failed* or *crashed*.

*2*
	Usage error, pre-start validation refusal, or epic ended *refused*.

*3*
	Target controller unreachable or timed out.

*129*, *130*, *143*
	Interrupted by *SIGHUP*, *SIGINT* or *SIGTERM*.

# ENVIRONMENT

*HOME*
	Expands leading *~* in paths where applicable.

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The Unix socket of this machine's controller.

# EXAMPLES

Run the flow *ralph_loop* of *humanfia/basic-flows* with a 5 USD budget:

```
hmz run -f github.com/humanfia/basic-flows/ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5 "$(cat TASK.md)"
```

List failed runs, export one, and stop a running epic:

```
hmz run list --status failed --limit 10
hmz run export 20261117T100000.000Z-ab12cd -o ~/archives/
hmz run stop -w ~/work/app
```
