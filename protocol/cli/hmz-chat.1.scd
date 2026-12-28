hmz-chat(1)

# NAME

hmz-chat - start chats with an agent, send messages, and manage them

# SYNOPSIS

*hmz chat start* _MESSAGE_ [*-a* _AGENT_] [*-e* _ENV_] [*--no-folder*]
\[*--worktree*] [*--permission* _PERMISSION_] [*--prefer* _PREFER_] [*--remember*]
\[*--detach*] [*--events*]

*hmz chat say* _CHAT_ _MESSAGE_ [*--detach*] [*--events*]

*hmz chat list* [*--all*] [*--archived*] [*--search* _TEXT_] [*--limit* _N_] [*--offset* _N_]

*hmz chat show* _CHAT_ [*--trace*]

*hmz chat* *rename* _CHAT_ _TITLE_ | *fork* _CHAT_ | *archive* _CHAT_ | *unarchive* _CHAT_

*hmz chat rm* _CHAT_ [*-y*]

*hmz chat stop* _CHAT_

*hmz chat set* _CHAT_ [*--permission* _PERMISSION_] [*--prefer* _PREFER_]

*hmz chat move* _CHAT_ _ENV_

*hmz chat agent* _CHAT_ _AGENT_

*hmz chat commands* _CHAT_

*hmz chat backup* _CHAT_ [*--to* _TARGET_]...

*hmz chat aside ask* _QUESTION_ [*--to* _SESSION_] [*--aside* _NAME_] [*--epic* _NAME_ | *--chat* _NAME_]

*hmz chat aside sessions* *--epic* _NAME_ | *--chat* _NAME_

*hmz chat aside list* [*--epic* _NAME_ | *--chat* _NAME_]

*hmz chat aside show* _ASIDE_ [*--epic* _NAME_ | *--chat* _NAME_]

*hmz chat aside leave* _ASIDE_ | *--all*

*hmz chat harness list* [*--limit* _N_] [*--offset* _N_]

*hmz chat harness show* _HARNESS_ _SESSION_ [*--trace*]

*hmz chat harness adopt* _HARNESS_ _SESSION_ [*-a* _AGENT_]

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*; *start*, *list*, and
the forms of *aside* and *harness* but *aside sessions* also take
*-w*/*--workspace* _DIR_.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on chats (conversations with one
agent in a workspace) and side conversations (*aside*). Every command operates
through the controller *-t*/*--target* names (*local* by default).

*start*, *say*
	*start* begins a chat with _MESSAGE_ as its first turn; without *-a* it
	uses the workspace's remembered agent, and is refused where none is set.
	*say* sends _MESSAGE_ as the next turn. Unless *--detach* is given, each
	follows the turn until complete, writing the answer to standard output and
	progress to standard error. Under *--json* each writes
	*protocol/cli/schemas/chat-turn.schema.json*. On *SIGINT*, *SIGTERM* or
	*SIGHUP* each detaches, leaving the chat running, and exits 128 plus the
	signal number.

*list*, *show*, *rename*, *fork*, *archive*, *unarchive*, *rm*, *stop*, *set*, *move*, *agent*, *commands*, *backup*
	List, inspect, rename, fork, archive/unarchive, delete (confirming unless
	*-y*), stop an open turn, change permission/preference, move to another
	environment, switch model, inspect command catalogue, or queue backups.

*aside*
	Side conversations that ask questions of a session of a chat or epic
	without disturbing it: *ask* a question, list *sessions*, *list* open
	asides, *show* one aside, or *leave* one or *--all* asides. Giving both
	*--epic* and *--chat*, *sessions* with neither, or *leave* with both or
	neither of _ASIDE_ and *--all* is refused with status 1.

*harness list*, *harness show*, *harness adopt*
	List, inspect, or adopt native harness sessions of the workspace as a new
	*hmz* chat without modifying the original session.

# OPTIONS

*-a*, *--agent* _AGENT_
	*start*: agent to talk to. *harness adopt*: model of the session's harness.

*-e*, *--env* _ENV_
	*start*: environment the agent works in (workspace folder by default).

*--no-folder*, *--worktree*
	*start*: start in a folderless scratch workspace, or a new git worktree.
	Mutually exclusive.

*--permission* _PERMISSION_
	*start*, *set*: *read-only*, *workspace-write* (default) or
	*danger-full-access*.

*--prefer* _PREFER_
	*start*, *set*: *native* or *flow*.

*--remember*, *--detach*, *--events*
	*start*, *say*: remember agent; return without following; stream NDJSON
	turn records followed by the turn document.

*--all*, *--archived*, *--search* _TEXT_, *--limit* _N_, *--offset* _N_, *--trace*
	Listing and inspection options.

*--to* _TARGET_
	*backup*: backup target (repeatable). *aside ask*: session _AGENT_/_N_.

*--aside* _NAME_, *--epic* _NAME_, *--chat* _NAME_
	*aside*: select the side conversation and target epic or chat.

*-t*, *--target* _NAME_, *-w*, *--workspace* _DIR_, *--json*, *-y*, *--yes*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done, or turn completed without failing.

*1*
	Refused, turn failed, or *rm* not confirmed.

*2*
	Usage error.

*3*
	Target controller unreachable, timed out, or disconnected.

*129*, *130*, *143*
	Interrupted by *SIGHUP*, *SIGINT* or *SIGTERM*.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The Unix socket of this machine's controller.

# EXAMPLES

```
hmz chat start -a claude/claude-haiku-4-5 "What does charge() do?"
id=$(hmz chat start --json -a codex/gpt-5.2:high "Fix the failing test" | jq -r .chat)
hmz chat say --events "$id" "Now run the linter"
hmz chat aside ask "why this approach?" --chat "$id"
hmz chat rm --yes "$id"
```
