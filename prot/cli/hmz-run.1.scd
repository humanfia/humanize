hmz-run(1)

# NAME

hmz-run - run an agent flow in this directory

# SYNOPSIS

*hmz run* *-f* _REF_ [*-a* _AGENTS_]... [*-e* _ENVS_]... [*-p* _PARAMS_]...
\[*--profile-flow*] [*--profile-environment*] [*--resume*] [*--json*]
\[*--backup* _TARGET_]... [*--*] _TASK_

# DESCRIPTION

*hmz run* runs the flow _REF_ names as one new epic in this machine's daemon,
starting the daemon where none runs, with the current directory as its
workspace and every role away, and follows the epic until it ends. A question
the flow asks is answered as for an away outworlder. _TASK_ is the task of the
epic; one beginning with *-* follows *--*. Options may come before or after
_TASK_. Ending *hmz run* other than by a signal does not stop the epic.

Each *-a*, *-e* and *-p* is split into items at every *,* outside *[ ]* that is
followed, after optional white space, by _KEY_*=* or *budget.*_KEY_*=*; the
items of every occurrence of one option form one list. An empty item is a
usage error.

## Grammar

```
ref      = name [":" key] / path [":" key] / vcs
name     = ["@" flowverse "/"] id
id       = %x61-7A *(%x61-7A / DIGIT / "_" / "-")
key      = (ALPHA / DIGIT / "_") *(ALPHA / DIGIT / "_" / "." / "-")
path     = ("." / "/" / "~") *VCHAR
vcs      = "git+" url ["@" rev] ["#" subdir] [":" key]
agent    = role "=" (harness ["@" account] "/" model [":" effort] / nous)
env      = role "=" driver ["@" (runtime / "[" host "]")] [workdir]
driver  = %x61-7A *(%x61-7A / DIGIT / "-")
host     = [login "@"] hostname [":" 1*5DIGIT]
workdir  = "/" *VCHAR
param    = key "=" value / "budget." limit "=" value
limit    = "duration" / "cost" / "output_tokens"
         / "graceful" ["." ("duration" / "cost" / "output_tokens")]
```

- A _REF_ beginning *git+* or containing *#* is a _vcs_; one beginning *.*,
  */* or *~* a _path_; any other a _name_. For a bare _ID_, *hmz run*
  searches *user* first, then flows installed from *official*, then flows
  installed from other flowverses. Among these other flowverses, those
  named by a ref come before those without a ref. Each group is sorted
  by flowverse name. A bare _ID_ skips *local*.
  Use *@local/*_ID_ or a path for the workspace's *.hmz/flows* and
  *@user/*_ID_ for the user's flows. _ID_ is the *id* of a flow's
  *hmz.toml*, found in any directory, or any *.zip*, *.tar*, *.tar.gz*, *.tgz* or
  *.tar.xz* archive, holding one at any depth of those places. *:*_KEY_ names one
  of the entry points the *hmz.toml* declares as *[entries.*_KEY_*]*; it may be
  left out only where the flow declares one, and is otherwise refused with the
  keys it declares. A _path_ names a flow directory or archive, a _vcs_'s
  _subdir_ a flow directory or archive of the repository. *hmz run* never
  installs a flow.
- _role_ is a Python identifier, given at most once across every *-a*, and at
  most once across every *-e*. _model_ is passed to the harness unchecked; a
  text after the last *:* that is empty or letters is the effort, and an empty
  or *auto* effort is the harness's default. Without *@*_ACCOUNT_ the harness
  runs as the machine's own login. A rest with no */* names a virtual nous.
- _driver_ is the *id* of an env driver there is: *local*, *ssh*, *docker*,
  *swarm*, *apple-container* and *slurm* are hmz's own, and any other one is
  found as a package (see *hmz-driver*(1)); one there is none of is refused,
  listing those there are. *local* takes no provider; *ssh* requires one. A
  bracketed host is for *ssh* only. Without a provider, any other driver
  means this machine, which only one whose package says *here-default* has
  (*docker*, *swarm*, *apple-container* and *slurm* do); any other requires
  one. _workdir_ may be omitted only where the runtime was
  written with one; */~* is the login's home.
- *budget.duration* takes seconds, unit-suffixed numbers (*w d h m s*), an ISO
  8601 duration or *HH:MM:SS*; *budget.cost* US dollars, optionally with *$*, or
  *inf*; *budget.output_tokens* a whole number, with *\_*, *k* or *m*;
  *budget.graceful*[*.*_LIMIT_] a boolean (*1 true yes on* / *0 false no off*).
  A budget setting none of *duration*, *cost* and *output_tokens* is a usage
  error, and a line with no budget is refused.

## Refusals

