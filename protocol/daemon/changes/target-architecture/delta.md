# Delta: target-architecture (daemon)

<!--
Each clause and each item ends with the number of the unit of work that applies it: "(unit N)". The unit takes the
mark off as it applies the text to `protocol/daemon/`, and takes the text out of this file in the same pull request.
Items are in the order of the units. The text an item replaces is the one that is there once the units before it were
applied; units 14 and 15, and units 17, 18, 19 and 21, may be applied in any order among themselves.
A `diff` block holds whole lines; the ones that begin with a space are there already and stay.
-->

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** Give a flow what it imports beyond the standard library and `hmz-flowrt`, `hmz.sdk` among it, by the new field `dependencies` of its `hmz.toml`, or have `HMZ_PYTHON` name a Python that has it and `hmz-flowrt`. Run `hmz-daemon fetch` while there is a network where a first driver or flow is to be used without one. Set `HMZ_PYTHON`, a Python of 3.13 or later, in place of `HMZ_PYTHON_FOUND`, which is read no more. Call `hmz-daemon run`, `status`, `stop`, `serve` and `service` in place of `hmz ctl`, `hmz serve` and `hmz service`. No method, parameter, result or error code of the wire changes, and its version stays `4.16.0`.

## Inbound Contract Diff

### `protocol/daemon/hmz-daemon.1.scd`

- `DESCRIPTION`, the item of a format 0 flow (unit 15)

````diff
 - a flow of *format = "0"*: the Python worker *hmz.flows.worker* of
-  *hmz-flowrt*;
+  *hmz-flowrt*, started through the coganchor controller on this machine as on
+  any other;
````

- `FINDING PYTHON`, its first sentence (unit 15)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
-Flows of *format = "0"*, and the drivers the Python host runs, need a Python
+What a flow of *format = "0"* declares is asked, and the drivers the Python host
+runs are run, on a Python
 interpreter with both *hmz-flowrt* and *hmz-drivers* installed. *hmz-daemon*
````

- `FINDING PYTHON`, at its end (unit 15)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
 driver is refused, saying which interpreters were tried.

+A flow of *format = "0"* runs in an environment of its own under
+_~/.cache/hmz/flow-workers/_, on the machine of its _flow_env_, with *hmz-flowrt*
+of this release and what the flow's _dependencies_ name. On this machine, an
+*HMZ_PYTHON* that has *hmz-flowrt* is used for it as it is.
+
 # OPTIONS
````

- `ENVIRONMENT`, *HOME*, *PATH* (unit 15)

````diff
-	locating *coganchor*, *hmz-connector*, *git*, *hmz* and *format = "1"* plugin
-	executables.
+	locating *coganchor*, *hmz-connector*, *git*, *hmz*, *uv*, *python3* and
+	*format = "1"* plugin executables.
````

- `FILES`, _MDIR_/flow-\*.sock (unit 15)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
-	Mode-0600 socket for one flow worker on this machine, removed with it: a
-	runner's for an epic, the daemon's to ask what a flow declares, or of one
-	started ahead.
+	Mode-0600 socket for one flow worker on this machine, removed with it: the
+	daemon's to ask what a flow declares, or of one started ahead.
````

- `FILES`, _MDIR_/coganchor.sock (unit 15)

````diff
-	The *coganchor controller* every other machine and every fence is reached
-	through; started where none runs.
+	The *coganchor controller* every other machine, every fence and every flow
+	worker is reached through; started where none runs.
````

- `FILES`, ~/.cache/hmz/flow-workers/_DIGEST_/ (unit 15)

````diff
-	On the machine of a remote _flow_env_: the Python environment of its flow
-	workers, kept for the next one with the same digest, and beside it the files
-	of the flows they run.
+	On the machine of a _flow_env_, this one or another: the Python environment
+	of its flow workers, kept for the next one with the same digest, and beside
+	it, on another machine, the files of the flows they run.
````

- `SYNOPSIS`, after `service` (unit 17)

````diff
 *hmz-daemon* *service* (*install* | *uninstall* | *status*) [*--json*]
+
+*hmz-daemon* *fetch*
````

- `DESCRIPTION`, the item of a format 0 driver (unit 17)

````diff
-- an env driver or a harness driver of *format = "0"*, and each of Humanize's
-  own: the Python host *hmz.drivers* of *hmz-drivers*.
+- an env driver or a harness driver of *format = "0"*, each of Humanize's own
+  among them: Humanize's Python driver host.
````

- `DESCRIPTION`, after the item *service* (unit 17)

````diff
 	*pid* and *path*.

+*fetch*
+	Brings Humanize's own drivers of this release, the Python environment they
+	run in and that of a flow without _dependencies_, where they are not there,
+	and writes the directory of the drivers to standard output. The daemon
+	fetches the drivers in the background as it starts, and brings each of the
+	three where a call needs it. A build of a checkout fetches no drivers and
+	names its own _packages/hmz-drivers_.
+
 *daemon*
````

- `FINDING PYTHON` becomes `DRIVERS` and `PYTHON`; the paragraph of unit 15 stays as the last of `PYTHON` (unit 17)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: "A fetch is given up after 900 seconds." -->

````diff
-# FINDING PYTHON
+# DRIVERS

-What a flow of *format = "0"* declares is asked, and the drivers the Python host
-runs are run, on a Python
-interpreter with both *hmz-flowrt* and *hmz-drivers* installed. *hmz-daemon*
-uses the first one that has them out of:
+Humanize's own drivers are the packages in _packages/hmz-drivers/_ of
+https://github.com/humanfia/humanize at the tag *v*_VERSION_. *hmz-daemon* fetches
+them with *git*, or as an archive where *git* cannot, into
+_DATA_/drivers/_VERSION_/, and takes them only where their content has the
+SHA-256 it was built with. A fetch is given up after 900 seconds. The drivers of
+the release before, and of any that still runs, are kept. Without them the
+daemon serves all the same: only what needs one is refused, saying why.

-. the absolute path *HMZ_PYTHON* names, tried alone where it is set;
-. the absolute path *HMZ_PYTHON_FOUND* names, tried alone where it is set;
-. _python3_ in the directory *hmz-daemon* itself is in;
-. _python3_ in the directory the *hmz* found on *PATH* is in, once every
-  symbolic link to it is followed, as *uv tool install* leaves one.
+# PYTHON

-It hands the one it found to its runners in *HMZ_PYTHON_FOUND*, and to nothing
-else. Where there is none,
-the daemon starts and serves all the same: only what needs a Python flow or
-driver is refused, saying which interpreters were tried.
+A driver of *format = "0"* runs in a Python environment *hmz-daemon* makes under
+_DATA_/python/, from the lock file among its drivers, with *uv* or, where there
+is none, with *python3 -m venv* and *pip*, and from archives alone whose SHA-256
+that file states. It stands on a Python of 3.13 or
+later: the one *HMZ_PYTHON* names; else one *uv* has or fetches; else the first
+_python3_ on *PATH*.
````

- `EXIT STATUS`, *1* (unit 17)

