hmz-aside(1)

# NAME

hmz-aside - ask side questions of a session of an epic or chat

# SYNOPSIS

*hmz aside ask* _QUESTION_ [*--to* _SESSION_] [*--aside* _NAME_] [*-w* _DIR_]
\[*--epic* _NAME_ | *--chat* _NAME_]

*hmz aside sessions* *--epic* _NAME_ | *--chat* _NAME_

*hmz aside list* [*-w* _DIR_] [*--epic* _NAME_ | *--chat* _NAME_]

*hmz aside show* _ASIDE_ [*-w* _DIR_] [*--epic* _NAME_ | *--chat* _NAME_]

*hmz aside leave* _ASIDE_ | *--all* [*-w* _DIR_]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on asides: side conversations in
which questions are asked of a session of an epic or a chat without disturbing
it. Giving both *--epic* and *--chat*, and *sessions* with neither or *leave*
with both or neither of _ASIDE_ and *--all*, is refused with status 1 before
the daemon is asked. Without *--epic* or *--chat*, the daemon takes the epic in
view in the workspace.

*ask*
	Asks _QUESTION_ of the session *--to* names, in the side conversation
	*--aside* names, or in a new one. Without *--to*, it asks the session the
	side conversation asks, else with *--chat* the last session the chat
	opened; otherwise it is refused.

*sessions*
	The sessions of the epic or chat, as _AGENT_/_N_.

*list*
	The side conversations open in the workspace about the epic or chat.

*show*
	One side conversation; an unknown _ASIDE_ is refused.

*leave*
	Closes one side conversation, or with *--all* every one of the workspace.

# OPTIONS

*--to* _SESSION_
	*ask*: the session to ask, _AGENT_/_N_ as *sessions* writes it.

*--aside* _NAME_
	*ask*: the side conversation to ask in.

*-w*, *--workspace* _DIR_
	*ask*, *list*, *show*, *leave*: the workspace; the current directory by
	default.

*--epic* _NAME_
	The epic the side questions are about.

*--chat* _NAME_
	The chat the side questions are about.

*--all*
	*leave*: every side conversation of the workspace.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* refused; *2* usage error; *3* the daemon cannot be reached;
*130* interrupted.

# ENVIRONMENT

None.

# FILES

None.

# EXAMPLES

Ask the coder of a chat why it chose its approach:

```
hmz aside ask "why this approach?" --chat fix-login
```