A well-formed line that cannot run is refused before any agent starts, written
to standard error as *hmz run: error:* _REASON_, with status 2: a flow that
cannot be found or loaded; a role the flow does not declare or fills itself; a
required role unfilled; a harness or capability the role does not allow; an
unknown account; params the flow refuses; an unsatisfiable *--resume*; an
unknown backup target; an env that cannot be reached or lacks the resources
its role declares; an agent role whose CLI refuses the permission it declares
wherever it runs, or that nothing could hold to it, nor to any narrower
permission, at any place its sessions can work that is known by then (this
machine's directories; another machine only for a harness supervised from
here, or where every runtime there says its machines cannot fence), before any
env is reached, whether or not the flow would open it;
a skill that cannot be fetched; the daemon's own refusal.
Under strict cost caps (*strict_cost_caps* in the settings) with a finite
*budget.cost*, that includes a route an agent's turns can be taken at, its own or
one its nous can fall back to, that has no price for its tokens, at the service
tier its agent asks for, in the price list, a stale or missing one fetched
first, or whose harness cannot say what
each model it runs spends as well as they take it: exactly, or under
*strict_cost_caps = "accounted"* exactly or accounted, counted from the
backend's own per-response records; and a *--resume* of an epic whose line was
counted under an older rule than Humanize counts spend by now, or, unless they
are *"accounted"*, some of whose spend is accounted rather than exact. Without
them, a route with no price is said once on standard error and the epic runs.

Under strict cost caps, an epic whose *budget.cost* is finite ends *refused*
once one of its turns spends what cannot be counted as they take it, and so
does any epic its flow lets such a turn's refusal end, written to standard
error as *hmz run: error:* _REASON_, with status 2.

## Output

Earlier storage can be reported once on standard error. A flow uses current
storage without prompting for migration. See *hmz-migrate*(1).

Without *--json*, the answer of each turn is written to standard output, and
the progress of the epic to standard error.

With *--json*, standard output holds an NDJSON stream, one object per event of
the epic, each flushed as written, each as *prot/cli/schemas/run-event.schema.json*;
nothing else is written to standard output.

## Signals

On *SIGINT*, *SIGTERM* or *SIGHUP*, *hmz run* stops its epic, waits until it
has ended, and exits with 128 plus the number of the first signal. A signal
ignored at start stays ignored. A second *SIGINT* forces the epic and ends the
process within 5 seconds.

# OPTIONS

*-f*, *--flow* _REF_
	The flow to run. Required; the last given is used.

*-a*, *--agents* _ROLE_=_SPEC_[,...]
	What an agent role runs. Repeatable.

*-e*, *--envs* _ROLE_=_SPEC_[,...]
	Where an environment role works. Repeatable.

*-p*, *--params* _KEY_=_VALUE_[,...]
	A flow param, read as its type or as JSON, or a *budget.* limit.
	Repeatable.

*--profile-flow*
	Profile the flow's own Python code for the epic.

*--profile-environment*
	Profile the programs the epic's agents start.

*--resume*
	Pick up the newest epic of this flow in this workspace that no epic picked
	up, passing over one that is going and one that saved no progress, with the
	agents, envs, params and budget this command gives. Where anything else
	stands in that epic's way, the run is refused with status 2, never started
	from an older epic. Under a finite *budget.cost*, what the epics it goes on
	from spent counts against that cost. Without it every epic starts from the
	beginning.

*--json*
	Write the epic's events as NDJSON to standard output.

*--backup* _TARGET_
	A backup target of the settings to back the epic up to. Repeatable. *none*
	backs up nowhere and stands alone. Absent, the default targets.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	The flow returned, or the epic's budget stopped it.

*1*
	The epic ended *failed* or *crashed*, or the daemon cannot be reached or is
	of another protocol version.

*2*
	Usage error, a refusal before the epic started, or the epic ended
	*refused*.

*129*, *130*, *143*
	*SIGHUP*, *SIGINT* or *SIGTERM* stopped the epic. 130 also where
	interrupted before the epic started or after it ended.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written. No option has an equivalent variable.

# FILES

_WORKSPACE_/.hmz/flows/
	Flows of the flowverse *local*.

_DATA_/flows/
	Flows of the flowverse *user*.

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

Run *ralph_loop* with Claude Code at effort *high* until it returns or has
spent 5 US dollars:

```
hmz run -f ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5 "$(cat TASK.md)"
```

Run the workspace's flow *review* on the runtime *gpu-box* for at most two
hours, back it up to *lab*, and write its events as NDJSON:

```
hmz run -f @local/review -a rev=codex@work/gpt-5:medium -e repo=ssh@gpu-box/~/repo \
  -p budget.duration=2h,budget.graceful=yes --backup lab --json -- "-fix the build"
```
