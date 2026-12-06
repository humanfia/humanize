hmz-nous(1)

# NAME

hmz-nous - list, scan and write nous: models, tries and fallbacks

# SYNOPSIS

*hmz nous list* [*--concrete*]

*hmz nous scan*

*hmz nous set* _NAME_ [*--tries* _N_] [*--policy* _POLICY_] [*--timeout* _SECONDS_]
\[*--graph* _GRAPH_]... [*--then* _GRAPH_]... [*--no-then*]

*hmz nous rename* _NAME_ _TO_

*hmz nous clear* _NAME_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*; *set*
takes *--daemon* more than once.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on nous, the named models with
their tries and fallbacks that the settings hold. A line that cannot be read is
a usage error before anything is written to the daemon.

*list*
	Every nous written and every concrete nous.

*scan*
	Has the daemon scan the harnesses for concrete nous; a harness that does not
	answer does not change the exit status.

*set*
	Writes the nous _NAME_; what the line does not say stays as it was written.
	It writes to more than one daemon (see *hmz*(1)). A _GRAPH_ given once that
	begins with *{*, *[* or *"* is JSON; otherwise the nous given form one nous,
	or two or more, in order or comma-separated, a list of nous.

*rename*
	Renames the nous _NAME_ to _TO_.

*clear*
	Removes what is written of the nous _NAME_.

# OPTIONS

*--concrete*
	*list*: each concrete nous alone, one a line.

*--tries* _N_
	*set*: an integer.

*--policy* _POLICY_
	*set*: the policy.

*--timeout* _SECONDS_
	*set*: a number; *0* is no limit.

*--graph* _GRAPH_
	*set*: the graph. Repeatable.

*--then* _GRAPH_
	*set*: the fallback graph. Repeatable.

*--no-then*
	*set*: write no fallback, whatever *--then* gives.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused; *2* usage error; *3* the daemon cannot be
reached; *130* interrupted. *set* given *--daemon* more than once exits with the
highest status of any daemon.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

```
hmz nous set smart --graph claude/claude-opus-5:high --then codex/gpt-5:high --tries 2
hmz nous list --concrete
```
