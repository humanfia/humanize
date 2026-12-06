hmz-settings(1)

# NAME

hmz-settings - read and write the settings this daemon keeps

# SYNOPSIS

*hmz settings get* [_KEY_] [*-w* _PATH_]

*hmz settings set* *details* | *reports* | *harness_sessions* *on*|*true*|*off*|*false*

*hmz settings set chat* _AGENT_ [*-w* _PATH_]

*hmz settings set prefer* *native*|*flow*

*hmz settings set listen* [_SPEC_...]

*hmz settings set ice_servers* [_SERVER_...]

*hmz settings set backup* _VALUE_

*hmz settings set backup.target* _NAME_ [*--url* _URL_] [*--branch* _BRANCH_]
\[*--policy* _POLICY_]... [*--every* _N_] [*--default* | *--no-default*] [*--remove*]

*hmz settings set backup.defaults* [_NAME_...]

*hmz settings forget* *-w* _PATH_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*; every form
of *set*, and *forget*, takes *--daemon* more than once.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the daemon's settings. A line
that cannot be read, a value to be read as JSON that is not JSON among them, is
a usage error before anything is written to the daemon. No command sets *clis*.

*get*
	The settings, of the workspace *-w* where given (else the daemon's own, its
	*workspace* the home folder), or the one setting _KEY_: one of *workspace*,
	*flow*, *flows*, *chat*, *prefer*, *ai_chan*, *details*, *harness_sessions*,
	*reports*, *backup*, *listen*, *ice_servers*.

*set*
	A group with one command per setting it writes. *details*, *reports* and
	*harness_sessions* take a boolean. *chat* sets the workspace's chat agent.
	*listen* sets the listener specs; *ice_servers* the STUN and TURN servers of
	a *p2p* listener, each text (as *{"urls": ...}*) or a JSON object, a server
	with a text *credential* read from standard input alone. For both, one
	argument beginning *[* is a JSON list, *-* reads the JSON list from standard
	input, and none is the empty list. *backup* sets the whole backup setting
	from JSON, *-* from standard input. *backup.target* changes or adds (branch
	*main*, no policy, *every* 30) one target, or with *--remove* removes it and
	its name from the defaults, keeping every other target as read.
	*backup.defaults* sets the default targets, in order.

*forget*
	Forgets the settings kept for the workspace.

# OPTIONS

*-w*, *--workspace* _PATH_
	*get*, *set chat*: the workspace. *forget*: the workspace; required.

*--url* _URL_
	*set backup.target*: the target's URL.

*--branch* _BRANCH_
	*set backup.target*: the target's branch.

*--policy* _POLICY_
	*set backup.target*: *session*, *interval*, *end* or *manual* (none).
	Repeatable; given at all, sets the policies.

*--every* _N_
	*set backup.target*: an integer interval.

*--default*
	*set backup.target*: add the name to the defaults.

*--no-default*
	*set backup.target*: remove the name from the defaults; wins over
	*--default*.

*--remove*
	*set backup.target*: remove the target; refused where there is none.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused; *2* usage error; *3* the daemon cannot be
reached; *130* interrupted. Given *--daemon* more than once, the highest status
of any daemon.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz settings get backup
hmz settings set listen tcp://0.0.0.0:7443 p2p
hmz settings set backup.target lab --url git@github.com:me/epics.git --policy end --default
```
