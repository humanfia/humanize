hmz-flow(1)

# NAME

hmz-flow - list flows, show what one declares, check and set up an epic, and install flows

# SYNOPSIS

*hmz flow list*

*hmz flow show* _NAME_

*hmz flow backends*

*hmz flow check* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]... [*--resume*]

*hmz flow setup* _FLOW_ [*-a* _ROLE_=_AGENT_]... [*-e* _ROLE_=_ENV_]...
\[*-p* _KEY_=_VALUE_]... [*--profile-flow*] [*--profile-environment*]
\[*--backup* _NAME_]...

*hmz flow fork* _FLOW_

*hmz flow install* _FLOW_ [*--version* _VERSION_]

*hmz flow rm* _FLOW_ [*-y*]

*hmz flow source list*

*hmz flow source show* _NAME_

*hmz flow source add* _URL_ [*--name* _NAME_]

*hmz flow source rm* _NAME_ [*-y*]

*hmz flow source sync* _NAME_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *list*, *show*,
*check*, *setup* and *fork* also take *-w*/*--workspace* _DIR_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on flows and flow sources (formerly
known as flowverses: directories, archives, or Git repositories whose root
*hmz.toml* declares *type = "flowverse"*). A _FLOW_ of *check* or _URL_ of
*source add* beginning *./* or *../* is resolved against the current directory;
any other is sent as written.

*list*, *show*, *backends*
	List every flow available in the workspace (one entry per entry point,
	plus skipped entries with reasons); inspect a flow's declarations and last
	workspace setup; list available harnesses, accounts, models and env
	drivers.

*check*, *setup*, *fork*
	Validate a flow configuration without starting an epic (*check*); save the
	configuration as the workspace's remembered setup for _FLOW_ (*setup*);
	copy _FLOW_ unpacked into _WORKSPACE_/.hmz/flows/_ID_ (*fork*).

*install*, *rm*
	Install _FLOW_ (*@*_SOURCE_*/*_ID_ or an _ID_ from *official*) at
	*--version* (defaulting to the newest non-prerelease semver tag or
	*current*), or uninstall _FLOW_ (confirming unless *-y*). Refused while an
	epic is running on the controller. A package of format 1 may name a set-up
	command, which the controller runs as its user, outside any sandbox, as
	_FLOW_ is installed, updated or switched. Only install trusted code.

*source list*, *source show*, *source add*, *source rm*, *source sync*
	Manage flow sources: list configured sources, installed flows, updates and
	skipped refs (*source list*); inspect one source and its flows/versions
	(*source show*); register and fetch a new source (*source add*); remove a
	source and every flow installed from it, confirming unless *-y* (*source
	rm*, refused while an epic is running); or re-fetch a source and refresh
	its tags (*source sync*).

# OPTIONS

*-a*, *--agents* _ROLE_=_AGENT_, *-e*, *--envs* _ROLE_=_ENV_, *-p*, *--params* _KEY_=_VALUE_
	*check*, *setup*: agent, env, and parameter/budget bindings (repeatable,
	parsed as in *hmz-run*(1)).

*--profile-flow*, *--profile-environment*, *--backup* _NAME_, *--resume*
	*check*, *setup*: profiling, backup targets, and resume validation.

*--version* _VERSION_
	*install*: specific tag, ref, or *current*.

*--name* _NAME_
	*source add*: local name for the flow source (defaults to URL basename).

*-t*, *--target* _NAME_, *-w*, *--workspace* _DIR_, *--json*, *-y*, *--yes*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused, *check* found the epic would be refused, or confirmation not
	answered yes.

*2*
	Usage error.

*3*
	Target controller cannot be reached.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

On the controller's machine:

_${XDG_DATA_HOME}/hmz/flows/NAME/hmz.toml_
	Flow source reference written by *source add* and deleted by *source rm*.

_${XDG_DATA_HOME}/hmz/flowverses/SOURCE/installed/ID/_
	Installed flows and their *.installed.json* metadata.

# EXAMPLES

```
hmz flow list
hmz flow check ralph_loop -a coder=claude/claude-opus-5:high -p budget.cost=5
hmz flow source add git+https://github.com/acme/flows --name team
hmz flow source sync team
hmz flow install @team/review --version v1.2.0
```
