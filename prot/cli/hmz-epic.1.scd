hmz-epic(1)

# NAME

hmz-epic - start, follow and steer an epic held by this daemon

# SYNOPSIS

*hmz epic start* _FLOW_ [_TASK_] [*-a* _ROLE_=_SPEC_]... [*-e* _ROLE_=_SPEC_]...
\[*-p* _KEY_=_VALUE_]... [*--resume*] [*--resume-from* _EPIC_] [*--backup* _NAME_]...
\[*--no-backup*] [*--profile-flow*] [*--profile-environment*] [*--remember*]
\[*--scratch*] [*--away*] [*--follow*]

*hmz epic attach* [*--no-replay*]

*hmz epic say* _TEXT_ [*--to* _WHO_]

*hmz epic answer* [_TEXT_] [*-q* _ID_] [*--value* _JSON_]

*hmz epic face* _QUESTION_

*hmz epic stop* [*--force*]

*hmz epic quit*

*hmz epic board* [_KEY_ [_VALUE_]] [*--remove*]

*hmz epic claim* [_ROLE_...] [*--take*] [*--no-replay*]

*hmz epic release* _ROLE_

*hmz epic afk* [_ROLE_] [*--back*]

*hmz epic status*

Every form also takes *-w* _DIR_, *--slot* _SLOT_, *--json*, *--daemon* _NAME_
and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the host *-w* and *--slot* name.
Every command but *status* attaches to the host as one more interface and lets
go of it before it exits; only *start* starts a host, and every other command
is refused where the daemon holds none. Refusals of the daemon or host are
written in the words they were refused with.

*start*
	Starts an epic of _FLOW_ with _TASK_, what no option gives left to the
	daemon's defaults, writes a line naming the epic, its workspace and slot,
	and exits; with *--follow* it then follows as *attach*. *-a*, *-e* and *-p*
	are read as *hmz exec*(1) reads them.

*attach*
	Writes each message of the host as it comes, the history kept first. Under
	*--json* each message is one JSON line on standard output, unchanged and in
	order. Exits 0 where no epic is going once the history is written; else
	once the epic ends, 1 where it ended *failed*, *crashed* or *refused*, or the
	host or the connection went first. Exiting never stops the epic.

*say*
	Says _TEXT_ to the epic: to *--to*, else as the answer of a question that
	listens for any line, else to the first agent with a turn open.

*answer*
	Answers the question *-q* names, or the one waiting (refused, code *409*,
	where none or several wait), with _TEXT_ and/or *--value*. An answer that
	does not fit is refused and the question stays waiting.

*face*
	Writes the HTML face of a waiting question to standard output exactly, with
	no line feed added; refused (*404*) where the question is not waiting or has
	no face.

*stop*, *quit*
	Stop, or force, the epic; close the host, keeping the epic's record.

*board*
	Set (_KEY_ _VALUE_), remove (*--remove*) or read the lines of the epic's
	board.

*claim*, *release*
	Claim roles for this command and follow as *attach*; each non-empty line of
	standard input answers the oldest waiting question of a claimed role. The
	claims end with the command. *release* leaves the role claimed by no one.

*afk*
	Set a role, or every role, away until set back; an away role's questions
	are answered with nothing.

*status*
	The host's state, flow, epic and task, then each waiting question.

# OPTIONS

*-a*, *--agents* _ROLE_=_SPEC_
	*start*: what an agent role runs. Repeatable.

*-e*, *--envs* _ROLE_=_SPEC_
	*start*: where an environment role is. Repeatable.

*-p*, *--params* _KEY_=_VALUE_
	*start*: a flow param or *budget.* limit. Repeatable.

*--resume*
	*start*: resume the flow's last epic in the workspace.

*--resume-from* _EPIC_
	*start*: resume _EPIC_; wins over *--resume*.

*--backup* _NAME_
	*start*: a backup target in place of the defaults. Repeatable.

*--no-backup*
	*start*: back up to no target.

*--profile-flow*, *--profile-environment*
	*start*: profile as *hmz exec*(1) does.

*--remember*
	*start*: have the workspace remember the roles, params and budget.

*--scratch*
	*start*: start in a new folderless workspace.

*--away*
	*start*: set every role away first.

*--follow*
	*start*: follow the epic once started.

*--no-replay*
	*attach*, *claim*: without the history kept.

*--to* _WHO_
	*say*: an agent, a session _AGENT_/_N_, or *outworlder:*_ROLE_.

*-q*, *--question* _ID_
	*answer*: the question.

*--value* _JSON_
	*answer*: the answer as a JSON value of the question's schema.

*--force*
	*stop*: force the epic.

*--remove*
	*board*: remove the line _KEY_.

*--take*
	*claim*: take the roles from another interface.

*--back*
	*afk*: set back rather than away.

*-w*, *--workspace* _DIR_
	The host's workspace.

*--slot* _SLOT_
	The host's slot; *""* by default; *exec:* starts a new host.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; of a command that follows, the epic ended neither *failed*, *crashed*
nor *refused*, or none was going; *1* the daemon or host refused, or the
followed epic failed or its host or connection went; *2* usage error; *3* the
daemon cannot be reached; *130* interrupted, the epic going on.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

```
hmz epic start ralph_loop "fix the flaky test" -a coder=claude/claude-opus-5:high -p budget.cost=5 --follow
hmz epic answer -q 2 yes
hmz epic stop --force
```
