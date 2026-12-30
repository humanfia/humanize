# Delta: target-architecture (cli)

Each item and each clause ends its heading with the unit of work that applies it, as in "(unit N)". That unit
applies exactly those, without the mark, and drops them from this file in the same pull request. The
diffs of one file are in the order they are applied, so that one of a later unit stands on those before it.

An item, clause or scenario with the comment `beyond the approved appendices: needs approval` under its heading is a proposal that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. None of it is applied before it is approved, and the comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** `hmz-web` in place of `hmz web`; `hmz-connector tcp` and `p2p` in place of `hmz connector tcp` and `p2p`; `hmz-daemon run`, `status`, `stop`, `serve` and `service` in place of `hmz ctl run`, `status` and `stop`, `hmz serve` and `hmz service`; `hmz remote runners` in place of `hmz ctl runners`. `hmz connector stdio` and `hmz serve` go on for one more minor release, with a line on `stderr`. A flow that uses a package from the environment of `hmz` names it in `dependencies` of its `hmz.toml`, or the user sets `HMZ_PYTHON`.

## Inbound Contract Diff

### `protocol/cli/hmz.1.scd`

#### An empty command line (unit 16)

```diff
 # DESCRIPTION

-With an empty command line, *hmz* writes its concise help and an overview of
-installed plugins and extras to standard output and exits 0. It does not start
-the terminal interface (use *hmz tui* for that) and starts no controller.
+With an empty command line, *hmz* writes its concise help to standard output and
+exits 0. It does not start the terminal interface (use *hmz tui* for that) and
+starts no controller.

 *hmz --version* and *hmz -V* write *hmz* _VERSION_ and a line feed to standard
```

#### No other package adds a command (unit 16)

```diff
 output.

-*hmz* dispatches _COMMAND_ to the package that registers it through the
-*hmz.commands* entry-point group (and delegates *connector* subcommands to the
-standalone *hmz-connector* binary).
-Any unknown command is a usage error (exit 2); no legacy command aliases are
-accepted. Where a known optional command's package or extra is not installed
-(for example *tui*, *web*, or a network connector), *hmz* writes an actionable
-install hint to standard error (or an error document under *--json*) and exits
-4.
+*hmz* runs _COMMAND_ itself; no other package adds one. An unknown command is a
+usage error (exit 2). What earlier releases had, and this one has not, is under
+*Commands that moved*.

 _COMMAND_ is one of:
```

#### The commands (unit 16)

```diff
 _COMMAND_ is one of:

-- *Meta and launcher* (*packages/hmz*): *help*, *version*, *doctor*, *update*,
-  *serve*, *service*
-- *Interactive frontends*: *tui*, *web*
-- *Control plane and connectors*: *ctl*, *connector*
-- *Domain resources* (*packages/hmz-cli*): *run*, *chat*, *workspace*, *env*,
+- *Meta and launcher*: *help*, *version*, *doctor*, *update*
+- *Interactive frontends*: *tui*
+- *Domain resources*: *run*, *chat*, *workspace*, *env*,
   *notice*, *ai*, *flow*, *driver*, *skill*, *backup*, *config*, *machine*,
   *runtime* (deprecated compatibility alias for *machine*), *account*, *agent*,
```

#### The error document (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: *501* is removed -->

```diff
 - Under *--json*, a non-streaming command writes exactly one JSON document and
   a line feed to standard output, and nothing to standard error unless its page
-  says otherwise. On failure (refusal, target unreachable/timeout, missing
-  plugin, or post-parse usage error), that document conforms to
+  says otherwise. On failure (refusal, target unreachable/timeout, or
+  post-parse usage error), that document conforms to
   *protocol/cli/schemas/error.schema.json*: _code_ is the controller's error code
   where it answered one, *503* where the target cannot be reached, *504* where
-  it did not answer in time, *501* where a required plugin/extra is not
-  installed, *400* for a usage error, and *0* where the command itself refused.
+  it did not answer in time, *400* for a usage error, and *0* where the command
+  itself refused.
   For a multi-target write given *-t*/*--target* more than once, the document
   conforms to *protocol/cli/schemas/targets.schema.json*.
```

#### Commands that moved (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "*hmz connector list*: *hmz doctor*" -->
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "The exit status is that program's, or 4 where there is none." -->

```diff
   the highest status any target's outcome has.

+## Commands that moved
+
+Named by one of these, *hmz* starts nothing, writes the line that does the same
+now to standard error, and exits 2:
+
+- *hmz web*: *hmz-web*
+- *hmz ctl run*, *status*, *stop*: *hmz-daemon run*, *status*, *stop*
+- *hmz ctl runners*: *hmz remote runners*
+- *hmz service*: *hmz-daemon service*
+- *hmz connector tcp*, *p2p*: *hmz-connector tcp*, *p2p*
+- *hmz connector list*: *hmz doctor*
+
+*hmz connector stdio* and *hmz serve* go on for this minor release alone: clients
+of earlier releases run the first over *ssh* and in WSL, and login services they
+installed run the second. *hmz* says on standard error what to run in its place,
+fetches the programs of its release where they are not there, and becomes
+*hmz-connector stdio* or *hmz-daemon serve* with the same arguments, but for
+*--no-color*, *-q*, *--quiet*, *-v* and *--verbose* of the first, which it drops.
+The exit status is that program's, or 4 where there is none. No help lists the
+two.
+
 # OPTIONS
```

