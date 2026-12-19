hmz-chat(1)

# NAME

hmz-chat - start chats with an agent, send messages, and manage them

# SYNOPSIS

*hmz chat start* _MESSAGE_ [*-a* _AGENT_] [*-e* _ENV_] [*-w* _DIR_] [*--no-folder*]
\[*--worktree*] [*--permission* _PERMISSION_] [*--prefer* _PREFER_] [*--remember*]
\[*--detach*] [*--events*]

*hmz chat say* _CHAT_ _MESSAGE_ [*--detach*] [*--events*]

*hmz chat list* [*-w* _DIR_] [*--all*] [*--archived*] [*-q* _TEXT_] [*--limit* _N_] [*--offset* _N_]

*hmz chat show* _CHAT_ [*--trace*]

*hmz chat* *rename* _CHAT_ _TITLE_ | *fork* _CHAT_ | *archive* _CHAT_ | *unarchive* _CHAT_

*hmz chat rm* _CHAT_ [*-y*]

*hmz chat stop* _CHAT_

*hmz chat set* _CHAT_ [*--permission* _PERMISSION_] [*--prefer* _PREFER_]

*hmz chat move* _CHAT_ _ENV_

*hmz chat agent* _CHAT_ _AGENT_

*hmz chat commands* _CHAT_

*hmz chat backup* _CHAT_ [*--to* _TARGET_]...

*hmz chat harness list* [*-w* _DIR_] [*--limit* _N_] [*--offset* _N_]

*hmz chat harness show* _HARNESS_ _SESSION_ [*-w* _DIR_] [*--trace*]

*hmz chat harness adopt* _HARNESS_ _SESSION_ [*-w* _DIR_] [*-a* _AGENT_]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on chats, conversations with one
agent in a workspace. Every command has the daemon do what it does; *say*,
*stop*, *set* and *commands* first carry on a chat no host holds.

*start*, *say*
	*start* starts a chat with _MESSAGE_ as its first message; without *-a* it
	uses the agent the workspace remembers, and is refused where none is. *say*
	says _MESSAGE_ to the chat as its next line; a blank message is refused.
	Unless *--detach* is given, each follows the chat until the turn is done,
	the chat ended or its host went, writing the answer to standard output and
	the turn to standard error, and then ends a host it started. Neither stops
	a turn. Under *--json* each writes the document
	*prot/cli/schemas/chat-turn.schema.json*; a failed turn exits 1 with the
	error document beside *chat*, *workspace* and *slot*. On *SIGINT*,
	*SIGTERM* or *SIGHUP* each leaves the chat to its host and exits 128 plus
	the signal number.

*list*, *show*
	The chats of the workspace, newest first, one line each; one chat's fields.

*rename*, *archive*, *unarchive*, *agent*
	Change the chat and write its line. *agent* carries it on with another
	model of the same harness and account.

*fork*
	Make a new chat that goes on from the chat's turns, and write its id.

*rm*
	Delete the chat and its harness sessions, asking first.

*stop*
	Stop the chat's open turn.

*set*
	Set the permission (from the next turn) and preference of the chat.

*move*
	Move the chat to _ENV_, and write the env it works in. A chat no host holds
	is carried on there with nothing said: what holds its assistant there is
	decided, and the move kept, once something is said in it.

*commands*
	The chat's catalogue of commands.

*backup*
	Queue a backup of the chat to each *--to*, else the targets it was started
	with, and write each target queued for, without waiting.

*harness list*, *harness show*, *harness adopt*
	The harness sessions of the workspace, last written first; one session;
	adopt a session as a new chat, leaving the session as it is, and write the
	new chat's id.

# OPTIONS

*-a*, *--agent* _AGENT_
	*start*: the agent to talk to. *harness adopt*: a model of the session's
	harness to go on with.

*-e*, *--env* _ENV_
	*start*: the env the agent works in; the folder itself by default.

*-w*, *--workspace* _DIR_
	The workspace the command is about.

*--no-folder*
	*start*: start in a folderless workspace made for the chat alone. Refused
	with *--worktree*.

*--worktree*
	*start*: start in a new git worktree of the folder.

*--permission* _PERMISSION_
	*start*, *set*: *read-only*, *workspace-write* (default) or
	*danger-full-access*.

*--prefer* _PREFER_
	*start*, *set*: *native* or *flow*: what a *$*_NAME_ line runs where both a
	harness skill and a flow have that name.

*--remember*
	*start*: have the workspace remember the agent for the next chat.

*--detach*
	*start*, *say*: return once the line is said, following no host; without
	*--json*, write the chat's id.

*--events*
	*start*, *say*: write each history record of the turn to standard output as
	a JSON line as it arrives, then the turn document as the last line;
	otherwise as *--json*.

*--all*
	*list*: the chats of every workspace.

*--archived*
	*list*: the archived chats in place of the others.

*-q*, *--search* _TEXT_
	*list*: only chats whose title, first message or id contains _TEXT_.

*--limit* _N_
	*list*, *harness list*: the most listed, up to 200.

*--offset* _N_
	*list*, *harness list*: the number skipped.

*--trace*
	*show*, *harness show*: also what was said and done, from the logs.

*-y*, *--yes*
	*rm*: delete without asking.

*--to* _TARGET_
	*backup*: a backup target. Repeatable.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done; of *start* and *say*, the turn is done or the chat ended without
	failing.

*1*
	The daemon or the command refused, or *rm* was not answered yes; of
	*start* and *say*, the turn failed.

*2*
	Usage error.

*3*
	The daemon cannot be reached, did not answer in time, or went away.

*129*, *130*, *143*
	*start* or *say* ended by *SIGHUP*, *SIGINT* or *SIGTERM*; the chat goes on.
	130 also for any other command interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

```
hmz chat start -a claude/claude-haiku-4-5 "What does charge() do?"
id=$(hmz chat start --json -a codex/gpt-5.2:high "Fix the failing test" | jq -r .chat)
hmz chat say --events "$id" "Now run the linter"
hmz chat rm --yes "$id"
hmz chat harness adopt claude 7c1d0f5e
```