````diff
-	service to uninstall, another system, or the service manager failed.
+	service to uninstall, another system, or the service manager failed. *fetch*:
+	it could not be fetched, or is not the release's.
````

- `ENVIRONMENT`, *HOME*, *PATH* (unit 17)

````diff
-	locating *coganchor*, *hmz-connector*, *git*, *hmz*, *uv*, *python3* and
+	locating *coganchor*, *hmz-connector*, *git*, *uv*, *python3* and
````

- `ENVIRONMENT`, *HMZ_PYTHON* (unit 17)

````diff
-	The absolute path of the Python interpreter that flows and drivers run on.
-	Only the user sets it, and what runs under the daemon has it as the daemon
-	does. Unset, it is searched for: see *FINDING PYTHON*.
+	The absolute path of a Python of 3.13 or later: what the environment of the
+	drivers is made on and, where it has *hmz-flowrt*, what flows on this machine
+	run on. Only the user sets it, and what runs under the daemon has it as the
+	daemon does. See *PYTHON*.
````

- `FILES`, after _DATA_/flows/ (unit 17)

````diff
 _DATA_/flows/, _DATA_/flowverses/, _DATA_/envdrivers/, _DATA_/harnessdrivers/
 	What is installed on this machine, a directory for each.
+
+_DATA_/drivers/_VERSION_/
+	Humanize's own drivers of a release.
+
+_DATA_/python/_DIGEST_/
+	The Python environment drivers run in.
````

- `EXAMPLES` (unit 17)

````diff
-Run flows and drivers on a Python of your own choosing:
+Have drivers stand on a Python of your own choosing:
````

- `FILES`, _MDIR_/coganchor.sock (unit 18)

````diff
-	The *coganchor controller* every other machine, every fence and every flow
-	worker is reached through; started where none runs.
+	The *coganchor controller* every other machine, every fence, every flow worker
+	and every coding agent is reached through; started where none runs.
````

- `ENVIRONMENT`, *HMZ_FLOW_CALLBACK*: coganchor sets it (REQ-COGANCHOR-011) (unit 21)

````diff
-*HMZ_FLOW_CALLBACK*
-	Never read. Set for a flow worker to its token and the socket it calls back
-	on, _TOKEN_:_SOCKET_.
-
````

- `FILES`, _MDIR_/flow-\*.sock (unit 21)

````diff
-_MDIR_/flow-\*.sock
-	Mode-0600 socket for one flow worker on this machine, removed with it: the
-	daemon's to ask what a flow declares, or of one started ahead.
-
````

- `DESCRIPTION`, *run* (unit 30)

````diff
-	keeping its own *XDG_\** locations, *HUMANIZE_HOME*, *HMZ_PYTHON* and
-	*HMZ_PYTHON_FOUND*; a shell
+	keeping its own *XDG_\** locations, *HUMANIZE_HOME* and *HMZ_PYTHON*; a shell
 	that has not answered within 5 seconds, or fails, leaves its own environment
````

- `ENVIRONMENT`, *HMZ_PYTHON_FOUND* (unit 30)

````diff
-*HMZ_PYTHON_FOUND*
-	The same, as filled in where the user named none: by the client that starts
-	the daemon, to its own Python, and by *hmz-daemon* for its runners. Handed
-	to nothing else.
-
````

### `protocol/daemon/openrpc.json`

Texts of descriptions alone.

- `envdrivers.install` and `harnessdrivers.install`, `description`: replace `` Dependencies are installed by `uv pip install --target` for the daemon's Python `` by `` Dependencies are installed by `uv pip install --target`, or by `pip install --target` where there is no `uv`, for the daemon's Python `` (unit 5)

- `envdrivers.install` and `harnessdrivers.install`, `description`, what is 400: replace `uv not on PATH, or a fetch or install that fails` by `or a fetch or install that fails` (unit 5)