#### Exit status 4 (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->

```diff
 *4*
-	Required plugin or optional extra is not installed; standard error carries
-	an actionable install hint.
+	*hmz connector stdio* and *hmz serve* alone: the program of this release that
+	they run is not there and could not be fetched.

 *130*
```

#### The page of the controller's program (unit 16)

```diff
 _MDIR_/daemon.sock
-	The Unix socket of this machine's controller (*hmz ctl*).
+	The Unix socket of this machine's controller (see *hmz-daemon*(1)).

 _CONFIG_/settings.toml
```

#### The examples (unit 16)

```diff
@@
 # EXAMPLES

-Show concise help and installed plugins:
+Show concise help:
@@
-Open the terminal interface or web interface explicitly:
+Open the terminal interface:
@@
 hmz tui
-hmz web
```

### `protocol/cli/hmz-tui.1.scd`

#### No package of its own (unit 16)

```diff
 default) on the controller *-t*/*--target* (*local* by default, starting the
 local controller where none runs). It starts no epic on its own.
-
-*hmz tui* is provided by the *hmz-tui* package (installed via the *tui* extra).
-Where *hmz-tui* is not installed, *hmz tui* writes an actionable install hint
-(such as *uv tool install 'hmz[tui]'*) to standard error and exits 4 before
-contacting any controller.

 # OPTIONS
```

#### Exit statuses 3 and 4 (unit 16)

```diff
 *3*
-	The target controller could not be reached or started.
-
-*4*
-	The *hmz-tui* package is not installed.
+	The target controller could not be reached or started, as where there is no
+	*hmz-daemon* of this release and it could not be fetched.

 *130*
```

### `protocol/cli/hmz-help.1.scd`

#### No plugins (unit 16)

```diff
 *hmz help* writes the help of *hmz*, as bare *hmz* and *hmz --help* do: its
-usage, what it is, every command with its summary under its group, the status
-of installed plugins/extras, global options, and exit statuses. The groups, in
-order, are:
+usage, what it is, every command with its summary under its group,
+global options, and exit statuses. The groups, in order, are:

 - *Meta and launcher*: *help*, *version*, *doctor*, *update*, *serve*, *service*
```

#### The groups (unit 16)

```diff
 global options, and exit statuses. The groups, in order, are:

-- *Meta and launcher*: *help*, *version*, *doctor*, *update*, *serve*, *service*
-- *Interactive frontends*: *tui*, *web*
-- *Control plane and connectors*: *ctl*, *connector*
+- *Meta and launcher*: *help*, *version*, *doctor*, *update*
+- *Interactive frontends*: *tui*
 - *Domain resources*: *run*, *chat*, *workspace*, *env*, *notice*, *ai*, *flow*,
   *driver*, *skill*, *backup*, *config*, *runtime*, *account*, *agent*,
   *secret*, *remote*
-- *Other commands*: any additional command registered via *hmz.commands*

 A group with no commands is omitted.
```

#### The commands of the completion script (unit 16)

```diff
 *hmz help completions* _SHELL_ writes a completion script for _SHELL_ (*bash*,
-*zsh* or *fish*), built from the currently registered commands. It completes
+*zsh* or *fish*), built from the commands of *hmz*. It completes
 command names, subcommands, options and their closed sets of values, and never
 invokes *hmz* during completion. Any other _SHELL_, none, or extra arguments
```

#### Exit status 4 (unit 16)

```diff
 	Usage error: invalid arguments, unknown command, or unsupported shell.

-*4*
-	The requested optional command's plugin is not installed.
-
 *130*
 	Interrupted.
```

### `protocol/cli/hmz-update.1.scd`

#### The programs of a release (unit 12)

```diff
 After an update, and where *hmz* already is the newest release, it fetches the
-programs of the installed release (*hmz-daemon* and the *coganchor* builds it
-uses) from that release on GitHub where they are not there, checked against the
-SHA-256 that *hmz* was released with.
+programs of the installed release (*hmz-daemon*, *hmz-connector* and the
+*coganchor* builds they use) from that release on GitHub where they are not
+there, checked against the SHA-256 that *hmz-sdk* was released with.

 It stops, restarts and signals no *hmz* process and starts no controller other
```

#### The links to them (unit 12)

```diff
 	it is.

+_~/.local/bin/hmz-daemon_, _~/.local/bin/hmz-connector_
+	Links to the programs of the installed release. Whatever else is there by
+	one of these names is left as it is.
+
 # EXAMPLES
```

#### The extras (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "An *hmz-web* installed as a tool of its own is updated by the installer that installed it." -->

```diff
 installer that installed it: *uv tool upgrade hmz*, *pipx upgrade hmz*, or pip
 in the running interpreter (*uv pip* where pip is not importable), preserving
-all currently installed optional extras (such as *tui*, *web*, *sdk*,
-*connector-tcp*, *connector-p2p*).
+all currently installed optional extras (such as *web*). An *hmz-web* installed
+as a tool of its own is updated by the installer that installed it.

 Where *hmz* already is that release or newer, or no newer release is known, it
```

