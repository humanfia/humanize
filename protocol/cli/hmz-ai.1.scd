hmz-ai(1)

# NAME

hmz-ai - talk to Ai-chan, who operates hmz for you

# SYNOPSIS

*hmz ai list*

*hmz ai start* _TASK_ [*--scope* _SCOPE_] [*--epic* _NAME_] [*--nous* _AGENT_]
\[*--preset* _PRESET_] [*--wait*] [*--timeout* _SECONDS_]

*hmz ai say* _ID_ _TEXT_ [*--no-wait*] [*--timeout* _SECONDS_]

*hmz ai rm* _ID_ [*-y*]

*hmz ai rename* _ID_ _TITLE_

*hmz ai wait* _ID_ [*--timeout* _SECONDS_]

*hmz ai stop* _ID_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *start* also takes
*-w*/*--workspace* _DIR_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on conversations with Ai-chan. _ID_
is a positive integer as *list* writes it; an unknown _ID_ is refused with
status 1.

*list*
	Lists every conversation in the controller's order.

*start*
	Creates a conversation with initial task _TASK_. Refused on macOS; on Linux
	it requires *bubblewrap*. Its scope is *--scope*, else *epic* with
	*--epic*, else *workspace* with *-w*/*--workspace*, else *daemon*. Its
	workspace is *-w*/*--workspace*, else the current directory for *workspace*
	and *epic* scopes.

*say*
	Answers the first waiting question of conversation _ID_ with _TEXT_, or
	sends it into Ai-chan's open turn, then waits for her next question unless
	*--no-wait* is given.

*rm*
	Deletes conversation _ID_, asking for confirmation unless *-y*/*--yes* is
	given.

*rename*
	Sets the title of conversation _ID_ to _TITLE_.

*wait*
	Waits until conversation _ID_ reaches a waiting question.

*stop*
	Stops Ai-chan's open turn in conversation _ID_. Refused if she is not
	currently answering.

A wait whose conversation ends in a state other than *stopped* is refused with
status 1. A wait that exceeds *--timeout* exits 3 (target timeout).

# OPTIONS

*--scope* _SCOPE_
	*start*: *daemon*, *workspace* or *epic*.

*--epic* _NAME_
	*start*: epic name for an *epic* scope.

*--nous* _AGENT_
	*start*: agent alias or model Ai-chan uses (see *hmz-agent*(1)); defaults
	to the one used by the previous conversation.

*--preset* _PRESET_
	*start*: *read-only* (default) or *danger-full-access*.

*--wait*
	*start*: wait for Ai-chan's first answer and write it.

*--no-wait*
	*say*: return once the message is accepted.

*--timeout* _SECONDS_
	*start*, *say*, *wait*: seconds to wait for an answer (default 600).

*-t*, *--target* _NAME_, *-w*, *--workspace* _DIR_, *--json*, *-y*, *--yes*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused, or *rm* not confirmed.

*2*
	Usage error.

*3*
	Target controller unreachable or wait timed out.

*130*
	Interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

Ask Ai-chan to tidy this workspace's epics and wait for her answer:

```
hmz ai start "archive the failed epics of last week" --scope workspace --wait
hmz ai list
hmz ai say 1 "proceed with archiving"
hmz ai rm 1 -y
```
