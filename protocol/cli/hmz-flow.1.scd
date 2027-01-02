hmz-flow(1)

# NAME

hmz-flow - list the flows of a catalogue, show what one declares, and check and set up an epic

# SYNOPSIS

*hmz flow list* [_CATALOG_]

*hmz flow show* _FLOW_ [*--flow-env* _SPEC_]

*hmz flow backends*

*hmz flow check* _FLOW_ [*--flow-env* _SPEC_] [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]... [*--resume*]

*hmz flow setup* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]...

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *show*, *check* and
*setup* also take *-w*/*--workspace* _DIR_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on flows. A _FLOW_ is a path or an
id, as *hmz-run*(1) reads *-f*, and is refused the same way, with status 2,
before a daemon is called. A relative path is sent as written: it is taken on
the machine of the flow env, from its directory.

*list*
	The flows the public catalogue lists, or the catalogue whose id is
	_CATALOG_: each one's whole id, description and versions. Nothing it lists
	is fetched or run; a catalogue is for looking alone, and being listed in
	one is no review.

*show*
	What _FLOW_ declares, and the set-up last kept for it in the workspace. Its
	code is read where an epic of it would run: an id is fetched on that
	machine, and its code runs there as the user, outside the sandbox. What was
	fetched is written to standard error. For a flow env whose driver makes
	what it opens, a container or a job, nothing is opened, fetched or run,
	and what the flow declares is told once an epic of it has started.

*backends*
	The harnesses, accounts, models and env drivers there are.

*check*, *setup*
	Check an epic of _FLOW_ without starting it, reading the flow as *show*
	does (*check*); keep the set-up as the workspace's for _FLOW_ (*setup*).

# OPTIONS

*-a*, *--agents* _ROLE_=_AGENT_, *-e*, *--envs* _ROLE_=_ENV_, *-p*, *--params* _KEY_=_VALUE_
	*check*, *setup*: agent, env, and parameter/budget bindings (repeatable,
	parsed as in *hmz-run*(1)).

*--profile-flow*, *--profile-environment*, *--backup* _NAME_, *--resume*
	*check*, *setup*: profiling, backup targets, and resume validation.

*--flow-env* _SPEC_
	*show*, *check*: where the flow itself runs, as *hmz-run*(1) reads it.

*-t*, *--target* _NAME_, *-w*, *--workspace* _DIR_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused, or *check* found the epic would be refused.

*2*
	Usage error.

*3*
	Target controller cannot be reached.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

None: the daemon keeps what is fetched (*hmz-daemon*(1)).

# EXAMPLES

```
hmz flow list
hmz flow show github.com/humanfia/basic-flows/ralph_loop
hmz flow check ./flows/review -a coder=claude/claude-opus-5:high -p budget.cost=5
```