### `protocol/cli/hmz-doctor.1.scd`

#### The programs looked for (unit 12)

```diff
 - Installed *hmz-* packages and optional extras (*tui*, *web*, *sdk*,
   *connector-stdio*, *connector-tcp*, *connector-p2p*) and their version lockstep.
-- Availability of the *hmz-daemon* and *coganchor* programs of this release for
-  the current platform.
+- Availability of the *hmz-daemon*, *hmz-connector* and *coganchor* programs of
+  this release for the current platform.
 - Storage and runtime directories (*XDG_CONFIG_HOME*, *XDG_DATA_HOME*,
   *XDG_STATE_HOME*, *XDG_CACHE_HOME*, machine runtime directory) and
```

#### The packages looked for (unit 16)

```diff
 Checks cover:

-- Installed *hmz-* packages and optional extras (*tui*, *web*, *sdk*,
-  *connector-stdio*, *connector-tcp*, *connector-p2p*) and their version lockstep.
+- Installed packages of Humanize (*hmz*, *hmz-sdk*, and *hmz-web* and
+  *hmz-flowrt* where they are installed) and their version lockstep.
 - Availability of the *hmz-daemon*, *hmz-connector* and *coganchor* programs of
   this release for the current platform.
```

### `protocol/cli/hmz-connector.1.scd`

#### Where there is none (unit 12)
<!-- beyond the plan; approved with pull request 1827 -->

It holds until unit 16 removes the page.

```diff
 Unix-only controller (*hmz ctl*), surviving controller restarts.

-Where the *hmz-connector* binary is not installed, *hmz connector* writes an
-actionable GitHub Release install hint to standard error and exits 4.
+Where there is no *hmz-connector* of its version, a released *hmz* first fetches
+the programs of its release, as *hmz update --programs* does; where that fails,
+*hmz connector* writes an install hint to standard error and exits 4.

 *list*
```

### `protocol/cli/hmz-remote.1.scd`

#### Synopsis of `runners` (unit 16)

```diff
 *hmz remote ping* _NAME_
+
+*hmz remote runners* [*--running*]

 Every form also takes global options *-t*/*--target* _NAME_, *--json*,
```

#### What `runners` does (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the names of the fields under *--json* -->

```diff
 	latency in milliseconds. Exits 3 if the target cannot be reached or times
 	out.
+
+*runners*
+	Lists the detached runners of the controller *-t*/*--target* (*local* by
+	default): the workspace, slot, state, flow and task of each. Under *--json*,
+	writes one object whose *runners* is an array of objects with *workspace*,
+	*slot*, *pid*, *started*, *state*, *kind*, *flow*, *run*, *chat*, *task* and
+	*asking*.

 The *-t*/*--target* _NAME_ option of the commands that take it selects *local*
```

#### Options of `runners` (unit 16)

```diff
 	*show*: also dial the target and report status and version.

+*--running*
+	*runners*: list only the runners with an epic, a chat or a command going on.
+
 *-t*, *--target* _NAME_
-	Taken by every form, and not used, whatever _NAME_ is: the registry is
-	this machine's.
+	*runners*: the controller asked, *local* by default. Taken by every other
+	form, and not used there, whatever _NAME_ is: the registry is this machine's.

 *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
```

#### Exit status 3 (unit 16)

```diff
 *3*
-	*ping* or *show --connect*: target controller cannot be reached or timed
-	out.
+	*ping*, *show --connect* or *runners*: target controller cannot be reached
+	or timed out.

 *130*
```

#### Example of `runners` (unit 16)

```diff
 hmz remote ping box
 hmz run list -t box
+hmz remote runners -t box --running
```

### `protocol/cli/schemas/error.schema.json`

#### No code 501 (unit 16)
<!-- beyond the plan; approved with pull request 1827 -->

```diff
         "code": {
           "type": "integer",
-          "description": "The controller's error code where it answered one; 503 unreachable; 504 timeout; 501 required plugin/extra not installed; 400 usage error; 0 refused by the command itself."
+          "description": "The controller's error code where it answered one; 503 unreachable; 504 timeout; 400 usage error; 0 refused by the command itself."
         },
         "message": { "type": "string" }
```

### `protocol/cli/hmz-web.1.scd`

#### REMOVED, the whole page (unit 16)

It is no command of `hmz` any more. `protocol/web/hmz-web.1.scd`, which unit 9 adds, is the page of `hmz-web`; this one stays until here because `hmz web` does.

### `protocol/cli/hmz-connector.1.scd`

#### REMOVED, the whole page (unit 16)

`protocol/connector/hmz-connector.1.scd` is the page of `hmz-connector`.

### `protocol/cli/hmz-ctl.1.scd`

#### REMOVED, the whole page (unit 16)

`run`, `status` and `stop` are in `protocol/daemon/hmz-daemon.1.scd`, `runners` in `protocol/cli/hmz-remote.1.scd`.

### `protocol/cli/hmz-serve.1.scd`

#### REMOVED, the whole page (unit 16)

`serve` is in `protocol/daemon/hmz-daemon.1.scd`.

### `protocol/cli/hmz-service.1.scd`

#### REMOVED, the whole page (unit 16)

`service` is in `protocol/daemon/hmz-daemon.1.scd`.

