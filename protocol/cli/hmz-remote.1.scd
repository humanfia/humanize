hmz-remote(1)

# NAME

hmz-remote - list, add and remove the daemons of other machines

# SYNOPSIS

*hmz remote list*

*hmz remote add* _NAME_ _ROUTE_... [*--replace*]

*hmz remote rm* _NAME_

*hmz remote show* _NAME_ [*--connect*]

*hmz remote ping* _NAME_

*hmz remote runners* [*--running*]

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the remote target registry kept
in this machine's _CONFIG_/settings.toml. *list*, *add*, *rm* and *show*
(without *--connect*) read or write the local registry without contacting any
controller. This machine's own controller is always named *local* with route
*unix:* and no secret, and is never written to the registry.

*list*
	Lists *local*, followed by each remote target in registry order.

*add*
	Registers target _NAME_ with its routes in priority order and, when any
	route is untrusted (*tcp* or *p2p*), its secret. The secret is prompted
	without echo on a terminal or read as the first line of standard input; it
	is never accepted as a CLI argument or echoed to any stream. Refused for a
	duplicate name without *--replace* (*409*), malformed name/route or *local*
	(*400*), missing/invalid secret for an untrusted route (*400*), or
	unwritable registry (*500*). With *--replace* and an empty secret, the
	previously stored secret is preserved.

*rm*
	Removes _NAME_ from the registry. Refused for an unknown name (*404*) or
	*local* (*400*).

*show*
	Shows the target record for _NAME_ (including *local*); with *--connect*,
	also dials the target and reports its reachability and version.

*ping*
	Dials target _NAME_ (including *local*), verifies controller handshake, and
	reports reachability, active route, controller version, and round-trip
	latency in milliseconds. Exits 3 if the target cannot be reached or times
	out.

*runners*
	Lists the detached runners of the controller *-t*/*--target* (*local* by
	default): the workspace, slot, state, flow and task of each. Under *--json*,
	writes one object whose *runners* is an array of objects with *workspace*,
	*slot*, *pid*, *started*, *state*, *kind*, *flow*, *run*, *chat*, *task* and
	*asking*.

The *-t*/*--target* _NAME_ option of the commands that take it selects *local*
when omitted, empty, or *local*, and otherwise resolves _NAME_ from this
registry (refused with *404* if unknown).

# OPTIONS

*--replace*
	*add*: overwrite an existing target under _NAME_.

*--connect*
	*show*: also dial the target and report status and version.

*--running*
	*runners*: list only the runners with an epic, a chat or a command going on.

*-t*, *--target* _NAME_
	*runners*: the controller asked, *local* by default. Taken by every other
	form, and not used there, whatever _NAME_ is: the registry is this machine's.

*--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, or *ping* succeeded.

*1*
	Refused.

*2*
	Usage error.

*3*
	*ping*, *show --connect* or *runners*: target controller cannot be reached
	or timed out.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

_CONFIG_/settings.toml
	The target registry (key *daemons*): read by *list*, *add*, *rm*, *show*,
	*ping*, and *-t*/*--target*; written by *add* and *rm*.

# EXAMPLES

Register *box*, test connectivity, and list its runs:

```
hmz remote add box tcp://box:7443
hmz remote ping box
hmz run list -t box
hmz remote runners -t box --running
```
