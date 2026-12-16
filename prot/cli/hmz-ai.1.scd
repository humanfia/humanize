hmz-ai(1)

# NAME

hmz-ai - talk to Ai-chan, who operates hmz for you

# SYNOPSIS

*hmz ai start* _TASK_ [*--scope* _SCOPE_] [*-w* _PATH_] [*--epic* _NAME_]
\[*--nous* _NOUS_] [*--preset* _PRESET_] [*--wait*] [*--timeout* _SECONDS_]

*hmz ai list*

*hmz ai rename* _ID_ _TITLE_

*hmz ai rm* _ID_ [*-y*]

*hmz ai say* _ID_ _TEXT_ [*--no-wait*] [*--timeout* _SECONDS_]

*hmz ai wait* _ID_ [*--timeout* _SECONDS_]

*hmz ai stop* _ID_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the conversations with Ai-chan.
_ID_ is a whole number, as *list* writes it; an _ID_ of no conversation is
refused with status 1.

*start*
	Start a conversation with the first line _TASK_. Refused on macOS; on
	Linux it requires bubblewrap. Its scope is *--scope*,
	else *epic* with *--epic*, else *workspace* with *--workspace*, else
	*daemon*. Its workspace is *--workspace*, else the current directory for the
	scopes *workspace* and *epic*.

*list*
	Every conversation, in the daemon's order.

*rename*
	Give the conversation the title _TITLE_.

*rm*
	Delete the conversation, asking first.

*say*
	Take the conversation up and answer the first question Ai-chan waits on
	with _TEXT_, or say it into her open turn; then wait for her next question.

*wait*
	Wait until Ai-chan waits on a question.

*stop*
	Stop her open turn. Refused where she is not answering.

A wait whose conversation ended otherwise than *stopped* is refused with status
1. A wait that outlasts *--timeout* ends as a daemon that did not answer in
time.

# OPTIONS

*--scope* _SCOPE_
	*start*: *daemon*, *workspace* or *epic*: what Ai-chan reaches.

*-w*, *--workspace* _PATH_
	*start*: the workspace of a *workspace* or *epic* scope.

*--epic* _NAME_
	*start*: the epic of an *epic* scope.

*--nous* _NOUS_
	*start*: the nous Ai-chan thinks with; by default the one the last
	conversation started with.

*--preset* _PRESET_
	*start*: *read-only* (default) or *danger-full-access*.

*--wait*
	*start*: wait for Ai-chan's answer and write it.

*--no-wait*
	*say*: end once the line is taken.

*--timeout* _SECONDS_
	*start*, *say*, *wait*: seconds to wait for an answer; 600 by default.

*-y*, *--yes*
	*rm*: delete without asking.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* refused, or *rm* not answered yes; *2* usage error; *3* the
daemon cannot be reached, or a wait timed out; *130* interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

Ask Ai-chan to tidy this workspace's epics, and wait for her answer:

```
hmz ai start "archive the failed epics of last week" --scope workspace --wait
```