## Outbound Effects Diff

### `protocol/cli/effects.yaml`

#### Header: `{pid}` (unit 12)

```diff
 # the one of its standard library.
 # {home:earlier} is each home of an earlier release: ${HOME}/.hmz, and the one ${HUMANIZE_HOME} names.
+# {pid} is the process that a daemon.json or the record of a runner (hosts/*.json) names.
 # The machine directory is ${XDG_RUNTIME_DIR}/hmz, or ${TMPDIR}/hmz-{uid} where that is not set.
 version: 1
```

#### `read`: which programs are in use, and the links (unit 12)

The files of the login service, which are read as well to keep the programs it names, are in the list already.

```diff
     - ${TMPDIR}/humanize-{uid}/nofolder/*/  # `hmz migrate`: whether one that an epic names is there
     - ${TMPDIR}/hmz-????????/  # `hmz migrate`: the same, of an older release
+    - /proc/{pid}/exe  # which programs the daemon or a runner that runs was started from
+    - ${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # which runners run
+    - ${TMPDIR}/hmz-{uid}/hosts/*.json
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # whether each is a link to the programs of a release, or something of the user's
     - ssh:${XDG_RUNTIME_DIR}/hmz/daemon.json  # on the host of an ssh route, by its probe
     - ssh:{route:tmp}/hmz-{uid}/daemon.json
```

#### `create`: the links (unit 12)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of `${HOME}/.local/bin/` -->

```diff
     - "${XDG_DATA_HOME}{,/hmz}/"  # `hmz migrate`; and parent directories
     - "${XDG_DATA_HOME}/hmz/programs/**"  # the programs of its own release, first beside where they are put
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # links to the programs of its release, where nothing but such a link is there
+    - ${HOME}/.local/bin/  # where there is none, for those links
     - "${XDG_DATA_HOME}/hmz/{ai,flows,flowverses,identity,providers}{,/**}"  # `hmz migrate`, each where there is none: the earlier one
     - "${XDG_DATA_HOME}/hmz/{chats,epics}{,/**}"  # `hmz migrate`: each earlier chat and run that is not there
```

#### `delete`: the links (unit 12)

```diff
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.new  # where writing it fails
     - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
+    - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # such a link to the programs of another release
     - ${XDG_STATE_HOME}/hmz/.migration.json.*.new  # `hmz migrate`, and the check for it as hmz starts: where writing it fails, or a killed one left it
     - "${XDG_CONFIG_HOME}/hmz/.hmz-migrate-*{,/**}"  # `hmz migrate`: once what is in it is in place, or could not be
```

#### The login service is another program's (unit 16)

```diff
@@
 filesystem:
   read:
-    - ${XDG_RUNTIME_DIR}/  # service install and doctor check whether this directory can locate the controller
+    - ${XDG_RUNTIME_DIR}/  # doctor checks whether this directory can locate the controller
     - ${XDG_STATE_HOME}/hmz/**
     - ${XDG_DATA_HOME}/hmz/**
@@
     - ${TMPDIR}/hmz-{uid}/daemon.log
     - "{arg:destination}"  # the archive `hmz run export` writes, mode 0600
-    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist  # `hmz service install`
-    - ${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service
     - ${XDG_STATE_HOME}/hmz/migration.json  # `hmz migrate`, and the check for it as hmz starts: renamed over from `.migration.json.*.new`
     - "${XDG_DATA_HOME}/hmz/{chats,epics}/*/.hmz-migrate-*/*/{chat.jsonl,epic.jsonl}"  # `hmz migrate`: the copy of a record is marked as history before it is put in place
@@
     - "{arg:dir}/hmz/"
     - "{arg:dir}/hmz/.*.new"
-    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
-    - ${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service
     - ${SSLKEYLOGFILE}
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.lock  # empty, mode 0600, made by the first that writes settings.toml and never removed
@@
     - "{arg:dir}/hmz/reference.md"
     - "{arg:dir}/hmz/"
-    - ${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist  # `hmz service uninstall`
-    - ${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.new  # where writing it fails
     - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
@@
     - "${HOME}/Library/Application Support/ai.humanfia.humanize{,/**}"  # `hmz migrate`, on macOS: the desktop app's data copied
     - ${HOME}/.config/systemd/user/{hmz-daemon.service,default.target.wants/hmz-daemon.service}  # `hmz migrate`: an earlier service, where the user's systemd looks elsewhere now
-  tmpdir: true  # service install probes the effective temporary directory when the machine directory uses it; and Python tries it as `hmz migrate`, or the check for it as hmz starts, looks for earlier workspaces there
+  tmpdir: true  # Python tries it as `hmz migrate`, or the check for it as hmz starts, looks for earlier workspaces there

 network:
```

#### `env`: nothing handed to a service (unit 16)

