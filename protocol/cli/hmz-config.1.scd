hmz-config(1)

# NAME

hmz-config - read and write the settings this controller keeps

# SYNOPSIS

*hmz config get* [_KEY_]

*hmz config set* *details* | *reports* | *harness_sessions* *on*|*true*|*off*|*false*

*hmz config set chat* _AGENT_

*hmz config set prefer* *native*|*flow*

*hmz config set listen* [_SPEC_...]

*hmz config set ice_servers* [_SERVER_...]

*hmz config set backup* _VALUE_

*hmz config set backup.target* _NAME_ [*--url* _URL_] [*--branch* _BRANCH_]
\[*--policy* _POLICY_]... [*--every* _N_] [*--default* | *--no-default*] [*--remove*]

*hmz config set backup.defaults* [_NAME_...]

*hmz config forget* *-w* _PATH_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *get*, *set chat* and
*forget* also take *-w*/*--workspace* _DIR_. Every form of *set*, and *forget*,
accepts *-t*/*--target* more than once for multi-target writes.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the controller's settings.
Malformed values (including invalid JSON) are usage errors before any target
is contacted.

*get*
	Reads settings for workspace *-w* (or the controller's global settings if
	omitted), or the single key _KEY_: one of *workspace*, *flow*, *flows*,
	*chat*, *prefer*, *ai_chan*, *details*, *harness_sessions*, *reports*,
	*backup*, *listen*, *ice_servers*.

*set*
	Updates one setting:
	- *details*, *reports*, *harness_sessions*: boolean toggle.
	- *chat*: default chat agent for workspace *-w*.
	- *prefer*: *native* or *flow*.
	- *listen*: listener specifications (*tcp://...*, *p2p*); a single argument
	  starting with *[* is parsed as JSON, *-* reads JSON from standard input,
	  and no arguments clears the list.
	- *ice_servers*: STUN/TURN server URLs or JSON objects (servers with text
	  *credential* must be passed via standard input).
	- *backup*, *backup.target*, *backup.defaults*: configure backup
	  destinations and defaults.

*forget*
	Removes saved per-workspace settings for *-w* _PATH_.

# OPTIONS

*--url* _URL_, *--branch* _BRANCH_, *--policy* _POLICY_, *--every* _N_, *--default*, *--no-default*, *--remove*
	*set backup.target*: configure or remove a backup destination. *--policy*
	takes *session*, *interval*, *end* or *manual* (repeatable).

*-t*, *--target* _NAME_, *-w*, *--workspace* _DIR_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)). *-t*/*--target* is repeatable on *set* and
	*forget*.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused.

*2*
	Usage error.

*3*
	Target controller unreachable.

*130*
	Interrupted.

When *-t*/*--target* is given more than once, exits with the highest status of
any target.

# ENVIRONMENT

None.

# FILES

_CONFIG_/settings.toml, on the controller's machine
	Configuration file read and updated by the controller.

# EXAMPLES

```
hmz config get backup
hmz config set listen tcp://0.0.0.0:7443 p2p
hmz config set backup.target lab --url git@github.com:me/epics.git --policy end --default
hmz config set reports off -t local -t gpu-box
```
