coganchor(1)

# NAME

coganchor - run agents beside their work and serve that work from the machine it lands on

# SYNOPSIS

*coganchor* [*--no-ssh-reuse*] *cog* *--control* stdio [_option_...] [*--*] _program_ [_arg_...]

*coganchor* [*--no-ssh-reuse*] *anchor* *--control* stdio|tcp:[_host_:]_port_ [*--export* _virtual_[:_real_]]... [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *anchor* *--listen* unix:_path_ *--record* _path_ [*--idle* _seconds_] [*--export* _virtual_[:_real_]]... [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *attach* *anchor* [*--idle* _seconds_] [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *controller* *--socket* _path_ *--record* _path_ [*--idle* _seconds_] [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *host* *--socket* _path_ *--record* _path_ [*--stop-wait* _seconds_] [*--log-level* _level_] [*--*] _program_ [_arg_...]

*coganchor* *--version*

*coganchor* [_mode_] *-h*|*--help*

# DESCRIPTION

*coganchor* has exactly the modes *cog*, *anchor*, *attach*, *controller*,
*host* and *internal*. No mode, or an unknown one, is a usage error. The help
lists *cog*, *anchor*, *controller*, *attach* and *host*. *internal* is reserved for *coganchor*
starting itself and is not an interface.

*controller*
	The one process other programs of the user speak to. It serves the
	JSON-RPC methods of _openrpc.json_ on the Unix-domain socket *--socket*
	names and starts every cog and anchor itself. Before it binds the socket
	it reads one line from standard input, the JSON object
	{"ice_servers": [_server_, ...]}, each _server_ a STUN or TURN URL
	(RFC 7064, RFC 7065) or {urls, username?, credential?}, then closes
	standard input. Once listening it writes *listening* _pid_ and a line feed
	to standard output and the starting process exits 0, the controller
	running on in a session of its own with no controlling terminal and
	_/dev/null_ as standard input. It exits 0 after *--idle* seconds with no
	session and no node, and on SIGTERM or SIGINT; it ignores SIGHUP.

*anchor*
	A node serving the files, commands and TCP connections of the machine it
	runs on, under its exports. Every path a request names is resolved
	through the exports, longest virtual path first; a path outside every
	export is refused with EACCES. An export bounds only the paths a request
	names: an anchor runs any command it is asked to. Under *--control
	stdio* it serves one control channel on standard input and output and
	exits 0 when that ends. Under *--control tcp:*... it first reads one line
	{"secret": _text_} from standard input, then closes it, serves each
	accepted TCP connection as a control channel inside TLS 1.3 PSK under
	that secret, writes *hmz internal anchor serve listening* _host_ _port_
	to standard error once bound, and runs until interrupted. Under
	*--listen unix:*_path_ it is the user's shared anchor of the machine,
	held apart from the calling process as *controller* is: while another
	process holds _record_*.lock* it writes *hmz:* _record_ *is held by pid*
	_pid_ and exits 1; otherwise it writes its record, binds _path_, points
	its standard output and standard error at its log (see FILES), writes
	*listening* _pid_ and a line feed to standard output, and the starting
	process exits 0, the anchor running on in a session of its own. It
	serves each connection to _path_ from a process of the same user as a
	control channel, and closes any other. Each control channel, under any
	*--control* or *--listen*, has its own exports, edges, commands and
	tunnels, which end with it and with no other channel. Under *--listen*,
	once no channel has been open for *--idle* seconds, or on SIGUSR1, it
	stops listening: it removes _path_, releases its lock, serves the
	channels already open to their end, and then exits 0. On SIGTERM or
	SIGINT it ends every channel and exits 0; it ignores SIGHUP. The control
	channel is _control.openrpc.json_; the wire between nodes is
	_node.proto_.

*attach anchor*
	Run on a machine, by the controller down that machine's road: makes
	standard input and output a control channel to the user's shared anchor
	of the machine, the one listening on _anchor.sock_ in the machine
	directory (see FILES). Where the anchor listening there runs a build
	whose *digest* (in its record) is not this program's, it sends that
	anchor SIGUSR1 and starts one of its own build in its place; where none
	listens, it starts one, as *coganchor anchor --listen*
	*unix:*_machine_*/anchor.sock* *--record* _machine_*/anchor.json* *--idle*
	_seconds_, losing quietly to another *attach* starting one at the same
	moment and using that one. Only ENOENT or ECONNREFUSED on connecting is
	taken for none listening; any other error, and a lock held by an anchor
	not listening, is waited out. It then carries bytes unread between its standard input and output and
	the connection, ends the connection's writing half at the end of its
	standard input, and exits 0 once the anchor ends the channel. A build's
	*digest* is _digest_ where the program runs as *coganchor-*_digest_ (16
	lowercase hex digits, as the controller ships it), and otherwise the
	first 16 hex digits of the SHA-256 of its path, a NUL, its size in
	decimal, a NUL, and its modification time as _seconds_*.*_nanoseconds_.
	It exits 1 where no anchor comes to listen within 30 seconds or one
	cannot be started.

*cog*
	A node beside an agent on the harness machine: it runs _program_ once,
	when its control channel calls *turn.start*, with its work landing on the
	target *--target* names. Paths the agent names inside the workspace are
	answered from the target through a mirror directory; paths outside it,
	*--local-path* paths and the harness's own state are answered locally.
	Every program the agent starts runs on the target in the counterpart of
	its working directory, except the harness itself, the programs of its
	package and its interpreter, and each *--local-exec*; it behaves as a
	local child (descriptors, exit status, SIGINT, SIGTERM, SIGQUIT, SIGHUP).
	The mirror shows the target's names, contents, sizes, modes and
	modification times; a creation, removal, rename, link or mode change
	takes effect on the target before the call returns, with the target's
	errno; a modified file reaches the target before any command runs there
	and when the turn ends; a change made on the target by anything else is
	visible no later than the end of the next command the turn runs there.
	Losing the target fails only the work that needs the target. Ownership,
	devices, extended attributes and directory times MAY be left uncarried.
	A mirrored session needs a harness machine running Linux on x86-64 or
	aarch64, and fails before the agent runs with *a mirrored session needs
	Linux on x86-64 or aarch64* otherwise. A cog writes only JSON-RPC lines
	to standard output and exits 0 when its control channel ends, leaving no
	program it started running.

*host*
	Runs _program_ as a worker apart from the calling process, in a session
	of its own, so that it outlives it. The worker gets _/dev/null_ as
	descriptor 0, the host's descriptors 1 and 2, and as descriptor 3 one end
	of a Unix-domain stream socket pair. For each connection accepted on the
	host socket, the host sends the byte *c* on that pair carrying the
	connection's descriptor as SCM_RIGHTS, and never reads or writes the
	connection itself. Once the socket is bound and the worker started it
	writes *listening* _pid_ and a line feed to standard output and the
	starting process exits 0. On SIGTERM it sends SIGTERM to the worker's
	process group, then SIGKILL after *--stop-wait* seconds; it ignores SIGHUP
	and SIGINT. When the worker ends, the host removes its socket and, where
	the worker's status is not 0, runs _program_ _arg_... once more with
	*--settle=*_status_ appended and no descriptor 3, killed after 60 seconds;
	it then exits with the worker's status.

Every failure that ends a mode with status 1 writes *hmz:* _reason_ and a line
feed to standard error. Log lines go to standard error as _YYYY-MM-DD
HH:MM:SS,mmm_ *hmz* _LEVEL_ _message_. A secret is never read from a command
line or an environment variable, only from standard input or a control
channel.

# OPTIONS

*--version*
	Write *coganchor* _version_ and a line feed to standard output, _version_
	the hmz version it was built with, and exit 0.

*--no-ssh-reuse*
	Before or after the mode: every *ssh* command *coganchor* runs opens a
	connection of its own instead of sharing one.

*--log-level* _level_
	One of *debug*, *info*, *warning*, *error*. Default *info* for
	*controller*, *warning* otherwise.

## controller and host

*--socket* _path_
	The Unix-domain stream socket to serve, created with mode 0600 in place of
	whatever is there. Its directory MUST be owned by the user and writable by
	no other user. A connection from another user id is closed.

*--record* _path_
	The record file; see FILES. While another process holds _path_*.lock*,
	the mode writes *hmz:* _path_ *is held by pid* _pid_ and exits 1 without
	touching the socket.

*--idle* _seconds_
	(*controller*) Positive number; default 600.

*--stop-wait* _seconds_
	(*host*) Non-negative number; default 20.

## anchor

*--control* stdio|tcp:[_host_:]_port_
	Exactly one of *--control* and *--listen* is required. _host_ defaults
	to 127.0.0.1; _port_ 0 picks a free port.

*--listen* unix:_path_
	_path_ absolute; it MUST be in an existing directory owned by the user
	and writable by no other user, and is created with mode 0600 in place of
	whatever is there. The anchor removes it as it stops listening only
	while it is still the socket it bound. Requires *--record*.

*--record* _path_
	(*--listen*) The record file; see FILES. While another process holds
	_path_*.lock*, the mode writes *hmz:* _path_ *is held by pid* _pid_ and
	exits 1 without touching the socket.

*--idle* _seconds_
	(*--listen*) Positive number; default 600.

*--export* _virtual_[:_real_]
	Repeatable; split at the first *:*, _real_ defaulting to _virtual_. An
	anchor given exports serves those alone and refuses exports from its
	control channel; one given none serves what the channel configures.

## attach anchor

*--idle* _seconds_
	Positive number; default 600. The *--idle* of an anchor it starts.

## cog

The options of *cog* are also the keys of the *cog* parameter of the
controller's *turns.start*.

*--control* stdio
	Required.

*--target* _target_
	Where the work lands; a target spelling. Default *local*. One of
	*local*[:_dir_], *ssh://*[_user_@]_host_[:_port_][?_keyword_=_value_&...],
	*docker://*_container_[?_options_][@_endpoint_], *apple-container://*_container_,
	*slurm://*_jobid_[?python=_path_], *tcp://*_host_:_port_, or
	*exec://*_name_[?argv=_word_&...][&cache=_dir_][&mirrors=_dir_][&quote=1][&owned=1]:
	the machine _name_ names, reached by running the *argv* words here ahead of
	each command (as one shell-quoted *exec* string under *quote=1*), coganchor
	kept in *cache* (absolute; default *${XDG_CACHE_HOME:-$HOME/.cache}/hmz* there),
	mirrors in *mirrors*, both refused unless the far user's alone under
	*owned=1*; with no *argv*, each command runs here as it is. Values are
	URL-quoted; *cache* and *mirrors* may not hold *$*, *`*, *"* or *\\*.

*--harness* local|same|_target_
	Where the harness runs; *same* is the target. Default *local*.

*--workspace* _path_
	The workspace as the target names it. Default the working directory.

*--remote-path* _path_
	The directory standing in for the target's copy of the workspace.

*--shadow* _path_
	The mirror directory. Default the workspace. Refused, unless *--force*,
	where it holds files and was never a mirror, or was the mirror of another
	target; refused with *hmz: cannot keep the local copy of the work at*
	_path_*:* _why_ where it is not a directory or cannot be made.

*--local-path* _path_
	Repeatable. A path answered by the harness machine.

*--local-exec* _path_
	Repeatable. A program run on the harness machine.

*--redirect* _from_*=*_to_
	Repeatable; both absolute. Answer _from_ with _to_.

*--chdir* _path_
	Where the agent starts, as the target names it. Default the workspace.

*--private* _name_
	Repeatable. A variable not passed to commands run on the target.

*--net* local|remote
	Where the agent's own TCP connections leave from. Under *remote*, a
	connection to anything but a loopback, link-local or unspecified address
	or a *--net-allow* destination leaves from the target. Default *local*.

*--net-allow* _host_[:_port_]
	Repeatable. A destination left from the harness machine under *--net
	remote*.

*--force*
	Use the mirror directory even where it would be refused.

*--native*
	Run the program found on the target's login PATH instead of the harness
	machine's; requires *--harness local*. Credential files carried to the
	target live in a mode 0700 directory of the turn removed when it exits.
	On an edge whose server side the cog is, S3 serves each *--project*
	directory in the order given, then *--tell*, as bucket *e*_index_.

*--hush* _name_
	Repeatable, under *--native*; no *=*. A file of the program's home not
	carried to the target.

*--project* _name_*=*_dir_
	Repeatable, under *--native*; _dir_ absolute. A project directory kept for
	the program.

*--bring* _name_*/*_path_*=*_dir_
	Repeatable, under *--native*. A file brought back from the target;
	_path_ relative without *..*, _dir_ absolute.

*--tell* _dir_
	Under *--native*; absolute. Where the target's program is told its state
	is kept.

*--home* _json_
	The program's virtual config home: an object with exactly the string keys
	*variable*, *default*, *lodges*, *secures*, *flag*, *keeps*, the
	string-list keys *rewrites*, *private*, *made*, *kept*, the pair-list keys
	*outside*, *skills*, *merges* and the triple-list key *records*; the
	first seven are required.

*--installs* _line_
	Under *--native*: the shell line installing what the program needs on the
	target.

*--fence* _json_
	The fence the agent is held to: the *Fence* schema of _openrpc.json_. A
	fence that is not open needs *drawn* rules and *--harness local*, and
	*online* true under *--net remote*.

*--path* _dir_
	Repeatable; absolute, without *:*. A directory put first on the agent's
	*PATH*, in the order given, on the machine the agent runs on: the
	harness's, or under *--native* the target's, ahead of the *PATH* a
	command run there is given. Under *--native* a fenced program may also
	write it.

# EXIT STATUS

*0*
	*--version* or a help was written; *cog* or *anchor* served until its
	control channel ended or it was interrupted; *controller*, *host* or
	*anchor --listen* is listening apart from its starter, or *controller* or
	*anchor --listen* stopped; *attach anchor* carried its channel to its
	end.

*1*
	A connection, protocol, operating-system or value error; the record is
	held by another process; the first line of standard input is not the
	object the mode reads.

*2*
	A usage error, its reason written to standard error.

*130*
	*cog* was interrupted from the keyboard.

_status_
	*host*: the worker's exit status, or 128 plus the number of the signal
	that ended it.

# ENVIRONMENT

No option and no secret is read from an environment variable. The variables
*coganchor* reads and sets are those of _effects.yaml_.

# FILES

_record_
	A JSON object of mode 0600, replaced atomically. *controller*: exactly
	*pid* (integer), *started* (Unix time), *socket* (absolute path),
	*version* ("coganchor _version_") and *protocol* (the controller protocol).
	*host*: exactly *pid*, *worker* (the worker's or settle run's pid, or
	null), *started*, *socket*, *state* (*running*, *settling* or *ended*) and
	*status* (the worker's status, or null while it runs). Neither mode
	removes it. JSON Schemas: _schemas/controller-record.schema.json_,
	_schemas/host-record.schema.json_.

_record_*.lock*
	Held with an exclusive flock(2) while the mode runs; *anchor --listen*
	releases it once it stops listening. A reader takes the controller, host
	or anchor as running exactly while a shared flock on it cannot be granted.

_record_ of *anchor --listen*
	As the controller's, exactly *pid*, *started*, *socket*, *version*,
	*protocol* (the node protocol) and *digest* (the *digest* of its build,
	as under *attach anchor*). It does not remove it. JSON Schema:
	_schemas/anchor-record.schema.json_.

_record_ with its extension replaced by *.log*
	The log of *anchor --listen*, mode 0600, appended to.

_machine_*/anchor.sock*, _machine_*/anchor.json*, _machine_*/anchor.json.lock*, _machine_*/anchor.log*
	The socket, record, lock and log of the user's shared anchor of the
	machine, as *attach anchor* starts it. _machine_ is the machine
	directory: *$XDG_RUNTIME_DIR/hmz* where *XDG_RUNTIME_DIR* names an
	absolute directory of the user's, otherwise *hmz-*_uid_ in the temporary
	directory (the first of *TMPDIR*, *TEMP*, *TMP*, _/tmp_, _/var/tmp_,
	_/usr/tmp_ the user can write in), made with mode 0700.

The socket, the record and the lock have their modification time renewed at
least every 3600 seconds while the mode runs. The socket is removed on exit,
and by *anchor --listen* as it stops listening.

# EXAMPLES

Start a controller and wait for it to listen:

```
echo '{"ice_servers": []}' | coganchor controller \\
    --socket "$XDG_RUNTIME_DIR/hmz/coganchor.sock" \\
    --record "$XDG_STATE_HOME/hmz/coganchor.json"
```

Reach this user's shared anchor of a machine over ssh, as the controller does:

```
ssh box '"$HOME/.cache/hmz/coganchor-0123456789abcdef" attach anchor'
```

Serve a project directory over TCP for a *tcp://* target:

```
echo '{"secret": "..."}' | coganchor anchor --control tcp:0.0.0.0:7400 \\
    --export /project:/srv/work/project
```