```diff
@@
     - CI
     - HMZ_PYTHON  # where it is set already, handed on as it is
-    - HUMANIZE_HOME  # an earlier home, for `hmz migrate` to find and `hmz service` to hand on to the daemon it installs; nothing is kept there
+    - HUMANIZE_HOME  # an earlier home, for `hmz migrate` to find; nothing is kept there
     - XDG_CONFIG_HOME
     - XDG_DATA_HOME
@@
   write:
     - HMZ_PYTHON_FOUND  # on the daemon or connector it starts, where `HMZ_PYTHON` is not set
-    # The installation snapshot, including unsets, passed to `hmz serve` by its service manager.
-    - XDG_CONFIG_HOME
-    - XDG_DATA_HOME
-    - XDG_STATE_HOME
-    - XDG_CACHE_HOME
-    - XDG_RUNTIME_DIR
-    - TMPDIR
+    - TMPDIR  # on the daemon it starts
     - TEXTUAL_DISABLE_KITTY_KEY
     - UV_NO_MODIFY_PATH  # when bootstrapping hmz on an ssh host
```

#### `exec`: what the commands that moved started (unit 16)

```diff
@@
 subprocess:
   exec:
-    - "{python}"  # `hmz update`; and, on Linux, what a connector of `hmz serve` is started through, so that it ends with it
-    - hmz-daemon  # the local controller, on demand, by `hmz ctl` and by `hmz serve`
-    - hmz-connector  # standalone Rust connector invoked by `hmz connector`, `hmz serve`, and `p2p` route dialing
+    - "{python}"  # `hmz update`
+    - hmz-daemon  # the local controller, on demand; and what `hmz serve` becomes
+    - hmz-connector  # a `p2p` route; `--version`; and what `hmz connector stdio` becomes
     - ssh
     - wsl.exe
-    - launchctl
-    - systemctl  # `hmz service`, `hmz doctor`; and `hmz migrate`, and the check for it as hmz starts: where the user's systemd looks
+    - launchctl  # `hmz doctor`
+    - systemctl  # `hmz doctor`; and `hmz migrate`, and the check for it as hmz starts: where the user's systemd looks
     - uv  # `hmz update`; and on an ssh host, the install: `uv tool install`, and `uv tool uninstall` for a release too old to be reached
     - pipx
-    - /bin/sh  # on an ssh host: probing and bootstrapping hmz; there, or in a WSL distribution: the carrier of a route; and what a service starts `hmz serve` through
+    - /bin/sh  # on an ssh host: probing and bootstrapping hmz; there, or in a WSL distribution: the carrier of a route
     # What its own scripts start on the host of an ssh route, and the carrier there or in a WSL distribution:
     - ${SHELL}  # in that carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
@@
     - "stdio://{ssh,wsl.exe,hmz-connector}"  # invokes `hmz connector stdio` on remote host or local `hmz-connector`
     - unix://{route:path}  # a target's socket a `unix:` route names
-    - signal://SIGTERM  # stopping supervised processes or ssh carriers; and, on Linux, by the kernel to a connector whose `hmz serve` is gone
+    - signal://SIGTERM  # stopping ssh carriers
     - signal://SIGKILL  # forceful termination after timeout
     - signal://0  # liveness check for local controller PID
```

#### `read`, `create` and `delete` on a machine it provisions (unit 22)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of the directories themselves -->

```diff
@@
     - ssh:${XDG_RUNTIME_DIR}/hmz/daemon.json  # on the host of an ssh route, by its probe
     - ssh:{route:tmp}/hmz-{uid}/daemon.json
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # on the host of an ssh route or in a WSL distribution: which programs are there
+    - ssh:/proc/{pid}/exe  # there: which programs the daemon or a runner that runs was started from
+    - ssh:${XDG_RUNTIME_DIR}/hmz/hosts/*.json  # there: which runners run
+    - ssh:{route:tmp}/hmz-{uid}/hosts/*.json
+    - ssh:${XDG_CONFIG_HOME}/systemd/user/hmz-daemon.service  # there: which programs the login service names
+    - ssh:${HOME}/Library/LaunchAgents/ai.humanfia.hmz.daemon.plist
+    - "ssh:${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # there: to which programs such a link leads, where that service names it
   write:
     - ${XDG_CONFIG_HOME}/hmz/settings.toml  # remote target registry under its lock
@@
     - "${XDG_DATA_HOME}{,/hmz}/"  # `hmz migrate`; and parent directories
     - "${XDG_DATA_HOME}/hmz/programs/**"  # the programs of its own release, first beside where they are put
+    - "ssh:${XDG_DATA_HOME}{,/hmz,/hmz/programs}/"  # there: the directories they go in, where there are none
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # there: the programs of its own release, first beside where they are put
     - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # links to the programs of its release, where nothing but such a link is there
     - ${HOME}/.local/bin/  # where there is none, for those links
     - "${XDG_DATA_HOME}/hmz/{ai,flows,flowverses,identity,providers}{,/**}"  # `hmz migrate`, each where there is none: the earlier one
@@
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.*.new  # where writing it fails
     - "${XDG_DATA_HOME}/hmz/programs/**"  # those of earlier releases, and what a fetch that did not end well left
+    - ssh:${XDG_DATA_HOME}/hmz/programs/**  # there: those of earlier releases, and what an install that did not end well left
     - "${HOME}/.local/bin/{hmz-daemon,hmz-connector}"  # such a link to the programs of another release
     - ${XDG_STATE_HOME}/hmz/.migration.json.*.new  # `hmz migrate`, and the check for it as hmz starts: where writing it fails, or a killed one left it
```

#### `outbound`: no installer of uv (unit 22)

