hmz-hosts(1)

# NAME

hmz-hosts - list and close the hosts this daemon holds epics and chats in

# SYNOPSIS

*hmz hosts list* [*--running*]

*hmz hosts open* [*-w* _DIR_] [*--slot* _SLOT_]

*hmz hosts detach* [*-w* _DIR_] [*--slot* _SLOT_]

*hmz hosts stop* [*-w* _DIR_] [*--slot* _SLOT_]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the hosts the daemon holds
epics and chats in. *open*, *detach* and *stop* name a host by the workspace
*-w* and the slot *--slot*. No command attaches to a host.

*list*
	Every host, in the order they started: workspace, slot, state, flow and
	task. A host with no epic or chat going is *idle*.

*open*
	Starts the host where none is, attaching nothing, and writes its process id,
	workspace and slot.

*detach*
	Lets every attached interface go, releasing the roles they claimed and
	leaving every epic and chat running, and writes how many it let go.

*stop*
	Closes the host, stopping first an epic or chat it runs.

# OPTIONS

*--running*
	*list*: only hosts with an epic or chat *running* or *stopping*.

*-w*, *--workspace* _DIR_
	The host's workspace.

*--slot* _SLOT_
	The host's slot; *""* by default. *open*: *exec:* or *chat:* alone makes a
	new slot of that kind.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused; *2* usage error; *3* the daemon cannot be
reached; *130* interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

_MDIR_/daemon.sock
	The socket of this machine's daemon.

# EXAMPLES

```
hmz hosts list --running
hmz hosts stop -w ~/project --slot exec:2
```
