coganchor(1)

# NAME

coganchor - run agents beside their work and serve that work from the machine it lands on

# SYNOPSIS

*coganchor* [*--no-ssh-reuse*] *node* *--cap* _work,harness[,flow]_ *--listen* unix:_path_ *--record* _path_ [*--idle* _seconds_] [*--export* _virtual_[:_real_]]... [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *cog* *--listen* unix:_path_ *--record* _path_ [*--idle* _seconds_] [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *cog* *--plain* [*--fence* _json_] [*--sandbox* _backend_] [*--map* _from_*=*_to_]... [*--redirect* _from_*=*_to_]... [*--stage* _dir_] [*--seat* _fd_] [*--log-level* _level_] [*--*] _program_ [_arg_...]

*coganchor* [*--no-ssh-reuse*] *anchor* *--control* stdio|tcp:[_host_:]_port_ [*--export* _virtual_[:_real_]]... [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *anchor* *--listen* unix:_path_ *--record* _path_ [*--idle* _seconds_] [*--export* _virtual_[:_real_]]... [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *attach* *node* [*--cap* _work,harness[,flow]_] [*--idle* _seconds_] [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *attach* *anchor*|*cog* [*--idle* _seconds_] [*--log-level* _level_]

*coganchor* [*--no-ssh-reuse*] *controller* *--socket* _path_ *--record* _path_ [*--idle* _seconds_] [*--log-level* _level_]

*coganchor* *--version*

*coganchor* [_mode_] *-h*|*--help*

# DESCRIPTION

*coganchor* has the modes *node*, *cog*, *anchor*, *controller*, *attach*
and *internal*. No mode, or an unknown one, is a usage error. The help lists
*node*, *cog*, *anchor*, *controller* and *attach*. *internal* is reserved for *coganchor*
starting itself and is not an interface. *cog*, *anchor*, *attach cog*, and
*attach anchor* are retained as compatibility shims mapping to *node --cap harness*,
*node --cap work*, *attach node --cap harness*, and *attach node --cap work*
respectively.

Every mode first drops the empty and relative entries of the process's *PATH*;
a *PATH* that is unset or left with none becomes the system's standard search
path, as *confstr*(3) gives it. Every program that inherits the process's
environment inherits that *PATH*.

Every mode then sets the process's core size limit (*RLIMIT_CORE*), soft and
hard, to one byte, or to zero where its hard limit is zero; every program
*coganchor* starts inherits it. Where the limit cannot be set, the mode logs
why and goes on.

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
	session and no node, and on SIGTERM or SIGINT; it ignores SIGHUP. It keeps
	one control channel to each shared anchor, each shared cog and, for
	flows, each shared node it reaches (one *attach anchor*, *attach cog* or
	*attach node* process each), carrying every turn and
	session of it at once, and one edge between each cog and anchor (or two
	cogs) its turns join, which those turns share; it ends a channel or edge
	that no turn or session has held for *--idle* seconds.

*anchor*
	A node serving the files, commands and TCP connections of the machine it
	runs on, under its exports. Every path a request names is resolved
	through the exports, longest virtual path first; a path outside every
	export is refused with EACCES. Each export's real directory is held open
	from when the exports are given, and every file operation resolves its
	paths beneath it one component at a time: a path a symbolic link would
	lead out of its export is refused with EXDEV before anything is done, an
	absolute link target counting as inside only where it names a path below
	the export's real path as given. An export bounds only the paths a
	request names: an anchor runs any command it is asked to. Under *--control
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
	*--control* or *--listen*, has its own scopes, edges, commands and
	tunnels, which end with it and with no other channel; a scope, a turn's or
	a session's exports with the commands and tunnels started in it, ends
	with its *scope.close* and with no other scope, and every request on the
	channel's edges is served from the scope it names. Under *--listen*,
	once no channel has been open for *--idle* seconds, or on SIGUSR1, it
	stops listening: it removes _path_, releases its lock, serves the
	channels already open to their end, and then exits 0. On SIGTERM or
	SIGINT it ends every channel and exits 0; it ignores SIGHUP. The control
	channel is _control.openrpc.json_; the wire between nodes is
	_node.proto_.

*attach node*
	Run on a machine, by the controller down that machine's road: makes
	standard input and output a control channel to the user's unified shared
	node of the machine, the one listening on _node.sock_ in the machine
	directory (see FILES), started where none of this build listens as
	*coganchor node --cap* _caps_ *--listen unix:*_machine_*/node.sock*
	*--record* _machine_*/node.json* *--idle* _seconds_. A node of another
	build that listens there is replaced, as under *attach anchor*. Serves
	*work*, *harness*, and optionally *flow* capabilities to any number of
	control channels at once. Under *--cap flow*, the
	node launches and supervises fenced flow worker processes with per-flow
	local Unix-domain sockets and ephemeral 128-bit tokens exported via
	*HMZ_FLOW_CALLBACK*=<token>:<socket>, strictly isolated inside each
	flow's fence directory (_machine_*/tmp/*_<flow-dir>_*/s*). It exits 1
	where no node comes to listen within 30 seconds, one cannot be started, or
	the one that listens lacks a capability *--cap* asks for, which it names.

*attach anchor*
	Run on a machine, by the controller down that machine's road: makes
	standard input and output a control channel to the user's shared anchor
	of the machine, the one listening on _anchor.sock_ in the machine
	directory (see FILES). It first verifies the listener's user id and exits
	1 if verification fails. Where the anchor listening there runs a build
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

*attach cog*
	As *attach anchor*, for the user's shared cog of the machine: the one
	listening on _cog.sock_ in the machine directory, started where none of
	this build listens as *coganchor cog --listen unix:*_machine_*/cog.sock*
	*--record* _machine_*/cog.json* *--idle* _seconds_. It exits 1 where no
	cog comes to listen within 30 seconds or one cannot be started.

*cog*
	Under *--listen unix:*_path_ the user's shared cog of the machine, held
	apart from the calling process, recording itself, listening, logging,
	idling, draining on SIGUSR1 and stopping on SIGTERM or SIGINT exactly as
	*anchor --listen* does; it also collects every process its turns leave
	behind whose parent has gone. Each connection to _path_ from a process of
	the same user is a control channel and begins with its *node.hello*
	call; a connection whose first line is anything else, a callback
	connection's among them (see *--callbacks*), or that sends none within 30
	seconds, is closed. Each control channel has its own edges, state and turns,
	which end with it and with no other channel; a turn ends with its
	*turn.stop* and with no other turn, and many turns ride one edge, each in
	a scope of its own. A turn is started by
	*turn.start* with the options of its own (OPTIONS, *turn options*) and its
	program; the cog runs every turn of every channel at once, each with its
	program in its own standard streams (or terminal), environment and
	working directory -- a plain turn's in a process group (on a terminal, a
	session) of its own -- held to its own fence and answered its own paths.
	A turn's status, sent as *turn.exited*,
	is its program's own, or 127 where the native CLI is missing, or 130
	where the turn was given up. A cog writes nothing to standard output once
	listening, and leaves no program of a channel's turns running once the
	channel has ended.

	A turn with a target runs its program with its work landing on the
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
	The cog performs mirror I/O beneath the mirror's open root and checks
	the operands of filesystem requests before sending them. The target
	resolves program names when it starts a remote command. If a mirror
	filesystem lookup would leave the mirror, the cog returns EXDEV and
	sends no request through that link. It can
	still inspect, unlink, or rename the link entry. A no-follow change to
	the times or mode of a symbolic link runs locally. A hard link whose
	source is itself a symbolic link fails with EOPNOTSUPP unless the call
	asks to follow it. These operations on regular files are replayed.
	While write-back fails, replayed mutations, uncached directory listings
	and remote commands fail. A removal skips write-back of its own entry
	and flushes other dirty files. A refused removal keeps the pending
	write. A final write-back failure fails the turn.
	The kernel resolves the agent's native syscalls with the agent's
	permissions and any configured fence, including attribute reads and
	watches. Do not change the local copy from outside the session while a
	turn runs.
	Losing the target fails only the work that needs the target. Ownership,
	devices, extended attributes and directory times MAY be left uncarried.
	A mirrored session needs a harness machine running Linux on x86-64 or
	aarch64 with */proc* mounted for the cog's PID namespace, and fails before
	the agent runs with *a mirrored session needs Linux on x86-64 or aarch64*
	on an unsupported platform or *cannot start the supervisor in this PID
	namespace:* _why_ if the cog cannot verify the mount.

	A plain turn (the turn option *plain*) runs its program on this machine
	as it is, no target and no mirror, held as *--plain* holds it below, in
	the turn's own seat; one held to nothing whose program cannot be started
	is refused by *turn.start* with its errno. Under *--plain* a cog is no
	node: it runs _program_ on this machine at once, with this process's
	descriptors, working directory and environment (or, given *--seat*, the
	working directory and environment that hands over), no target, no mirror
	and no control channel, and exits with the program's status; it is what
	the controller's *procs.run* runs a held program under. Given no *--fence*,
	*--map* or *--redirect* it replaces itself with _program_. Given
	*--fence*, the program runs inside that fence, put
	up by this process on any machine whose *fence.able* (_openrpc.json_) allows it
	(Landlock, or bubblewrap, on Linux; Seatbelt on macOS), its scratch as
	*TMPDIR*, *TMP* and *TEMP* and, where the fence cuts the network, a
	loopback proxy passing only the fence's hosts as every client's proxy.
	An open fence (_openrpc.json_ *Fence*) holds nothing, and is as none given.
	Its pseudo-terminals are as *Fence* says: under Landlock the program may run
	in a user and mount namespace of the fence's own, where the user's own uid
	and gid are mapped and other owners show as the overflow id.
	On macOS a non-open fence keeps the program out of Humanize's shared ssh
	control directories of the user's, as a non-open fence under bubblewrap
	hides them, and holds them at their names. Its profile also denies
	outbound Unix stream connections beneath them and beneath each machine
	directory of the user's that the fence excludes (_openrpc.json_ *Fence*),
	except to the callback socket allocated to this turn (see *--callbacks*).
	Seatbelt holds that denial where this release's checks on macOS have
	shown that it does. A fence whose callback allocation cannot be
	established is refused.
	Given *--map* or *--redirect*, every path the program and everything it
	starts name that one of them answers is replaced by its answer before the
	call runs, and a call whose path cannot be replaced fails with EIO.
	The turn fails before the program runs with *coganchor cog: nothing
	could supervise it:* _why_ and status 1 unless the cog runs on x86-64 or
	aarch64 Linux, can trace the program, and can verify that */proc* belongs
	to its PID namespace. Whatever the program started that still runs when
	the program ends is killed then.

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

## controller

*--socket* _path_
	The Unix-domain stream socket to serve, created with mode 0600 in place of
	whatever is there. Its directory MUST be owned by the user and writable by
	no other user. Both ends require a kernel-reported matching peer user id.
	On failure each closes the connection before exchanging application
	bytes. A client neither waits for nor starts a replacement controller.

*--record* _path_
	The record file; see FILES. While another process holds _path_*.lock*,
	the mode writes *hmz:* _path_ *is held by pid* _pid_ and exits 1 without
	touching the socket.

*--idle* _seconds_
	Positive number; default 600.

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
	anchor given exports serves those alone, in every scope, and refuses
	exports from its control channel; one given none serves in each scope
	what *scope.open* gives it. Each _real_ is a directory held open while
	it is served; one that cannot be opened is a usage error.

## node, attach node

*--cap* _capabilities_
	Comma-separated non-empty list of unique capabilities from *work*,
	*harness*, and *flow*. Invalid or empty capability names exit with status
	*2*.

*--listen* unix:_path_
	As under *anchor*. Requires *--record*.

*--record* _path_
	The record file; see FILES (*schemas/node-record.schema.json*).

*--idle* _seconds_
	Positive number; default 600.

*--export* _virtual_[:_real_]
	Repeatable, when *work* capability is enabled; as under *anchor*.

## attach anchor, attach cog

*--idle* _seconds_
	Positive number; default 600. The *--idle* of a node it starts.

## cog

*--listen* unix:_path_
	As under *anchor*. Exactly one of *--listen* and *--plain* is required;
	*--listen* takes no _program_. Requires *--record*.

*--record* _path_
	(*--listen*) The record file; see FILES. While another process holds
	_path_*.lock*, the mode writes *hmz:* _path_ *is held by pid* _pid_ and
	exits 1 without touching the socket.

*--idle* _seconds_
	(*--listen*) Positive number; default 600.

*--plain*
	Run _program_ here as it is (see *cog* above); takes only *--fence*,
	*--sandbox*, *--map*, *--redirect*, *--stage* and *--log-level*, each as
	the turn option of its name, and *--seat*.

*--seat* _fd_
	(*--plain*) A pipe the process holds above its standard streams, handing
	over the working directory and the whole environment _program_ runs with in
	place of the process's own: eight bytes, an unsigned big-endian count of
	the bytes that follow, at most 67108864, then the directory, absolute, and
	each _name_*=*_value_, each ended by a NUL byte, no _name_ twice. Its
	*PATH* is held to the rule the process holds its own to (see DESCRIPTION).
	What the cog reads of a working directory and an environment as it sets
	_program_ up is then these: it stands in the directory as the kernel names
	it, and takes *PATH*, *HOME*, *TMPDIR*, *TEMP*, *TMP* and *XDG_RUNTIME_DIR*
	of the environment as its own, a *TMPDIR*, *TEMP* or *TMP* that is not an
	absolute path, or one of the six that is missing, as unset. Where _fd_ is
	no such pipe, or what it hands over is not that, the mode exits 1.
	*procs.run* starts a cog this way, from */* and with no environment.

## turn options

The options of a turn of the shared cog: the keys of the *options* of the
control channel's *turn.start*, and of the *cog* parameter of the
controller's *turns.start*, each without its leading *--*, as
_control.openrpc.json_ writes them out. A relative path among them is taken
against the turn's *cwd* where it has one.

*--target* _target_
	Where the work lands; a target spelling. Default *local*. One of
	*local*[:_dir_], *ssh://*[_user_@]_host_[:_port_][?_keyword_=_value_&...],
	*docker://*_container_[?_options_][@_endpoint_], *apple-container://*_container_,
	*slurm://*_jobid_[?python=_path_], *tcp://*_host_:_port_, or
	*exec://*_name_[?argv=_word_&...][&cache=_dir_][&mirrors=_dir_][&quote=1][&owned=1]:
	the machine _name_ names, reached by running the *argv* words here ahead of
	each command (as one shell-quoted *exec* string under *quote=1*), coganchor
	kept in *cache* (absolute; default *${XDG_CACHE_HOME:-$HOME/.cache}/hmz* there),
	refused unless the far user's alone under *owned=1*; *mirrors* (absolute) is
	taken and has no effect; with no *argv*, each command runs here as it is. Values are
	URL-quoted; *cache* and *mirrors* may not hold *$*, *`*, *"* or *\\*.
	Choose a *cache* directory only Humanize uses. Fences on the target
	exclude a separate *cache* from broader grants only if the far user owns
	it, nobody else can write it and it is neither */* nor that user's home.
	An ssh target passes command arguments intact through a sh-family or
	csh-family account shell, including quotes, exclamation marks, leading
	equals signs and newlines.

*--harness* local|same|_target_
	Where the harness runs; *same* is the target. Default *local*.

*--workspace* _path_
	The workspace as the target names it. Default the turn's working
	directory.

*--remote-path* _path_
	The directory standing in for the target's copy of the workspace.

*--shadow* _path_
	The mirror directory. Default the workspace. Refused, unless *--force*,
	where it holds files and was never a mirror, or was the mirror of another
	target; refused with *hmz: cannot keep the local copy of the work at*
	_path_*:* _why_ where it is not a directory or cannot be made.

*--local-path* _path_
	Repeatable. A path answered by the harness machine and preserved by
	mirror listings. A directory retained for a local path yields EBUSY
	to mirror operations if the target lists a file or link in its place.

*--local-exec* _path_
	Repeatable. A program run on the harness machine.

*--redirect* _from_*=*_to_
	Repeatable; both absolute. Answer _from_, and every path below it, with
	_to_ and the same path below it; _from_ MAY hold *\** within a name. The
	longest _from_ of every *--redirect* and *--map* that answers a path
	wins.

*--map* _from_*=*_to_
	Repeatable; both absolute. As *--redirect*, except that a call that only
	looks _to_ up or opens it to read MAY be answered from a private copy of
	it no more than 1 second older than _to_, and a call that could change
	it reaches _to_ itself; what such a call writes is read back from then
	on. Directories, links, files over 1 MiB and names ending in *.lock* are
	never copied. A mapped file inside the mirror is read in place. A rename
	or hard link involving a mirror operand uses the native filesystem
	operation. The copies are kept in _stage_ of the fence (_openrpc.json_
	*Fence*) where it names one, else in its *tmp*; walled in by nothing, in
	*--stage* where given, else in *staged* of this machine's directory.

*--stage* _dir_
	Absolute. Under *--plain*: where a program walled in by nothing keeps the
	copies *--map* answers reads with. A plain cog that bubblewrap runs inside a
	wall is given the fence's _stage_, or else the wall's *tmp*.

*--plain*
	A plain turn (see *cog* above); takes only *--fence*, *--sandbox*,
	*--map*, *--redirect*, *--stage* and *--home*. Any other turn option is
	refused.

*--sandbox* auto|landlock|bwrap
	Under *--plain*, on Linux: what puts the fence up, as *fence.able*
	chooses it. Default *auto*.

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
	machine's; requires *--harness local*. The target's login shell (including
	csh and tcsh with their interactive login startup sections) is probed
	once for its PATH and merged after any inherited directories absent from
	it, falling back to the inherited PATH with common user and system
	directories (*$HOME/.local/bin*, *$HOME/.cargo/bin*, */opt/homebrew/bin*,
	*/usr/local/bin*, */usr/bin*, */bin*) appended when the probe fails or
	omits them; that resolved PATH is used both to locate the program and to
	run it. Credential files carried to the target live in a mode 0700
	directory of the turn in *native* of the target's machine directory (see
	FILES), removed when it exits. On an edge whose server side
	the cog is, S3 serves each *--project* directory in the order given, then
	*--tell*, as bucket *e*_index_.

*--hush* _name_
	Repeatable, under *--native*; no *=*. A file of the program's home not
	carried to the target.

*--project* _name_*=*_dir_
	Repeatable, under *--native*; _dir_ absolute. A project directory kept for
	the program. Each regular file beneath _dir_ is carried to the target,
	read from _dir_ one component at a time through no symbolic link; a
	symbolic link beneath it is not carried. With *--fence*, _dir_ is reached
	as that fence reads it on this machine, the writes its rules ask for
	included, with the device files every drawn fence writes and, where its
	rules write the home, everything the user may change: where it leads
	through a symbolic link a program the fence holds could have made, the
	turn fails. The turn fails on a file larger
	than 1 MiB, one that is no longer a regular file when it is read, or one
	that is a store of Humanize's own. A file holding a refresh token is
	written back from the target's copy as the turn ends, in the directory it
	was read from and through no symbolic link, where that copy is no larger
	than 1 MiB and the file still holds what was carried.

*--bring* _name_*/*_path_*=*_dir_
	Repeatable, under *--native*. A file brought back from the target;
	_path_ relative without *..*, _dir_ absolute. What is brought back is
	unpacked beneath _dir_ (made, with any missing directory above it, where
	missing), each member reached from _dir_ one component at a time through
	no symbolic link: a member whose way passes through a symbolic link is
	refused, which stops the unpacking there. A directory is made in place.
	A file, a symbolic link or a hard link is made under a name of its own,
	*.hmz.*_hex_*.new*, in the directory it lands in, and renamed over what
	is there, which stays as it was where the member cannot be made; a file
	or a hard link is given its mode and times first, and a symbolic link
	neither.

*--tell* _dir_
	Under *--native*; absolute. Where the target's program is told its state
	is kept.

*--home* _json_
	The program's virtual config home: an object with the string keys
	*variable*, *default*, *lodges*, *secures*, *flag*, *keeps*, *at*, the
	string-list keys *rewrites*, *private*, *made*, *kept*, *copies*, the
	pair-list keys *outside*, *skills*, *own*, *scoped*, *files*, *merges* and
	the triple-list key *records*. *flag*, *keeps*, *at*, *own*, *copies*,
	*scoped*, *files*, *merges* and *records* may be left out, and are then
	empty.
	*at*: a directory *homes.open* (_openrpc.json_) answered. The home is
	built there for the first turn that names it, is the same for each later
	one, and is taken away as *homes.close* is called or the session ends;
	any other home is taken away as its turn ends. It is on the controller's
	machine and holds one turn at a time: a turn is refused while another
	runs there, and so is one whose program runs on another machine.
	A path in *own*, *copies* and *files* is relative to the home, without
	*..*; in *own* and *copies*, *\** matches any run of characters within one
	name. The directory a path is in is the home itself or one *own* names;
	for *files* it may also be one that *copies* brings, or one that neither
	home has, which is made. A home that breaks this, or that names one path
	in both *own* and *copies*, is refused; one with a path of *files* in a
	directory of the user's that *own* does not name cannot be built.
	*own*: pairs of a path and *back* or an empty string; only what is
	beneath a path with *back* is written back. Each path is a directory made
	the home's own, holding a link to every entry of the user's directory
	that no other key names, and empty where the user has none. A path with
	*\** matches only directories that are no symbolic link; a directory named
	without one that the program may not read cannot be built. *copies*: files
	and directories copied in, with their modes and times, in place of a
	link; a symbolic link beneath one is copied as a link, and what the
	program may not read is left out, as is a path the user does not have. A
	path of *private* with a */* is
	neither linked nor copied there, and a path of *made* with a */*, in a
	directory of *own*, is made in the user's where missing and then linked.
	*files*: each a path and its bytes in base64, written last, with the mode
	of the copy it replaces or else 0600. *scoped*: each a name directly in
	the home and an absolute directory, made where missing, that the name is
	a link to. What the program made or changed beneath a path of *own* with
	*back* is written back as the home is taken away, unless what is there is
	newer; what *files* gave or *copies* brought never is.
	A home that cannot be built ends the turn with status 1 before the
	program runs. *own*, *copies*, *scoped* and *files* are refused under
	*--native*. For a plain or a supervised turn it is built in a
	directory of its own in _machine_*/homes* (see FILES), or in the one *at*
	names, which the turn's *--fence* lets the program read and write and no
	other fence does. What is copied in is only what that fence lets the
	program read, and what is written back only where it lets it write, each
	path judged where its links lead and then reached through none. Under
	*--native* it is built in the turn's directory on the target, and the
	files of each *skills* directory are carried there as those of a
	*--project* directory are, whatever their size; a relative *skills* path
	is taken from the turn's directory. A *skills* directory that leads
	through a symbolic link a program the *--fence* holds could have made is
	not carried, and the turn runs without it.

*--installs* _line_
	Under *--native*: the shell line installing what the program needs on the
	target.

*--fence* _json_
	The fence the agent is held to: the *Fence* schema of _openrpc.json_. A
	fence that is not open needs *drawn* rules and *--harness local*, and
	*online* true under *--net remote*. Under *--native*, what the turn runs on
	the target on what the program may change is held to no more than the
	program's fence, less the ports it may listen on: building its *--home*
	out of the user's, reading back a *--project* sign-in, packing what
	*--bring* brings, and writing back what the program replaced of its
	home's links, which the home's builder names to the write-back and no file
	holds. What the fence keeps the program from writing is not written back.

*--path* _dir_
	Repeatable; absolute, without *:*. A directory put first on the agent's
	*PATH*, in the order given, on the machine the agent runs on: the
	harness's, or under *--native* the target's, ahead of the *PATH* a
	command run there is given. Under *--native* a fenced program may also
	write it.

*--target-path* _dir_
	Repeatable, under *--native*; absolute, *~*, or *~/*_path_, without *:*
	or control characters. A directory put ahead of the target's resolved
	*PATH* (after *--callbacks* and *--path*), in the order given, searched
	when locating the native CLI and passed to the program; a leading *~* is
	expanded against the target's *HOME*. A fenced program may read it, never
	write it.

*--callbacks*
	Give the turn a callback token of its own: at least 128 random bits as
	lowercase hex, which no other turn has and which ends with the turn. The
	turn's program is given *HMZ_CALLBACK* (see ENVIRONMENT), and a directory
	of the turn's own in *tmp* of the machine directory (see FILES), mode
	0700, held locked while the turn runs and removed as it ends, put first
	on its *PATH* ahead of every
	*--path*, and, for a turn with a target, among its *--local-path* and
	*--local-exec* paths; a fence the turn is held to lets the program read
	its directory and this program, and connect to its own allocated
	callback socket. A file grant alone authorizes no socket exception. Its
	socket (see below) is bound however long its path: one longer than an
	address holds is bound through the directory, and the callback programs
	reach it from inside its directory; the preload cannot. The directory
	holds *coganchor*,
	this program, which run as *coganchor internal tools*, *coganchor internal
	hook* or *coganchor internal cli --name* _name_ [*--* _word_...] from
	anything under the turn makes a callback connection of the kind its name
	says to the socket *HMZ_CALLBACK* names, found in its own environment or,
	where that has none, in that of the nearest process above it that has
	one. Before searching its ancestors on Linux, the callback program verifies
	that */proc* belongs to its PID namespace; if verification fails, it
	writes the reason to standard error and cannot connect. *tools* carries its
	standard input to the connection and the connection to its standard
	output, as they come, until either ends;
	*hook* sends its standard input as one line and writes the line it is
	answered with to standard output; *cli* sends
	{"name": _name_, "argv": [_word_, ...]} and exits with the *code* of the {"code", "out", "err"} it
	is answered with, having written *out* to standard output and *err* to
	standard error. Each exits 1 where it cannot connect or what listens
	there is another user's, and *hook* and *cli* where the connection
	fails. Where it closes without a line, *hook* writes nothing and exits 0,
	and *cli*, as for a line that is not {"code", "out", "err"}, exits 1. For
	a call whose *hook_event_name* is *PreToolUse*, *hook* exits 0 in every
	case, and where it cannot connect or what listens there is another
	user's, the connection fails or closes without a line, or the line is
	not *{}* or an object holding only *hookSpecificOutput* (*hookEventName*
	*PreToolUse* with *permissionDecision* *deny* and a string
	*permissionDecisionReason*, a string *additionalContext*, or both), it
	writes instead {"hookSpecificOutput": {"hookEventName": "PreToolUse",
	"permissionDecision": "deny", "permissionDecisionReason": _reason_}} and a
	line feed.

	The directory also holds *s*, the turn's socket, on which the cog serves
	the turn's callback connections while it runs, and nothing else. Each
	begins with the line
	{"jsonrpc":"2.0","method":"callback.hello","params":{"token":_token_,"kind":_kind_}},
	_kind_ one of *tools*, *cli*, *hook* and *said*; a connection whose first
	line is anything else, whose _token_ is not the turn's, or that sends
	none within 30 seconds, is closed without a byte written to it.
	Otherwise every further line it sends, up to 33554432 bytes, is handed
	in order, without its line feed, to the controller of the turn's channel
	as *turn.callback* (_control.openrpc.json_), the next only once the one
	before has been answered; a line it is answered with is written back
	with a line feed, and a refusal closes the connection. The connection is
	closed once it has ended its writing half and its last line has been
	answered, and as its turn ends. Under *--native* the directory is made in
	*tmp* of the target's machine directory, by *coganchor internal relay*
	run there beside the program as a command of the turn's own with the
	program the target's anchor serves from (*node.proto*,
	*HelloReply.exe*): it binds the socket *s* in the directory, which
	*HMZ_CALLBACK* names there with the turn's token, and carries every
	connection made to it to the cog, which serves it as one made to the
	turn's socket; the directory and the socket are removed as the turn
	ends.

*--cli* _name_
	Repeatable, with *--callbacks*; one file name, not beginning with *.*.
	A program of the turn's directory called _name_ that runs *coganchor
	internal cli --name* _name_ *--* with the words it is run with.

*--preload* _variable_
	With *--callbacks*. A file of the turn's directory that a Node.js program
	loads before its own, named in _variable_ as *--require* _file_ after
	what the turn's environment says there. Run in a Node.js program under
	the turn, it makes a callback connection of kind *said* and writes to it
	one JSON object a line, {"did": _what_, "what": _detail_}, for each
	program spawned, file read or written and connection made by the
	package it was loaded for, never by another.

# EXIT STATUS

*0*
	*--version* or a help was written; *anchor* served until its control
	channel ended or it was interrupted; *controller*, *anchor --listen* or
	*cog --listen* is listening apart from its starter, or stopped; *attach
	anchor* or *attach cog* carried its channel to its end.

*1*
	A connection, protocol, operating-system or value error; the record is
	held by another process; the first line of standard input is not the
	object the mode reads.

*2*
	A usage error, its reason written to standard error.

*126*
	*cog --plain*, or the *exit_code* of a plain turn: the fence could not be
	put up; *coganchor cog:* _why_ is written to its standard error and the
	program never ran. Under *--native*, a turn's status where the target
	could not put its program's fence up: *hmz internal fence:* _why_ is
	written to the program's standard error, and the program never ran.

*127*
	*cog --plain*, or the *exit_code* of a plain turn: the program could not
	be run.


_status_
	# ENVIRONMENT

No option and no secret is read from an environment variable. The variables
*coganchor* reads and sets are those of _effects.yaml_.

*HMZ_CALLBACK*
	Set on the program of a turn with *--callbacks* to _token_*:*_socket_:
	the turn's callback token and the absolute path of the turn's socket,
	*s* in its directory (see *--callbacks*), or, under *--native*, of its
	relay's on the target.

*HMZ_FLOW_CALLBACK*
	Set on a supervised flow worker process started under *--cap flow* to
	_token_*:*_socket_: the flow's ephemeral 128-bit callback token and the
	absolute path of the per-flow isolated Unix-domain socket
	_machine_*/tmp/*_<flow-dir>_*/s* inside the flow's fence directory.

# FILES

_record_
	A JSON object of mode 0600, replaced atomically: exactly *pid* (integer),
	*started* (Unix time), *socket* (absolute path), *version* ("coganchor
	_version_") and *protocol* (the controller protocol). The controller never
	removes it. JSON Schema: _schemas/controller-record.schema.json_.

_record_*.lock*
	Held with an exclusive flock(2) while the mode runs; *anchor --listen*
	releases it once it stops listening. A reader takes the controller or
	anchor as running exactly while a shared flock on it cannot be granted.

_record_ of *anchor --listen*
	As the controller's, exactly *pid*, *started*, *socket*, *version*,
	*protocol* (the node protocol) and *digest* (the *digest* of its build,
	as under *attach anchor*). It does not remove it. JSON Schema:
	_schemas/anchor-record.schema.json_.

_record_ of *cog --listen*
	As that of *anchor --listen*. JSON Schema:
	_schemas/cog-record.schema.json_.

_record_ of *node --listen*
	As that of *anchor --listen*, plus *capabilities* (array of enabled
	capabilities from *work*, *harness*, *flow*). JSON Schema:
	_schemas/node-record.schema.json_.

_record_ with its extension replaced by *.log*
	The log of *node --listen*, *anchor --listen* or *cog --listen*, mode 0600, appended to.

_machine_*/node.sock*, _machine_*/node.json*, _machine_*/node.json.lock*, _machine_*/node.log*
	The socket, record, lock and log of the user's unified shared node of the
	machine, as *attach node* starts it.

_machine_*/anchor.sock*, _machine_*/anchor.json*, _machine_*/anchor.json.lock*, _machine_*/anchor.log*
	The socket, record, lock and log of the user's shared anchor of the
	machine, as *attach anchor* starts it. _machine_ is the machine
	directory: *$XDG_RUNTIME_DIR/hmz* where *XDG_RUNTIME_DIR* names an
	absolute directory of the user's, otherwise *hmz-*_uid_ in the temporary
	directory (the first of *TMPDIR*, *TEMP*, *TMP*, _/tmp_, _/var/tmp_,
	_/usr/tmp_ the user can write in), made with mode 0700.

_machine_*/cog.sock*, _machine_*/cog.json*, _machine_*/cog.json.lock*, _machine_*/cog.log*
	The socket, record, lock and log of the user's shared cog of the
	machine, as *attach cog* starts it.

_machine_*/homes/hmz.*_XXXXXXXX_*/*
	The directory a plain or supervised turn's *--home* is built in, mode
	0700, held with an exclusive flock(2) while the turn runs and removed with
	it, or, where *homes.open* answered it, until *homes.close* is called or
	the session ends. One left unlocked by a turn that was killed is removed
	as a later one is made.

_machine_*/staged/hmz.*_pid_*-*_XXXXXXXXXXXXXXXX_*-*_XXXXXXXX_*/*
	The copies *--map* answers reads with for a program walled in by nothing
	and given no *--stage*, each _X_ a hexadecimal digit: mode 0700, removed as
	it ends, or as a later run finds the process _pid_ gone.

_machine_*/native/hmz.*_XXXXXXXX_*/*
	The directory of a turn under *--native*, made on its target by
	*coganchor internal session*, run there with the program the target's
	anchor serves from (*node.proto*, *HelloReply.exe*), which writes its
	path: eight random characters of a to z, 0 to 9 and \_, as a virtual
	home's are, mode 0700, in *native* of the target's
	machine directory, which is made mode 0700 where it is missing and
	refused where it is not a directory of the user's alone. It holds what
	the turn carries there for its program: each *--project* directory's
	files and the program's virtual home (*--home*). A fence put up on the
	target is kept out of it, as out of the rest of the machine directory,
	but for the turn's own, which may write it and, on a Mac, make hard links
	in it as in a virtual home. Removed as the turn ends; one a turn cut off
	before its end left behind is not.

_machine_*/tmp/*_XXXXXX_*/*
	The directory of a turn with *--callbacks*, six random characters in
	*tmp* of the cog's machine directory or, under *--native*, of the
	target's, which is made mode 0700 where it is missing and refused where
	it is not a directory of the user's alone: *coganchor*, a symbolic link to
	this program; one program per *--cli*; *said.cjs* under *--preload*; and
	*s*, the turn's socket: the cog's, or, under *--native*, the relay's. One
	that whatever made it left behind, no process holding it locked, is
	removed once older than 60 seconds, when the next is made there.

The socket, the record and the lock have their modification time renewed at
least every 3600 seconds while the mode runs. The socket is removed on exit,
and by *anchor --listen* and *cog --listen* as they stop listening.

# ENVIRONMENT

*XDG_RUNTIME_DIR*, *XDG_CACHE_HOME*, *TMPDIR*, *TEMP*, *TMP*, *HOME*
	Locate the machine directory (_$XDG_RUNTIME_DIR/hmz_ or
	_${TMPDIR}/hmz-<uid>_) and the user's cache directory.

*PATH*
	Searched for executables started by *controller*, *cog*, *anchor*, and
	*attach* modes.

*HTTP_PROXY*, *HTTPS_PROXY*, *ALL_PROXY*, *NO_PROXY*
	The proxy that a fence with a list of hosts reaches them by. Nothing
	else *coganchor* connects to goes through it.

*SSLKEYLOGFILE*
	The file the TLS secrets of each connection between machines are
	appended to, where it is set.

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

Reach this user's shared cog of this machine, as the controller does for a
turn whose harness is local:

```
coganchor attach cog
```

Serve a project directory over TCP for a *tcp://* target:

```
echo '{"secret": "..."}' | coganchor anchor --control tcp:0.0.0.0:7400 \\
    --export /project:/srv/work/project
```
