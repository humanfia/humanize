hmz-flows(1)

# NAME

hmz-flows - list flows, show what one declares, check and set up an epic

# SYNOPSIS

*hmz flows list* [*-w* _DIR_]

*hmz flows show* _NAME_ [*-w* _DIR_]

*hmz flows backends*

*hmz flows check* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]... [*--resume*] [*-w* _DIR_]

*hmz flows setup* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]... [*-w* _DIR_]

*hmz flows fork* _FLOW_ [*-w* _DIR_]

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
	it would refuse to start it. Starts no epic.

*setup*
	Has the workspace remember the line as the whole set-up of _FLOW_: nothing
	the line omits outlasts it, but the backup targets kept without *--backup*.
	A param the flow types as a boolean, integer or number is kept as one where
	its text reads as one.

*fork*
	Copies the flow's whole directory, its *hmz.toml* included, into the
	workspace's *.hmz/flows/*_ID_; a flow that is an archive lands unpacked.

*-a*, *-e*, *-p*, *--profile-flow*, *--profile-environment* and *--backup* are
read as *hmz exec*(1) reads them; agents and envs are passed on unread. A
malformed *-a* or *-e* item, a role given twice, a *-p* *hmz exec* refuses, and
*--backup none* beside another target are usage errors that ask nothing of the
daemon.

# OPTIONS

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
	*check*: check resuming the newest epic of the flow.

*-w*, *--workspace* _DIR_
	The workspace; the current directory by default.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused, or *check* found the epic would be refused;
*2* usage error; *3* the daemon cannot be reached; *130* interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz flows list
hmz flows check ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5
hmz flows show humanize1:gen-plan
```