```diff
     - tcp://{route:host}:{route:port}  # TLS 1.3, the target's secret as external PSK
     - ssh://{route:host}:*  # an ssh route; probe; bootstrap
-    - https://astral.sh:443/uv/0.13.17/install.sh  # fetched by the ssh host when bootstrapping hmz
-    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the ssh host when bootstrapping hmz
+    - https://github.com:443/humanfia/humanize/releases/download/*  # the programs of its own release, and where GitHub redirects them; also fetched by the host of an ssh route or a WSL distribution
     - "https://{proxy:url}"  # by sentry-sdk, for a report; and to fetch the programs of its release
     - "http://{proxy:url}"
```

#### `env`: no install by uv (unit 22)

```diff
     - TMPDIR  # on the daemon it starts
     - TEXTUAL_DISABLE_KITTY_KEY
-    - UV_NO_MODIFY_PATH  # when bootstrapping hmz on an ssh host
     - PATH
     - LC_ALL
```

#### `exec` and `ipc`: programs alone on the machine there (unit 22)

```diff
     - "{python}"  # `hmz update`
     - hmz-daemon  # the local controller, on demand; and what `hmz serve` becomes
-    - hmz-connector  # a `p2p` route; `--version`; and what `hmz connector stdio` becomes
+    - hmz-connector  # a `p2p` route; `--version`; what `hmz connector stdio` becomes; and on the host of an ssh route or in a WSL distribution: the probe, and the carrier
     - ssh
     - wsl.exe
     - launchctl  # `hmz doctor`
     - systemctl  # `hmz doctor`; and `hmz migrate`, and the check for it as hmz starts: where the user's systemd looks
-    - uv  # `hmz update`; and on an ssh host, the install: `uv tool install`, and `uv tool uninstall` for a release too old to be reached
+    - uv  # `hmz update`
     - pipx
-    - /bin/sh  # on an ssh host: probing and bootstrapping hmz; there, or in a WSL distribution: the carrier of a route
-    # What its own scripts start on the host of an ssh route, and the carrier there or in a WSL distribution:
-    - ${SHELL}  # in that carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
-    - curl  # the install: uv's installer, where that host has no uv
-    - env  # in that carrier: a clean shell, for csh and tcsh
-    - getconf  # the probe: a Mac's own temporary directory; in that carrier: the standard search path, for csh and tcsh
+    - /bin/sh  # on the host of an ssh route or in a WSL distribution: probing it, installing the programs of this release, and the carrier of a route
+    # What its own scripts start on the host of an ssh route or in a WSL distribution: the probe, the install of the programs of this release, and the carrier of a route:
+    - ${SHELL}  # the carrier: the login shell there, -lc, or for csh and tcsh -l with a command on stdin
+    - cat  # the install: an archive sent over the channel, where that host cannot fetch one
+    - chmod  # the install
+    - curl  # the install: the archive
+    - env  # the carrier: a clean shell, for csh and tcsh
+    - getconf  # the probe: a Mac's own temporary directory; the carrier: the standard search path, for csh and tcsh
+    - gzip  # the install: started by tar
     - head  # the probe
-    - hmz  # the probe: which version is there, and whether it has a connector; the install: whether the new one has, and `hmz update --programs`; in that carrier: `hmz connector stdio`
+    - hmz  # the probe: whether an earlier release alone is there; the carrier: `hmz connector stdio` of such a release
     - id  # the probe: who the user is there
-    - mktemp  # in that carrier: a private file, for csh and tcsh
-    - ps  # the probe: whether the daemon it found still runs
-    - rm  # in that carrier: that file
+    - ls  # the probe, and removing the programs of earlier releases
+    - mkdir  # the install: the programs directory
+    - mktemp  # the install: a directory to unpack in; the carrier: a private file, for csh and tcsh
+    - mv  # the install: that directory, put in its place whole
+    - ps  # the probe: whether the daemon it found still runs; there and here, what it was started from where there is no /proc
+    - readlink  # the probe: what the daemon there was started from
+    - rm  # the install: what is left of it, and the programs of earlier releases; the carrier: that file
     - sed  # the probe
-    - sh  # the probe and the install, by this name; and uv's installer, piped to it
+    - sh  # the probe and the install, by this name
+    - sha256sum  # the install: whether the archive is the release's
+    - shasum  # the same, on a Mac
     - tail  # the probe
-    - wget  # the install: the same installer, where that host has no curl
+    - tar  # the install: the archive unpacked
+    - uname  # the probe: which build that machine takes
+    - wget  # the install: the archive, where that host has no curl
   ipc:
     - unix://${XDG_RUNTIME_DIR}/hmz/daemon.sock
     - unix://${TMPDIR}/hmz-{uid}/daemon.sock
-    - "stdio://{ssh,wsl.exe,hmz-connector}"  # invokes `hmz connector stdio` on remote host or local `hmz-connector`
+    - "stdio://{ssh,wsl.exe,hmz-connector}"  # `hmz-connector stdio` there, or here for a `p2p` route
     - unix://{route:path}  # a target's socket a `unix:` route names
     - signal://SIGTERM  # stopping ssh carriers
```

#### `env`: no Python named to the daemon (unit 30)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the line of `HMZ_PYTHON` -->

