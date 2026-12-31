hmz-desktop(1)

# NAME

hmz-desktop - desktop application shell for Humanize

# SYNOPSIS

*hmz-desktop* [_ARCHIVE.hmzepic_]

# DESCRIPTION

Humanize Desktop (*hmz-desktop*) is the native macOS and Windows desktop shell
that hosts the *hmz-web* frontend and bridges daemon sessions by spawning
*hmz-connector stdio* (locally, over SSH, or inside WSL). Visual layout,
window chrome, menus, and copy are inside the black box and are not part of
the external protocol.

On macOS, launching a second instance hands its arguments over to the running
instance via the single-instance Unix socket and exits.

# OPTIONS

_ARCHIVE.hmzepic_
	Optional *.hmzepic* archive path passed by the operating system file
	association handler to open in the running desktop window.

# EXIT STATUS

*0*
	The desktop application exited cleanly, or handed off to an existing
	instance.

*1*
	Startup or fatal runtime error (diagnostic written to standard error
	and the application log).

# ENVIRONMENT

*SHELL*, *HOME*, *PATH*, *XDG_DATA_HOME*
	Used on macOS to query the user's login environment, which
	*hmz-connector* is found and run in.

*APPDATA*, *LOCALAPPDATA*, *PROGRAMDATA*, *TMPDIR*, *TEMP*
	Locate application data, logs, assets, and temporary update files.

# FILES

_~/Library/Application Support/ai.humanfia.hmz/.window-state.json_
	Saved window geometry on macOS.

_%APPDATA%\ai.humanfia.hmz\.window-state.json_
	Saved window geometry on Windows.

_/tmp/ai_humanfia_hmz_si.sock_
	Single-instance handoff Unix-domain socket on macOS.

# EXAMPLES

Launch Humanize Desktop:

```
hmz-desktop
```

Open a saved epic archive in Humanize Desktop:

```
hmz-desktop ./run-001.hmzepic
```
