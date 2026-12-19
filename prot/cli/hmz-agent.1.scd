hmz-agent(1)

# NAME

hmz-agent - list, scan and configure named agent aliases, retries and fallbacks

# SYNOPSIS

*hmz agent list* [*--concrete*]

*hmz agent scan*

*hmz agent set* _NAME_ [*--tries* _N_] [*--policy* _POLICY_] [*--timeout* _SECONDS_]
\[*--graph* _GRAPH_]... [*--then* _GRAPH_]... [*--no-then*]

*hmz agent rename* _NAME_ _TO_

*hmz agent rm* _NAME_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *set* accepts
*-t*/*--target* more than once for multi-target writes.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on named agent definitions
(formerly called nous): reusable aliases combining concrete harness/model
specs, retry counts, retry policies, timeouts, and fallback graphs. A malformed
command line is a usage error before any target is contacted.

*list*
	Lists every configured named agent and every discovered concrete agent.

*scan*
	Asks the controller to scan harnesses for concrete models; an unresponsive
	harness does not change the exit status.

*set*
	Creates or updates named agent _NAME_; omitted fields retain their existing
	values. Supports multi-target writes via repeated *-t*/*--target*. A
	_GRAPH_ given once starting with *{*, *[* or *"* is parsed as JSON;
	otherwise entries form a single agent or an ordered list.

*rename*
	Renames named agent _NAME_ to _TO_.

*rm*
	Removes the configured named agent _NAME_.

# OPTIONS

*--concrete*
	*list*: output concrete agents only, one per line.

*--tries* _N_
	*set*: maximum retry count (integer).

*--policy* _POLICY_
	*set*: retry policy name.

*--timeout* _SECONDS_
	*set*: per-attempt timeout in seconds (*0* for no limit).

*--graph* _GRAPH_
	*set*: primary agent graph. Repeatable.

*--then* _GRAPH_
	*set*: fallback agent graph. Repeatable.

*--no-then*
	*set*: clear any fallback graph regardless of *--then*.

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)). *-t*/*--target* is repeatable on *set*.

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
	Target controller cannot be reached.

*130*
	Interrupted.

For *set* with multiple targets, exits with the highest status of any target.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz agent set smart --graph claude/claude-opus-5:high --then codex/gpt-5:high --tries 2
hmz agent list --concrete
hmz agent scan
```