```diff
@@
   read:
     - CI
-    - HMZ_PYTHON  # where it is set already, handed on as it is
     - HUMANIZE_HOME  # an earlier home, for `hmz migrate` to find; nothing is kept there
     - XDG_CONFIG_HOME
@@
     - SSLKEYLOGFILE  # by urllib3, under sentry-sdk
   write:
-    - HMZ_PYTHON_FOUND  # on the daemon or connector it starts, where `HMZ_PYTHON` is not set
     - TMPDIR  # on the daemon it starts
     - TEXTUAL_DISABLE_KITTY_KEY
```

## ADDED Requirements

### Requirement: REQ-CLI-020 Daemons through the SDK alone (unit 10)

The CLI SHALL dial, start, provision and register daemons through the public members of `hmz.sdk` alone.

<!-- The first scenario needs `hmz` to be one package: unit 16 applies it and unit 10 the rest. -->

#### Scenario: Installed with the SDK alone (unit 16)
- **GIVEN** a Python environment with `hmz`, `hmz-sdk` and what those need from elsewhere, no other package of Humanize, and a running daemon
- **WHEN** `hmz run list` is executed
- **THEN** it lists the epics of the workspace and exits with status `0`

#### Scenario: An SDK that reaches nothing
- **GIVEN** an `hmz.sdk` whose `Client.local` raises `OSError`, and a running daemon
- **WHEN** `hmz run list` is executed
- **THEN** it opens no connection to that daemon and exits with status `3`

### Requirement: REQ-CLI-021 Two commands that older callers use (unit 16)

WHEN invoked as `hmz connector stdio` or `hmz serve`, the CLI SHALL become `hmz-connector stdio` or `hmz-daemon serve` of its version, as the same process and with the same arguments, but for `--no-color`, `-q`, `--quiet`, `-v` and `--verbose` of the first, which it drops.

#### Scenario: A client of an earlier release over ssh
- **GIVEN** this release's `hmz` on the host of an `ssh` route
- **WHEN** a client of an earlier release runs `hmz connector stdio` there
- **THEN** the first line on `stdout` is `{"hmz":"stdio/1"}`, and the session goes on after it

#### Scenario: Options that hmz-connector does not take
- **GIVEN** the programs of this release, and a running daemon
- **WHEN** `hmz connector stdio --no-color -q --route unix:` is executed
- **THEN** `hmz-connector stdio --route unix:` runs, and the first line on `stdout` is `{"hmz":"stdio/1"}`

#### Scenario: A login service of an earlier release
- **GIVEN** a systemd user unit that runs `hmz serve`
- **WHEN** systemd starts it
- **THEN** `hmz-daemon serve` runs under the main process ID of that unit

#### Scenario: No such program
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** a released `hmz`, no programs, and no way to GitHub
- **WHEN** `hmz serve` is executed
- **THEN** it says why on `stderr` and exits with status `4`

### Requirement: REQ-CLI-022 A forward says so (unit 16)

WHEN invoked as `hmz connector stdio` or `hmz serve`, the CLI SHALL write to `stderr`, before that program runs, one line that names the program to run in its place and says that the next minor release has this command no more.

#### Scenario: The line of a forward
- **GIVEN** the programs of this release
- **WHEN** `hmz connector stdio` is executed
- **THEN** the first line on `stderr` names `hmz-connector stdio`, and no byte of it is on `stdout`

### Requirement: REQ-CLI-023 Commands that moved (unit 16)

WHEN invoked with `web`, `ctl`, `service`, or `connector` followed by anything but `stdio`, the CLI SHALL write to `stderr` the command line that does the same now, start nothing, and exit with status `2`.

#### Scenario: The web interface
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "and `uv tool install hmz-web`" -->
- **GIVEN** no `hmz-web` on `PATH`
- **WHEN** `hmz web --port 8080` is executed
- **THEN** `stderr` names `hmz-web` and `uv tool install hmz-web`, and the CLI exits with status `2`

#### Scenario: The runners of a controller
- **WHEN** `hmz ctl runners -t box` is executed
- **THEN** `stderr` names `hmz remote runners`, and the CLI exits with status `2`

#### Scenario: A program that is not on PATH
<!-- beyond the plan; approved with pull request 1827 -->
- **GIVEN** the programs of this release, and no `hmz-daemon` on `PATH`
- **WHEN** `hmz ctl stop` is executed
- **THEN** `stderr` names `stop` after the absolute path of that `hmz-daemon`, and no daemon is stopped

### Requirement: REQ-CLI-024 Runners of a controller (unit 16)

WHEN `hmz remote runners` is executed, the CLI SHALL write each detached runner that the controller `-t` names holds, and with `--running` only those with an epic, a chat or a command going on.

#### Scenario: One runner of two is at work
- **GIVEN** a controller `box` with two runners, one of which runs an epic
- **WHEN** `hmz remote runners -t box --running --json` is executed
- **THEN** `stdout` holds one JSON document whose `runners` has that one runner alone

#### Scenario: An unreachable controller
- **GIVEN** a registered target `box` that cannot be reached
- **WHEN** `hmz remote runners -t box` is executed
- **THEN** the CLI exits with status `3`

### Requirement: REQ-CLI-025 Programs by their names (unit 12)