- `envdrivers.list`, `description`: replace `` `builtin` (shipped in hmz) `` by `` `builtin` (Humanize's own, drivers/<version>/ of the data directory, or packages/hmz-drivers/ of a checkout; a harness driver there is passed over unsaid) `` (unit 17)

- `harnessdrivers.list`, `description`: replace `` `builtin` (shipped in hmz, every harness of hmz's own) `` by `` `builtin` (Humanize's own, drivers/<version>/ of the data directory, or packages/hmz-drivers/ of a checkout; an env driver there is passed over unsaid) `` (unit 17)

- `flows.backends`, `description`: replace `adding {cli: what is missing and the command that adds it}` by `adding {cli: what is missing and, where the daemon does not install it itself, how to install the CLI; never a command that changes the daemon's own Python environment}` (unit 17)
  <!-- beyond the plan; approved with pull request 1827 -->

### `protocol/daemon/schemas/settings.schema.json`

- `connector`, `description`: replace `Absent, or naming no file: the one on PATH.` by `` Absent, or naming no file: the one beside the program, else the one of its own version in `${XDG_DATA_HOME}/hmz/programs/<version>/`, else the first of its own version on PATH. `` (unit 12)
  <!-- beyond the plan; approved with pull request 1827 -->

## Outbound Effects Diff

### `protocol/daemon/effects.yaml`

- header, at its end (unit 7)

````diff
+# {flow:dependency} is what an entry of a flow's `dependencies` names by a URL.
 version: 1
````

- `network.outbound` (unit 7)

````diff
+    - "git+https://{flow:dependency}"  # by `uv` or `pip`: what a flow's `dependencies` name by a URL
+    - "https://{flow:dependency}"
     - "git+https://{settings:backup}"  # each backup target
````

- header, at its end (unit 14)

````diff
+# {harness:argv} is the command line a harness driver asks for by process.start or process.run, and
+# {harness:env} a variable it sets there.
 version: 1
````

- `env.read` (unit 14)

````diff
     # dynamic env var pattern: {account:variables} # the variables the ways in of each harness name, an account's `env`
+    # dynamic env var pattern: {self:variable} # this process's whole environment, which a CLI is given less what its account hushes
````

- `env.write` (unit 14)

````diff
     - HMZ_PYTHON  # the caller's, kept when importing the login environment
+    # dynamic env var pattern: {account:variables} # set in a CLI from its account; every other of its kind removed
+    # dynamic env var pattern: {harness:env} # set in a CLI as its driver asks
````

- `subprocess.exec`, the comment of `coganchor`: replace `# the controller, for every other machine` by `# the controller, for every program a harness driver asks for, every other machine` (unit 14)

- `subprocess.exec` (unit 14)

````diff
+    - "{harness:argv}"  # through the controller: the CLI of a turn, and what else a harness driver asks for
     - env  # serve reads NUL-delimited exports, and a csh/tcsh stdio carrier starts a clean shell
````

- header, `{uv:index}` (unit 15)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: `PIP_INDEX_URL` -->

````diff
-# {uv:index} a package index uv's own configuration (uv.toml, UV_INDEX_URL) names.
+# {uv:index} a package index uv's or pip's own configuration (uv.toml, pip.conf, UV_INDEX_URL, PIP_INDEX_URL) names.
````

- header, at its end (unit 15)

````diff
+# {python:flows} is the Python a flow worker runs on.
 version: 1
````

- `filesystem.read` (unit 15)

````diff
-    - ${XDG_CONFIG_HOME}/uv/uv.toml  # by `uv`, making the environment of a remote flow worker: there, through coganchor
+    - ${XDG_CONFIG_HOME}/uv/uv.toml  # by `uv`, making the environment of a flow worker, on its machine, through coganchor where that is another
+    - ${XDG_CONFIG_HOME}/pip/pip.conf  # by `pip`, the same where there is no `uv`
+    - ${HOME}/.pip/pip.conf  # the same
+    - ${HOME}/Library/Application Support/pip/pip.conf  # the same, on a Mac
+    - /etc/pip.conf  # the same
````

- `filesystem.read`, `write` and `create`, the comment of `${XDG_DATA_HOME}/uv/python/**`: replace `` # by `uv`: a Python it downloads for a remote flow worker, there `` by `` # by `uv`: a Python it has or downloads for an environment it makes `` (unit 15)

- `filesystem.write` and `delete`, the comment of `${XDG_CACHE_HOME}/hmz/flow-workers/**`: replace `# the environment of a remote flow worker and the files of its flow, on its machine, through coganchor` by `# the environment of a flow worker, on its machine, and on another machine the files of its flow, through coganchor` (unit 15)

- `network.outbound` (unit 15)

````diff
-    - https://pypi.org:443/simple/**  # by `uv` or `pip`, for the environment of a remote flow worker
+    - https://pypi.org:443/simple/**  # by `uv` or `pip`, for the environment of a flow worker
````

- `network.outbound`, the comment of `python-build-standalone`: replace `` # by `uv venv --python`, where the machine of a remote flow worker lacks that Python `` by `` # by `uv`, where the machine of such an environment lacks that Python `` (unit 15)

- `network.outbound` (unit 15)

````diff
-    - "https://{uv:index}"  # by `uv`: an index its own configuration names
+    - "https://{uv:index}"  # by `uv` or `pip`: an index its own configuration names
````

- `network.listen`, the comment of `flow-*.sock`: replace `a runner's for an epic or this process's to ask what a flow declares, or of one started ahead` by `this process's to ask what a flow declares, or of one started ahead` (unit 15)

- `env.read` (unit 15)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: the line of `PIP_{option}` -->
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: the line of `UV_INDEX_URL` -->

````diff
+    - UV_INDEX_URL  # by `uv`
+    # dynamic env var pattern: PIP_{option} # by `pip`: an option of its own configuration
     - NO_PROXY
````

- `env.read` (unit 15)

````diff
     # dynamic env var pattern: {account:variables} # the variables the ways in of each harness name, an account's `env`
+    # dynamic env var pattern: {self:variable} # this process's whole environment, which a flow worker on this machine is given whole
````

- `subprocess.exec`, the comment of `{python}`: delete `` `-Pm hmz.flows.worker`, for an epic, to ask what a flow declares, or ahead of either (REQ-DAEMON-072); `` (unit 15)

- `subprocess.exec` (unit 15)

````diff
+    - "{python:flows}"  # `-Pm hmz.flows.worker`: for an epic, through the coganchor controller, on the machine of the worker; here, to ask what a flow declares, or ahead of that (REQ-DAEMON-072); and, of HMZ_PYTHON, `-BPc`, whether it has hmz-flowrt
     - "{plugin:exec}"  # the [exec].command of a format 1 env driver, harness driver or flow
````

- `subprocess.exec`, the comment of `coganchor`: replace `every other machine and every fence` at the end of the line by `every other machine, every flow worker and every fence` (unit 15)

- `subprocess.exec` (unit 15)

````diff
-    - uv  # `uv venv` and `uv pip install`, for a remote flow worker: there, through coganchor
-    - python3  # `-m venv` and its pip, the same where that machine has no uv
+    - uv  # `uv venv` and `uv pip install`, for a flow worker, on its machine, through coganchor where that is another
+    - python3  # `-m venv` and its pip with `--no-cache-dir`, the same where that machine has no uv
````

- `subprocess.ipc` (unit 15)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
     - unix://${XDG_RUNTIME_DIR}/hmz/coganchor.sock
+    - unix://${TMPDIR}/hmz-{uid}/coganchor.sock  # the same, where the machine directory is there
````

- header, `{python}` (unit 17)

````diff
-# {python} is the Python interpreter of hmz-daemon(1), "FINDING PYTHON", and {python:site} the
-# directory its packages are in; {env:argv} a command a flow or a person runs in a `local` env.
+# {python} is the Python of the environment for driver hosts, "PYTHON" in hmz-daemon(1), and {python:base}
+# the one it is made on; {env:argv} a command a flow or a person runs in a `local` env.
````

- header, at its end (unit 17)

````diff
+# {checkout} is the checkout a build of version 0.0.0 was made in.
 version: 1
````

- `filesystem.read` (unit 17)

````diff
-    - "{python:site}/hmz/{envdrivers,harnessdrivers}/builtin/*/hmz.toml"  # the manifests of Humanize's own drivers, in the package hmz-drivers
+    - "{checkout}/packages/hmz-drivers/**"  # Humanize's own drivers, for a build of version 0.0.0; a release's are under ${XDG_DATA_HOME}/hmz/drivers/
````

- `filesystem.read` (unit 17)

````diff
-    - ${XDG_CONFIG_HOME}/uv/uv.toml  # by `uv`, making the environment of a flow worker, on its machine, through coganchor where that is another
+    - ${XDG_CONFIG_HOME}/uv/uv.toml  # by `uv`, making the environment of the driver hosts, here, or of a flow worker, on its machine, through coganchor where that is another
````

- `network.outbound` (unit 17)

````diff
     - https://github.com:443/{owner}/{repo}  # a flow's repository
+    - git+https://github.com:443/humanfia/humanize  # Humanize's own drivers, at the tag of this release: a shallow fetch, by git
+    - https://codeload.github.com:443/humanfia/humanize/tar.gz/refs/tags/*  # the same, where git cannot
````

- `network.outbound` (unit 17)

````diff
-    - https://pypi.org:443/simple/**  # by `uv` or `pip`, for the environment of a flow worker
+    - https://pypi.org:443/simple/**  # by `uv` or `pip`, for the environment of the driver hosts and of a flow worker
````

- `env.read` (unit 17)

````diff
-    - HMZ_PYTHON  # the interpreter flows and drivers run on, as the user names it
+    - HMZ_PYTHON  # the Python the user names: the driver hosts' environment is made on it, and flows here run on it where it has hmz-flowrt
````

- `subprocess.exec`, the comment of `{python}`: replace `the host of a format 0 or built-in driver;` by `the host of a format 0 driver;` (unit 17)

- `subprocess.exec` (unit 17)
  <!-- beyond the plan; approved with pull request 1827 -->
  <!-- the part: "and its pip with `--no-cache-dir`" -->

````diff
+    - "{python:base}"  # asked its version; and `-m venv` and its pip with `--no-cache-dir`, where there is no `uv`
     - "{plugin:exec}"  # the [exec].command of a format 1 env driver, harness driver or flow
````

- `subprocess.exec`, the comment of `uv`: replace `` `uv pip install`, for a flow worker, on its machine, `` by `` `uv pip install`, for the driver hosts, here, and for a flow worker, on its machine, `` (unit 17)

- header, at its end (unit 18)

````diff
+# {harness:state} is each directory a harness keeps its state in.
 version: 1
````

- `filesystem.create`, moved from `protocol/harnessdriver/effects.yaml` (unit 18)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
     - ${XDG_CONFIG_HOME}/hmz/.settings.toml.lock  # empty, mode 0600, made by the first that writes settings.toml and never removed
+    - "{harness:state}/"  # each directory a harness keeps its state in, made before a fenced turn so that the fence grants it
+    - "{harness:runtime}/"  # an empty store of the harness's program its CLI fills on its first run, made so that the fence keeps it to reading
````

- `subprocess.exec` (unit 18)

````diff
-    - "{harness:program}"  # `--version` alone, for a bundle's manifest; its driver's host starts it for a turn
+    - "{harness:program}"  # `--version`, for a bundle's manifest
````

- `subprocess.exec` (unit 19)

````diff
-    - dirname
+    - dirname  # the directory of a home a turn moved, on another machine
````

- `subprocess.exec`, the comment of `find`: replace `what git tells nothing of, for a rewind` at the end of the line by `what git tells nothing of, for a rewind; the files a CLI keeps its session in on another machine` (unit 19)

- `subprocess.exec`, the comment of `head`: replace `# no more of an answer than was asked for` at the end of the line by `# no more of an answer than was asked for; the same of a session's log on another machine` (unit 19)

- `subprocess.exec`, the comment of `tail`: replace `# a part of a file too large to hold` at the end of the line by `# a part of a file too large to hold; the same of a session's log on another machine` (unit 19)

- `subprocess.exec`, the comment of `stat`: replace `and what a rewind that was killed had written` at the end of the line by `and what a rewind that was killed had written; the same of a session's log on another machine` (unit 19)

- `filesystem.read`, the comment of `/proc/`: replace `or of a dead flow worker,` by `or of a runner that died,` (unit 21)

- `filesystem.read` (unit 21)
  <!-- beyond the plan; approved with pull request 1827 -->

````diff
-    - /proc/*/environ  # the same: of the processes in the group of this runner or of a flow worker it kills, whether HMZ_FLOW_CALLBACK is that worker's
+    - /proc/*/environ  # the same: which flow workers and CLIs a runner that died had started on this machine, until none is left (REQ-DAEMON-026)
````

- `network.listen` (unit 21)

````diff
-    - unix://${XDG_RUNTIME_DIR}/hmz/flow-*.sock  # 0600: the callback socket of a flow worker on this machine, this process's to ask what a flow declares, or of one started ahead
-    - unix://${TMPDIR}/hmz-{uid}/daemon.sock  # the same four, where the machine directory is there
+    - unix://${TMPDIR}/hmz-{uid}/daemon.sock  # the same three, where the machine directory is there
````

- `network.listen` (unit 21)

````diff
-    - unix://${TMPDIR}/hmz-{uid}/flow-*.sock
````

- `env.write` (unit 21)

````diff
-    - HMZ_FLOW_CALLBACK  # `<token>:<socket>`, handed to a flow worker
````

- `subprocess.exec` (unit 21)

````diff
-    - "{python:flows}"  # `-Pm hmz.flows.worker`: for an epic, through the coganchor controller, on the machine of the worker; here, to ask what a flow declares, or ahead of that (REQ-DAEMON-072); and, of HMZ_PYTHON, `-BPc`, whether it has hmz-flowrt
+    - "{python:flows}"  # through the coganchor controller, on the machine of the worker: `-Pm hmz.flows.worker`, for an epic, to ask what a flow declares, or ahead of either (REQ-DAEMON-072); and, of HMZ_PYTHON, `-BPc`, whether it has hmz-flowrt
````

- `subprocess.ipc`, the comment of `signal://SIGKILL`: delete `to a flow worker still there 20 s after it was told to stop, and to what it started in its own group and the runner's;` (unit 21)

- `subprocess.ipc`, the comment of `signal://SIGSTOP`: replace `and to a flow worker still there 20 s after it was told to stop, and to what either started that` by `, and to what it started that` (unit 21)

- `env.read` (unit 30)

````diff
-    - HMZ_PYTHON_FOUND  # the same, as the client that starts this daemon, or this daemon for a runner, fills it in
````

- `env.write` (unit 30)

````diff
-    - HMZ_PYTHON_FOUND  # the interpreter this daemon found, handed to its runners and unset for all else
````

## RENAMED Requirements

- **FROM:** `REQ-DAEMON-017` Remote worker environment provisioning
- **TO:** `REQ-DAEMON-017` Flow worker environment provisioning (unit 7)
- **FROM:** `REQ-DAEMON-018` Python interpreter for flows and drivers
- **TO:** `REQ-DAEMON-018` Python environment for driver hosts (unit 17)
- **FROM:** `REQ-DAEMON-057` Python filled in kept from what runs under the daemon
- **TO:** `REQ-DAEMON-057` Python named by the user alone (unit 17)

## MODIFIED Requirements

### Requirement: REQ-DAEMON-014 Flow worker execution (unit 15)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the comment on the order of the units -->

<!-- Unit 15 moves the workers of epics. A worker that is only asked what a flow declares, or that is started ahead, moves with unit 21, as INV-DAEMON-006 does; until then it is started here as it was, on its own socket. -->

WHEN an epic starts, or a call needs what only a flow's code says, the daemon SHALL start a worker process for the flow through the coganchor controller alone, the `[exec].command` of a format 1 flow or the `hmz-flowrt` worker of a format 0 flow, on the resolved `flow_env` for an epic and on this machine otherwise, and exchange every message of `protocol/flow/openrpc.json` with it over the socket and token `HMZ_FLOW_CALLBACK` names.

#### Scenario: Running a format 0 flow on this machine
- **GIVEN** an installed flow whose `hmz.toml` says `format = "0"` and has no `[exec]`, and a local `flow_env`
- **WHEN** the epic starts
- **THEN** `hmz.flows.worker` is started by `flows.start` of the coganchor controller with the target `local`, on the Python of REQ-DAEMON-017 or REQ-DAEMON-093
- **AND** the epic runs to its end as one of a format 1 flow does

#### Scenario: Running a format 1 flow on this machine
- **GIVEN** an installed flow whose `hmz.toml` says `format = "1"`, and a local `flow_env`
- **WHEN** the epic starts
- **THEN** its `[exec].command` is started in the same way

#### Scenario: What a worker on this machine may reach
- **GIVEN** a flow on this machine that reads a variable of the daemon's environment and a file of the user's
- **WHEN** it runs
- **THEN** it reads both, being held to no fence

#### Scenario: Asking what a flow declares
- **GIVEN** an installed flow and no epic going
- **WHEN** a client calls `flows.get`
- **THEN** a worker on this machine answers `flow.describe` for the entry asked for, the call is answered from it, and that worker is ended

#### Scenario: Running a flow on another machine
- **GIVEN** a flow whose resolved `flow_env` is a reachable remote machine
- **WHEN** the epic starts
- **THEN** the flow's files are put on that machine, in the directory `flow.resolve` answers there
- **AND** the worker is started there by `flows.start`, and its calls reach the runner through `flows.callback` alone

#### Scenario: Worker startup fails
- **GIVEN** a flow whose worker cannot be started or exits before its first call
- **WHEN** the epic starts
- **THEN** the start is aborted with a structured error saying why, and no worker is left running

#### Scenario: Ending a worker
- **GIVEN** a worker waiting in `worker.take`
- **WHEN** its epic has ended or its runner closes
- **THEN** that `worker.take` is answered `stop` true once no call handed out is unanswered, and a worker still there 20 seconds after that answer is killed

#### Scenario: Closing during a flow
- **GIVEN** a flow under way
- **WHEN** its runner closes
- **THEN** `worker.take` hands out `rpc.cancel` for its `flow.run`, and `stop` once that is answered
- **AND** the time `hosts.stop` allows the runner (REQ-DAEMON-026) goes on meanwhile

### Requirement: REQ-DAEMON-016 Out-of-process driver execution (unit 17)

WHEN the daemon uses an env driver or a harness driver, the daemon SHALL reach it through a child process speaking `protocol/envdriver/openrpc.json` or `protocol/harnessdriver/openrpc.json`, which is the `[exec].command` of a format 1 package and Humanize's Python driver host for a format 0 package, Humanize's own drivers among them.

#### Scenario: Using a format 0 driver
- **GIVEN** an installed driver whose `hmz.toml` says `format = "0"` and names a `[driver] object`
- **WHEN** an environment or a session of that driver is opened
- **THEN** a Python host is started for it and told `format` `0`, its directory and its `object` in `driver.hello`
- **AND** the driver behaves as it did when it was imported

#### Scenario: Using a format 1 driver
- **GIVEN** an installed driver whose `hmz.toml` says `format = "1"`
- **WHEN** an environment or a session of that driver is opened
- **THEN** its `[exec].command` is started and spoken to over its standard input and output

#### Scenario: Naming the owner
- **GIVEN** a runner holding an epic
- **WHEN** it starts a driver process
- **THEN** `driver.hello` names the pid and the start of that runner as `owner`, not of the driver process

#### Scenario: Drivers found in a workspace
- **GIVEN** a driver in a workspace's `.hmz/envdrivers/` that is not installed
- **WHEN** a client calls `envdrivers.list` with that workspace
- **THEN** it is among `skipped`, with the command that installs it, and no process is started for it

#### Scenario: Listing harness drivers
- **GIVEN** an installed harness driver whose code raises as it is loaded
- **WHEN** a client calls `harnessdrivers.list`
- **THEN** a driver process tries to load it, and it is listed with `loads` false and why in `error`
- **AND** every other driver is listed all the same

#### Scenario: Listing a format 1 driver
- **GIVEN** an installed format 1 driver
- **WHEN** a client calls `envdrivers.list` or `harnessdrivers.list`
- **THEN** its `object`, `requires_python` and `site` are empty, its `dependencies` hold nothing and `ready` is true

#### Scenario: A driver that does not answer
- **GIVEN** an env driver that has not answered `driver.info` for 30 seconds
- **WHEN** `machines.drivers` waits for it
- **THEN** that call is cancelled, and the driver is listed with `schema` null and why in `error`

#### Scenario: A driver process dies
- **GIVEN** a driver process with a call waiting
- **WHEN** that process ends unasked
- **THEN** the waiting call fails with an error naming the driver, of kind `EnvUnavailable` for an env driver and `HarnessDropped` for a harness driver
- **AND** the daemon and the runner keep serving, and the next call starts a new process

#### Scenario: Ending a driver process
- **GIVEN** a driver process holding an open environment
- **WHEN** its runner closes
- **THEN** its standard input is closed, and the runner waits for it to take down what it opened and exit, within the time `hosts.stop` allows (REQ-DAEMON-026)

#### Scenario: Opening races closing
- **GIVEN** an `env.open` a driver process has not answered
- **WHEN** its epic is stopped
- **THEN** the call is cancelled, and a sandbox it had opened already is closed

#### Scenario: Listing Humanize's own drivers
- **GIVEN** the drivers of the daemon's release fetched
- **WHEN** a client calls `envdrivers.list` and `harnessdrivers.list`
- **THEN** each of them is listed once, by the call of its type, with `origin` `builtin`, and the other call has it neither listed nor `skipped`

#### Scenario: One of the user's by the same id
- **GIVEN** an installed harness driver of the user's with the id `claude`
- **WHEN** a client calls `harnessdrivers.get` with `claude`
- **THEN** the user's is answered, and Humanize's own is among `shadowed`

### Requirement: REQ-DAEMON-017 Flow worker environment provisioning (unit 7)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the comment on the order of the units -->

<!-- Unit 7 brings `dependencies` and the environments of every other machine. On this machine the environment is used from unit 15 on, with REQ-DAEMON-014 and REQ-DAEMON-093; until then the present REQ-DAEMON-018 says which Python a flow worker here runs on. -->

WHEN the daemon starts the worker of a format 0 flow, the daemon SHALL run it in a Python virtual environment kept on the worker's machine under `~/.cache/hmz/flow-workers/<digest>/`, holding `hmz-flowrt` of the daemon's release and what the `dependencies` of the flow's `hmz.toml` name, where `<digest>` is derived from the Python version, that release and those `dependencies`.

#### Scenario: First use of a machine
- **GIVEN** a `flow_env`, this machine or a reachable remote one, with no such environment
- **WHEN** the epic starts
- **THEN** the environment is made there with `uv`, or with `python3 -m venv` where that machine has no `uv`, and the worker runs in it

#### Scenario: Reusing an environment
- **GIVEN** a complete environment of the same digest on that machine
- **WHEN** another epic starts there
- **THEN** the worker runs in it and nothing is installed

#### Scenario: A flow with dependencies
- **GIVEN** a flow whose `dependencies` hold `hmz-sdk`, and another flow without `dependencies`
- **WHEN** an epic of each starts on one machine
- **THEN** each runs in an environment of its own, and only the first can import `hmz.sdk`

#### Scenario: Two epics at once
- **GIVEN** a machine with no environment of a digest
- **WHEN** two epics of that digest start there at the same time
- **THEN** each worker runs in a complete environment, and neither install damages the other's

#### Scenario: Provisioning fails
- **GIVEN** a machine on which `hmz-flowrt` or a dependency cannot be installed
- **WHEN** the epic starts
- **THEN** the start is aborted with a structured error saying why, no worker is left running, and the incomplete environment is not taken for a complete one later

### Requirement: REQ-DAEMON-018 Python environment for driver hosts (unit 17)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the comment on the order of the units -->

<!-- Unit 17 replaces the whole of it. What the present text says of flow workers gives way to REQ-DAEMON-017 and REQ-DAEMON-093 from unit 15 on, and for a worker that is only asked what a flow declares from unit 21 on. -->

The daemon SHALL run every driver host of a format 0 driver in a Python virtual environment it keeps under `${XDG_DATA_HOME}/hmz/python/<digest>/`, holding what the lock file of its release's drivers names, on a base Python of version 3.13 or later: the one `HMZ_PYTHON` names or, where it is unset, the one `uv` answers or, where there is no `uv`, the first `python3` on `PATH`.

#### Scenario: A machine with uv alone
- **GIVEN** `uv` on `PATH`, no Python of 3.13 or later, and `HMZ_PYTHON` unset
- **WHEN** a driver of format 0 is used
- **THEN** `uv` fetches a Python, the environment is made on it, and the driver's host runs in it

#### Scenario: A machine without uv
- **GIVEN** no `uv`, and a `python3` of 3.13 on `PATH`
- **WHEN** a driver of format 0 is used
- **THEN** the environment is made with `python3 -m venv` and its `pip`, and the driver's host runs in it

#### Scenario: Named by the user
- **GIVEN** `HMZ_PYTHON` naming a Python of 3.13 that has none of Humanize's packages
- **WHEN** a driver of format 0 is used
- **THEN** its host runs in an environment made on that Python, and nothing is installed into that Python itself

#### Scenario: Made already
- **GIVEN** a complete environment of the same digest
- **WHEN** a daemon starts and a driver is used
- **THEN** nothing is installed

#### Scenario: Two at once
- **WHEN** a daemon and a runner make the environment at the same time
- **THEN** both use one complete environment

#### Scenario: No usable Python
- **GIVEN** no `uv`, and no Python of 3.13 or later
- **WHEN** a client completes `session.hello` and calls `machines.drivers`
- **THEN** both are answered, each format 0 driver with `schema` null and an `error` saying which Pythons were tried
- **AND** `machines.discover` for one of them is refused `503`

#### Scenario: A driver for another Python
- **GIVEN** a format 0 driver whose `requires-python` excludes that environment's Python
- **WHEN** a client calls `envdrivers.list`
- **THEN** it is among `skipped` with why

### Requirement: REQ-DAEMON-026 Dead runner settled (unit 15)

IF a runner ends without having closed what it held, THEN the daemon SHALL end what is left of its process group, wait until no flow worker and no CLI it had started on this machine is left, 10 seconds at most, then write each epic and chat it left without an end as ended `failed`, with a line saying so in that one's `host.log`, and then remove the runner's record.

#### Scenario: A runner is killed
- **GIVEN** a runner with an epic running
- **WHEN** it is killed
- **THEN** the epic is listed as ended `failed` and its clients are told
- **AND** `epic.start` with `resume` can carry it on where it saved progress

#### Scenario: What a killed runner had started
- **GIVEN** a runner with a flow worker, a CLI in a turn, and a driver process holding a container
- **WHEN** the runner is killed
- **THEN** the flow worker and the CLI are gone before the epic is listed as ended
- **AND** the driver process, in a session of its own, is not killed: it takes the container down as its standard input ends

#### Scenario: It died while no daemon ran
- **GIVEN** a runner killed after the daemon ended
- **WHEN** the next daemon starts
- **THEN** it settles that runner's epics in the same way

#### Scenario: A runner that does not close
- **GIVEN** `hosts.stop` was called on a runner that is still there 20 seconds later
- **WHEN** that time is over
- **THEN** its process group is sent `SIGTERM`, and `SIGKILL` 20 seconds after that

### Requirement: REQ-DAEMON-057 Python named by the user alone (unit 17)
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: the comment on the order of the units -->

<!-- `HMZ_PYTHON_FOUND` itself goes with unit 30, out of `hmz-daemon.1.scd` and `effects.yaml`. -->

The daemon SHALL start no process with an `HMZ_PYTHON` that neither whoever started the daemon nor the user's login shell set.

#### Scenario: A coding agent, no Python named by the user
- **GIVEN** a daemon started with `HMZ_PYTHON` unset
- **WHEN** a turn starts a coding agent's CLI
- **THEN** its environment holds no `HMZ_PYTHON`, and its `PATH` names no directory of the daemon's Python environment

#### Scenario: A Python named by the user
- **GIVEN** a daemon started with `HMZ_PYTHON` set
- **WHEN** a turn starts a coding agent's CLI under an account that sets no such variable
- **THEN** its environment holds `HMZ_PYTHON` as the daemon was started with it

#### Scenario: What a user runs beside the agent
- **GIVEN** a daemon started with `HMZ_PYTHON` unset
- **WHEN** a client opens a terminal on this machine, or runs a `!` command in a chat
- **THEN** the environment of that program holds no `HMZ_PYTHON`

## ADDED Requirements

### Requirement: REQ-DAEMON-085 Humanize's own drivers fetched (unit 17)

WHEN the daemon starts, and when a call needs a driver of Humanize's own, the daemon SHALL fetch `packages/hmz-drivers/` of `https://github.com/humanfia/humanize` at the tag `v<version>` of its own version into `${XDG_DATA_HOME}/hmz/drivers/<version>/`, where that directory is not there, and put it in place by one rename.

#### Scenario: The first start
- **GIVEN** a released daemon and no `drivers/` directory
- **WHEN** it starts
- **THEN** it answers `session.hello` without waiting, and `drivers/<version>/claude/hmz.toml` is there once the fetch is over

#### Scenario: A call while it is fetched
- **GIVEN** a fetch under way
- **WHEN** a client calls `harnessdrivers.list`
- **THEN** it is answered once the fetch is over, with Humanize's own drivers

#### Scenario: Fetched already
- **GIVEN** `drivers/<version>/` in place
- **WHEN** the daemon starts
- **THEN** nothing is asked of `github.com` for it

#### Scenario: Two at once
- **WHEN** two processes of one release fetch at the same time
- **THEN** both find one complete directory, and nothing half fetched is left

#### Scenario: Killed half way
- **GIVEN** a daemon killed during a fetch
- **WHEN** the next one starts
- **THEN** it takes nothing half fetched for complete, and fetches again

#### Scenario: No sign-in handed on
- **GIVEN** a daemon with `GIT_ASKPASS` and `GH_TOKEN` in its environment
- **WHEN** it starts `git` for this fetch
- **THEN** that `git` has neither

### Requirement: REQ-DAEMON-086 Drivers that are not the release's (unit 17)

IF the names, modes and bytes of the files fetched do not have the SHA-256 that the daemon was built with, THEN the daemon SHALL put none of them in place and run none of them.

#### Scenario: A tag that was moved
- **GIVEN** a tag `v<version>` that names another tree than the one released
- **WHEN** a call needs a driver of Humanize's own
- **THEN** it is refused with a message that says the drivers fetched are not those of the release, and `drivers/<version>/` is not there

### Requirement: REQ-DAEMON-087 Drivers fetched without git (unit 17)

IF there is no `git` or it cannot fetch the drivers, THEN the daemon SHALL download `https://codeload.github.com/humanfia/humanize/tar.gz/refs/tags/v<version>` and take `packages/hmz-drivers/` out of it.

#### Scenario: A machine without git
- **GIVEN** no `git` on `PATH`
- **WHEN** a call needs a driver of Humanize's own
- **THEN** the drivers are in place, checked as REQ-DAEMON-086 says, and nothing else of the archive is kept

### Requirement: REQ-DAEMON-088 Drivers that cannot be fetched (unit 17)

IF Humanize's own drivers cannot be fetched, THEN the daemon SHALL go on serving and refuse only what needs one of them or Humanize's Python driver host, saying why.

#### Scenario: No network
- **GIVEN** no `drivers/<version>/` and no network
- **WHEN** a client calls `machines.drivers`
- **THEN** it is answered with each of Humanize's own env drivers but `local`, `schema` null and why in `error`
- **AND** `machines.discover` for one of them is refused `503`

#### Scenario: A format 1 driver
- **GIVEN** the same machine and an installed format 1 harness driver
- **WHEN** a client calls `harnessdrivers.list`
- **THEN** that driver has `loads` true

#### Scenario: The network is back
<!-- beyond the plan; approved with pull request 1827 -->
<!-- the part: "more than 10 seconds ago" -->
- **GIVEN** a fetch that failed more than 10 seconds ago
- **WHEN** a call needs a driver of Humanize's own
- **THEN** it is fetched again

### Requirement: REQ-DAEMON-089 Drivers of a checkout (unit 17)

WHERE the version of the daemon is `0.0.0`, the daemon SHALL use `packages/hmz-drivers/` of the checkout it was built in and fetch no drivers.

#### Scenario: A driver edited in the checkout
- **GIVEN** a daemon built in a checkout
- **WHEN** the manifest of a driver there is changed and a client calls `harnessdrivers.get` for it
- **THEN** the answer has the change, and nothing was asked of `github.com` for it

### Requirement: REQ-DAEMON-090 Drivers of earlier releases (unit 17)

WHEN the daemon has put the drivers of its release in place, the daemon SHALL remove those of every other release but the one fetched last before it and those that a running daemon or runner of that release uses.

#### Scenario: The third release
- **GIVEN** the drivers of releases A and B, fetched in that order, and no runner of A
- **WHEN** those of C are fetched
- **THEN** those of B and C are there and those of A are not

#### Scenario: A runner of an earlier release
- **GIVEN** the same, and a runner of A with an epic going
- **WHEN** those of C are fetched
- **THEN** those of A are there as well

### Requirement: REQ-DAEMON-091 Fetching on demand (unit 17)

WHEN `hmz-daemon fetch` is run, `hmz-daemon` SHALL bring Humanize's own drivers, the Python environment of REQ-DAEMON-018 and that of a flow without `dependencies` where they are not there, and write the directory of the drivers to standard output.

#### Scenario: Before the network is gone
- **GIVEN** `hmz-daemon fetch` exited with status `0`
- **WHEN** the machine has no network and a client calls `machines.drivers`
- **THEN** each of Humanize's own env drivers without dependencies has a `schema`
- **AND** an epic of a format 0 flow without `dependencies` starts on this machine

#### Scenario: It fails
- **GIVEN** no network and no `drivers/<version>/`
- **WHEN** `hmz-daemon fetch` is run
- **THEN** it says why on standard error and exits with status `1`

#### Scenario: In a checkout
- **GIVEN** a daemon built in a checkout, and `HMZ_PYTHON` naming the Python of the checkout's environment
- **WHEN** `hmz-daemon fetch` is run
- **THEN** it writes the checkout's `packages/hmz-drivers` and exits with status `0`

### Requirement: REQ-DAEMON-092 Python environments of earlier releases (unit 17)

WHEN the daemon has removed drivers as REQ-DAEMON-090 says, the daemon SHALL remove every environment under `${XDG_DATA_HOME}/hmz/python/` that was made from the lock file of no drivers left there.

#### Scenario: An environment two releases share
- **GIVEN** releases A, B and C, of which A and C have the same lock file
- **WHEN** the drivers of A are removed as those of C are fetched
- **THEN** the environment that A and C share is there

### Requirement: REQ-DAEMON-093 A Python of the user's for flows (unit 15)

WHERE `HMZ_PYTHON` names an interpreter that has `hmz-flowrt`, the daemon SHALL run each worker of a format 0 flow on this machine on that interpreter as it is, and install nothing for it.

#### Scenario: A checkout
- **GIVEN** `HMZ_PYTHON` naming the Python of a checkout's environment
- **WHEN** an epic of a format 0 flow starts on this machine
- **THEN** its worker runs on that Python, and no directory is made under `flow-workers/`

#### Scenario: One without the package
- **GIVEN** `HMZ_PYTHON` naming an interpreter without `hmz-flowrt`
- **WHEN** an epic of a format 0 flow starts on this machine
- **THEN** its worker runs in the environment of REQ-DAEMON-017, made on that interpreter

### Requirement: REQ-DAEMON-094 Dependencies a flow may not name (unit 7)

IF an entry of the `dependencies` of a flow is no PEP 508 requirement, or has a URL that holds `$` or whose scheme is neither `https` nor `git+https`, THEN the daemon SHALL refuse the flow, naming that entry, and ask no host for any of them.

#### Scenario: Installing such a flow
- **GIVEN** a flow with the dependency `dep @ https://elsewhere.example/${HOME}/dep-1-py3-none-any.whl`
- **WHEN** a client installs it
- **THEN** the daemon answers `400` naming that dependency, installs nothing, and `elsewhere.example` is asked for nothing

#### Scenario: Starting a flow given by its path
- **GIVEN** a directory with such a flow
- **WHEN** a client starts an epic of it
- **THEN** the start is refused naming that dependency, and no worker is started

#### Scenario: A URL of another scheme
- **GIVEN** a flow with the dependency `dep @ git+ssh://git@elsewhere.example/dep`
- **WHEN** a client installs it
- **THEN** the daemon answers `400` naming that dependency, installs nothing, and `elsewhere.example` is asked for nothing

### Requirement: REQ-DAEMON-095 No sign-in for what a flow depends on (unit 7)

WHEN the daemon installs the `dependencies` of a flow, the daemon SHALL start the `uv` or `pip` that does it with what REQ-DAEMON-053 hands on for the hosts their `git+` URLs name.

#### Scenario: A server that asks for a password
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a flow with the dependency `dep @ git+https://elsewhere.example/dep`, whose server asks for a password
- **WHEN** an epic of it starts
- **THEN** the start is aborted saying why, and that server got no token

### Requirement: REQ-DAEMON-098 Programs of a harness driver started by the daemon (unit 18)

WHEN a harness driver calls `process.start` or `process.run`, the daemon SHALL start that program through the coganchor controller, where the session it names is placed or, where it names none, on this machine.

#### Scenario: A turn on this machine
- **GIVEN** a session placed on this machine, and an epic started with `profile_environment` true
- **WHEN** its driver asks for the CLI and the CLI runs a program that lasts a second
- **THEN** the CLI runs in the session's working directory, and the epic's profile names that program

#### Scenario: Asking for models
- **GIVEN** no session
- **WHEN** a driver answers `models.list` by running its CLI
- **THEN** the CLI runs on this machine under the account the call named

#### Scenario: A program that is missing
- **WHEN** a driver asks for a program that is not there
- **THEN** its call is refused `HarnessNotInstalled` naming the program

#### Scenario: A driver that dials coganchor itself
- **GIVEN** a format 1 harness driver written for protocol 1.1.0
- **WHEN** a session is opened on it
- **THEN** its `placement.anchor` is given as before, and its turns run

### Requirement: REQ-DAEMON-099 Permission of a session held by the daemon (unit 18)

WHEN it starts a program a harness driver asked for in a session, the daemon SHALL hold it to the session's permission, widened by nothing but the state directories, programs and hosts the harness's profile names, the files of the session's account, the skills and tools the session was opened with, the directory of the run's sessions, the home of the call, and what `needs` of the call names within REQ-HRNDRV-052.

#### Scenario: A write outside the workspace
- **GIVEN** a session whose permission is `workspace-write`
- **WHEN** its CLI writes a file in the user's home outside its own state
- **THEN** the write fails

#### Scenario: A sign-in refreshed in a turn
- **GIVEN** a session under an account whose token the CLI refreshes
- **WHEN** the turn ends
- **THEN** the account holds the new token

#### Scenario: Nothing can hold it
- **GIVEN** a machine on which no fence can be put up
- **WHEN** a driver asks for the CLI of a session held to a permission there
- **THEN** its call is refused `HarnessSandboxed` saying why, and nothing was started

#### Scenario: Held by the CLI's own sandbox
- **GIVEN** a harness that the setting `sandbox.native` names, and a permission that its own sandbox holds
- **WHEN** its CLI is started
- **THEN** the epic's record names the holder `native`

### Requirement: REQ-DAEMON-100 Machine of a CLI recorded (unit 18)

WHERE a session's work is on another machine and no `harness_env` was given, the daemon SHALL decide by REQ-FLOW-004 and REQ-HRNDRV-049 on which machine its CLI runs before it starts the first program of that session, and write in the epic's record whether that is the machine of the work or this one.

#### Scenario: The CLI is installed on the machine of the work
- **GIVEN** a session placed so on a machine where its CLI is installed and can be fenced
- **WHEN** its first turn names the conversation
- **THEN** the session's `harness` in the record is `env`

#### Scenario: The CLI is only here
- **GIVEN** a session placed so on a machine without its CLI
- **WHEN** its first turn names the conversation
- **THEN** the session's `harness` in the record is `local`

### Requirement: REQ-DAEMON-101 Project settings that would act elsewhere (unit 19)

IF the CLI of a session is to run on another machine than its work, and a file of the project sets what the `launchers` of the harness's profile name, THEN the daemon SHALL start nothing and refuse the session, naming each such file and setting.

#### Scenario: A hook in the project's settings
- **GIVEN** a project on another machine whose settings give the CLI a hook, and that CLI installed on this machine alone
- **WHEN** a session is opened on it
- **THEN** it is refused `UnsupportedOperation` naming that file and `hooks`, and the hook ran nowhere

### Requirement: REQ-DAEMON-102 Account of a CLI set by the daemon (unit 18)

WHEN it starts a program under an account, the daemon SHALL give it the variables of that account, and out of its own environment none of the other variables that the ways in of that harness name.

#### Scenario: Another key in the daemon's environment
- **GIVEN** a daemon with `ANTHROPIC_API_KEY` set, and an account of `claude` that signs in by a token
- **WHEN** a turn runs under that account
- **THEN** the environment of its CLI has that token and no `ANTHROPIC_API_KEY`

#### Scenario: No account
- **GIVEN** the same daemon and an agent on no account
- **WHEN** a turn runs
- **THEN** the environment of its CLI has `ANTHROPIC_API_KEY` as the daemon has it

### Requirement: REQ-DAEMON-103 Home of an agent's CLI (unit 18)

WHEN a harness driver calls `home.open`, the daemon SHALL have a home made for that agent's CLI alone, laid over the harness's real home, and remove it once `home.close` is called or its session or the driver process has ended.

#### Scenario: A file written for the CLI
- **GIVEN** a home opened for a session, and a file written into it by `home.write`
- **WHEN** the CLI is started with that home
- **THEN** the CLI reads that file, and the harness's real home has no such file

#### Scenario: The driver dies
- **GIVEN** a driver process with an open home
- **WHEN** it is killed
- **THEN** that home is removed, and the real home is as it was

### Requirement: REQ-DAEMON-104 Callbacks of a CLI (unit 19)

WHEN a program that a CLI runs calls a tool, a command or a hook that its session was opened with, the daemon SHALL have that call answered for the session the CLI was started for, and for no other.

#### Scenario: Two sessions at once
- **GIVEN** two sessions of one driver, each with a tool `note` of its own flow role
- **WHEN** the CLI of the first calls `note`
- **THEN** the flow gets the call for the first session, and its answer reaches that CLI

#### Scenario: A CLI that has ended
- **GIVEN** a program left behind by a CLI whose session was closed
- **WHEN** it calls a tool
- **THEN** its connection is closed without an answer, and the flow gets no call

### Requirement: REQ-DAEMON-105 Sessions kept on another machine (unit 19)

WHILE the CLI of a session runs on another machine than this, the daemon SHALL copy the files that CLI keeps the session in to the run's sessions on this machine, through the coganchor controller alone.

#### Scenario: A log of lines
- **GIVEN** a CLI on another machine that appends lines to its session's log
- **WHEN** its turn goes on
- **THEN** the copy here grows by whole lines before the turn ends

#### Scenario: A database
- **GIVEN** a CLI that keeps its session in a database
- **WHEN** that CLI ends
- **THEN** the copy here is that database, copied whole

#### Scenario: A link in the way
- **GIVEN** a CLI that put a symbolic link in the place of its log or of a directory on the way to it from its home
- **WHEN** the daemon copies
- **THEN** nothing is read through that link

#### Scenario: The machine is gone
- **GIVEN** a machine that cannot be reached any more
- **WHEN** the daemon copies
- **THEN** the epic's `host.log` says so once, and no turn fails for it

### Requirement: REQ-DAEMON-106 Packages that are not the lock file's (unit 17)

WHEN it makes the environment of REQ-DAEMON-018, the daemon SHALL install only archives whose SHA-256 is one the lock file states for that package, whether `uv` or `pip` installs them, and build none from source.

#### Scenario: An index with another archive
- **GIVEN** an index that serves another archive for a locked version
- **WHEN** the environment is made
- **THEN** making it fails naming that package, and no environment of that digest is there

## MODIFIED Invariants

### Invariant: INV-DAEMON-006 Control-plane isolation of flow workers (unit 21)
- **Category:** `security`
- **Verification:** `contract`

The daemon SHALL accept the calls of a flow worker, on whichever machine it runs, exclusively through `coganchor controller` and reject any direct connection from a flow worker.
