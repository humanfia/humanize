hmz-flow(1)

# NAME

hmz-flow - list flows, show what one declares, check and set up an epic, and install flows

# SYNOPSIS

*hmz flow list* [*-w* _DIR_]

*hmz flow show* _NAME_ [*-w* _DIR_]

*hmz flow backends*

*hmz flow check* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]... [*--resume*] [*-w* _DIR_]

*hmz flow setup* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]... [*-w* _DIR_]

*hmz flow fork* _FLOW_ [*-w* _DIR_]

*hmz flow install* _FLOW_ [*--version* _VERSION_]

*hmz flow rm* _FLOW_ [*-y*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on flows. A _FLOW_ of *check*
beginning *./* or *../* is sent as an absolute path read against the current
directory; any other is sent as written.

*list*
	Every flow on offer in the workspace: one name per entry point, _ID_ for a
	flow that declares one and _ID_*:*_KEY_ for each of one that declares
	several, read off each flow's *hmz.toml* without loading it; then every
	directory or archive where flows are kept that is skipped, and why.

*show*
	What the flow declares, and what the workspace last set it up with. A _NAME_
	without *:*_KEY_ of a flow that declares several entry points is refused
	with the keys it declares.

*backends*
	The harnesses with their accounts and models, and the envs on offer.

*check*
	Has the daemon check an epic of _FLOW_ set up as the line says, refusing as
	it would refuse to start it, but for what only reaching its envs, or asking
	what this machine can fence, tells. Starts no epic, and fetches no price list:
	under strict cost caps with a finite *budget.cost*, where the one kept is
	stale or missing, it says the list needs refreshing rather than answering of
	it, unless a harness that cannot say what each model spends as well as the
	strict cost caps take refuses it, and a start fetches it and decides. It
	refuses an agent role whose CLI refuses its permission wherever it runs;
	asking what this machine can fence is left to the start. A check that passes
	says in its *--json* what would hold each agent role's agent; one refused for
	what would hold a role's own agent carries that in the refusal's data, which
	the SDK and the daemon's API return and this command does not print.

*setup*
	Has the workspace remember the line as the whole set-up of _FLOW_: nothing
	the line omits outlasts it, but the backup targets kept without *--backup*.
	A param the flow types as a boolean, integer or number is kept as one where
	its text reads as one.

*fork*
	Copies the flow's whole directory, its *hmz.toml* included, into the
	workspace's *.hmz/flows/*_ID_; a flow that is an archive lands unpacked.

*install*
	Installs _FLOW_, *@*_VERSE_*/*_ID_ or an _ID_ of *official*, out of the
	flowverse that lists it, or updates it to the default version, or switches
	it to *--version*; the versions, and which one is the default, are as
	*hmz-flowverse*(1) says. A Git source includes the optional *@*_REF_ and
	*#*_DIR_. Changing either on a flow, or on the flowverse holding it,
	requires uninstalling and reinstalling the flow. The refusal names both
	sources without login details. For updates, omit *@*_REF_ on a ref to a
	flow and publish version tags instead.

*rm*
	Uninstalls _FLOW_, named as *install* names it, asking first.

*install* and *rm* send the current directory, whole, as the workspace, and are
refused while an epic is going on the daemon's machine.

*-a*, *-e*, *-p*, *--profile-flow*, *--profile-environment* and *--backup* are
read as *hmz-run*(1) reads them; agents and envs are passed on unread. A
malformed *-a* or *-e* item, a role given twice, a *-p* *hmz run* refuses, and
*--backup none* beside another target are usage errors that ask nothing of the
daemon.

# OPTIONS

## list, show, backends, check, setup, fork

*-a*, *--agents* _ROLE_=_AGENT_
	*check*, *setup*: an agent for a role. Repeatable.

*-e*, *--envs* _ROLE_=_ENV_
	*check*, *setup*: an environment for a role. Repeatable.

*-p*, *--params* _KEY_=_VALUE_
	*check*, *setup*: a flow param or *budget.* limit. Repeatable.

*--profile-flow*
	*check*, *setup*: profile the flow's own code.

*--profile-environment*
	*check*, *setup*: profile the programs its agents start.

*--backup* _NAME_
	*check*, *setup*: a backup target, *none* for none. Repeatable.

*--resume*
	*check*: check resuming the epic *hmz run*(1) *--resume* picks up, refused
	as that would be; under a finite *budget.cost*, the budget answered is that
	cost less what the epics it goes on from spent.

*-w*, *--workspace* _DIR_
	The workspace; the current directory by default.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

## install

*--version* _VERSION_
	The version, a tag, the ref or *current*; the default by default.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

## rm

*-y*, *--yes*
	Do not ask.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused, *check* found the epic would be refused, or
*rm* was not answered yes or nobody could be asked; *2* usage error; *3* the daemon cannot be reached; *130* interrupted.

# ENVIRONMENT

None.

# FILES

_${XDG_DATA_HOME}/hmz/flowverses/VERSE/installed/ID/_, on the daemon's machine
	A flow *install* put there, with its *.installed.json*; *rm* removes it.

# EXAMPLES

```
hmz flow list
hmz flow check ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5
hmz flow show humanize1:gen-plan
hmz flow install @team/review --version v1.2.0
```