WHEN the CLI has put the programs of its release on this machine, the CLI SHALL make `hmz-daemon` and `hmz-connector` in `${HOME}/.local/bin/` links to them, but leave whatever is there by that name and is no link into `${XDG_DATA_HOME}/hmz/programs/`.

#### Scenario: A later release
- **GIVEN** those links to the programs of release A
- **WHEN** the programs of release B are fetched
- **THEN** both links lead to those of B

#### Scenario: A program of the user's own
- **GIVEN** a file `${HOME}/.local/bin/hmz-daemon` that is no such link
- **WHEN** the programs are fetched
- **THEN** that file is as it was

## MODIFIED Requirements

### Requirement: REQ-CLI-014 The commands a page names (unit 16)

The commands that `hmz` takes, and the options of each, SHALL be those that the synopses of the pages under `protocol/cli` name, and the two forwards of REQ-CLI-021.

#### Scenario: A command and an option of a synopsis
- **GIVEN** the synopses of the pages under `protocol/cli`
- **WHEN** each command is given each option its synopsis names
- **THEN** none is refused as an unknown command or as an unrecognized argument

#### Scenario: A command in no synopsis
- **GIVEN** the commands that `hmz help --json` lists
- **WHEN** each is looked for in the synopses of the pages
- **THEN** each is found, and neither `connector` nor `serve` is among them

#### Scenario: A target given to a command on the registry
- **GIVEN** a registry without a target named `nosuch`
- **WHEN** the user runs `hmz remote list -t nosuch`
- **THEN** it writes what `hmz remote list` writes, and exits with 0

#### Scenario: An epic started without a task
- **GIVEN** a flow `demo` that is installed
- **WHEN** the user runs `hmz run start demo`
- **THEN** an epic of `demo` starts, and its task is empty

### Requirement: REQ-CLI-017 Programs of its release (unit 12)

WHEN a released `hmz` is to update, or to start this machine's daemon or `hmz-connector`, and finds no such program of its version, the CLI SHALL fetch the archive for this machine from that version's GitHub release into `${XDG_DATA_HOME}/hmz/programs/<version>/`.

#### Scenario: Nothing there yet
- **GIVEN** a released `hmz` and no programs
- **WHEN** `hmz update --programs` is executed
- **THEN** `hmz-daemon`, `hmz-connector` and four builds of `coganchor` are in that directory
- **AND** the command exits with status `0`

#### Scenario: There already
- **GIVEN** the programs are there
- **WHEN** it is executed again
- **THEN** nothing is fetched
- **AND** the command exits with status `0`

#### Scenario: A checkout
- **GIVEN** `hmz` run from a checkout
- **WHEN** a command needs the daemon
- **THEN** nothing is fetched

### Requirement: REQ-CLI-018 An archive that is not the release's (unit 12)

IF the SHA-256 of a fetched archive is not the one the installed `hmz-sdk` states for it, THEN the CLI SHALL unpack nothing of it, leave the programs directory as it was, and exit with a non-zero status.

#### Scenario: One byte changed
- **GIVEN** an archive with one byte changed
- **WHEN** `hmz update --programs` fetches it
- **THEN** no directory of that version exists
- **AND** the command exits with status `1`

### Requirement: REQ-CLI-019 Programs of earlier releases (unit 12)

WHEN the CLI has fetched the programs of a release, the CLI SHALL remove those of every other release but the one fetched last before it and those that REQ-SDK-021 keeps.

#### Scenario: The third release
- **GIVEN** the programs of releases A and B, fetched in that order, and no daemon, flow runner or login service that uses those of A
- **WHEN** those of C are fetched
- **THEN** those of B and C are there and those of A are not

#### Scenario: A daemon of the first release still runs
- **GIVEN** the programs of releases A and B, fetched in that order, and a running daemon that was started from those of A
- **WHEN** those of C are fetched
- **THEN** those of A, B and C are there

## REMOVED Requirements

### Requirement: REQ-CLI-011 Python of a daemon it starts (unit 30)

- **Reason:** The daemon keeps a Python environment of its own for drivers and for flows (REQ-DAEMON-018, REQ-DAEMON-017).
- **Migration:** Nobody has to name a Python. A flow that needs a package names it in `dependencies` of its `hmz.toml`; `HMZ_PYTHON` names a Python of the user's.

### Requirement: REQ-CLI-012 Connectors end with hmz serve (unit 16)

- **Reason:** `serve` is a command of `hmz-daemon` now, and REQ-DAEMON-082 says the same of it.
- **Migration:** `hmz-daemon serve` in place of `hmz serve`.

## MODIFIED Invariants

### Invariant: INV-CLI-002 Exit code contract fidelity (unit 16)

- **Category:** `boundary`
- **Verification:** `pbt`

The CLI SHALL exit exclusively with exit status codes documented in the invoked command's man page under `protocol/cli/hmz*.1.scd` or, for a command that moved, in `protocol/cli/hmz.1.scd`.

### Invariant: INV-CLI-003 Deprecation warning stream isolation (unit 16)

- **Category:** `format`
- **Verification:** `contract`

The CLI SHALL write what it says of `hmz runtime`, of a forward and of a command that moved exclusively to `stderr` and never to `stdout`, save the error document of `--json`.
