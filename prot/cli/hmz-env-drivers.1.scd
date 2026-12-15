hmz-env-drivers(1)

# NAME

hmz-env-drivers - list, install and remove env drivers

# SYNOPSIS

*hmz env-drivers list*

*hmz env-drivers show* _ID_

*hmz env-drivers install* _SOURCE_ [*--version* _VERSION_]

*hmz env-drivers remove* _ID_ [*-y*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on env drivers: directories or
archives (.zip, .tar, .tar.gz, .tgz, .tar.xz) whose root *hmz.toml* says
*type = "env-driver"*, each opening the environments of one driver, the
_ID_ of *-e* _ID_*@*_RUNTIME_*/*_PATH_. Active packages are found in three
places, nearest first: *user*, the daemon's user drivers; *flowverse*, those
installed out of a flowverse; and
*builtin*, those shipped in hmz. An _ID_ is answered by the nearest place
holding one; the ones a nearer place hides are listed as shadowed. An entry
whose *hmz.toml* cannot be read, is of another type, repeats an _ID_ within its
place, cannot be unpacked, or whose *requires-python* excludes the daemon's
Python is skipped, with why. Every form sends the current directory, whole, as
the workspace.

*list*, *show*
	The drivers each _ID_ is answered by, those shadowed and those skipped;
	one driver, its object, env mixins, pool, dependencies and the
	directory they are installed in, and what it was installed from.

*install*
	Only install trusted code. Packages with symbolic links or local
	dependency references are refused.

	Install the driver _SOURCE_ names, replacing an installed one of the
	same _ID_, after installing the Python packages its *dependencies* name
	with *uv pip install --target* for the daemon's Python. _SOURCE_
	*@*_VERSE_*/*_ID_ is one the fetched flowverse _VERSE_ lists, installed
	into that flowverse's drivers; any other _SOURCE_ is a directory or
	archive on the daemon's machine, *git+*_URL_[*@*_REF_][*#*_DIR_] or an
	*https://* URL of an archive, installed into the user drivers. One
	beginning *./* or *../*, or *.* or *..*, is sent as an absolute path read
	against the current directory, any other as written. A ref to an env driver
	there is followed once. Refused while an epic is going, for a source that
	holds no env driver, for *--version* with a source that is no
	flowverse's, where *uv* is not on the daemon's *PATH*, or where the fetch
	or the install fails.

*remove*
	Remove the nearest installed copy of _ID_, or with *@*_VERSE_*/*_ID_ the
	one installed out of _VERSE_, asking first. The packages installed for it
	stay in the cache. Refused while an epic is going, and for a project
	source or a built-in driver.

# OPTIONS

*--version* _VERSION_
	*install* of *@*_VERSE_*/*_ID_: the version, a tag, the ref or *current*;
	the default, as *hmz flowverses install* takes it, by default.

*-y*, *--yes*
	*remove*: do not ask.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused, or the question was not answered yes or
nobody could be asked; *2* usage error; *3* the daemon cannot be reached;
*130* interrupted.

# ENVIRONMENT

None.

# FILES

On the daemon's machine:

_WORKSPACE/.hmz/envdrivers/_
	Project sources. *list* reads only their manifests and lists them as
	skipped with an install command. Run *hmz env-drivers install* _PATH_
	to activate a copy. Reinstall after edits. Restart processes that
	already loaded the driver.

_${XDG_DATA_HOME}/hmz/envdrivers/ID/_
	A driver *install* put there from a path or a URL, with its
	*.installed.json*. A driver placed under _${XDG_DATA_HOME}/hmz/envdrivers/_
	by hand is found too.

_${XDG_DATA_HOME}/hmz/flowverses/VERSE/envdrivers/ID/_
	A driver installed out of the flowverse _VERSE_, with its
	*.installed.json*; removed with the flowverse.

_${XDG_CACHE_HOME}/hmz/envdrivers/ID/DIGEST/site/_
	The Python packages a driver's *dependencies* name, by a digest of them
	and the Python they were installed for.

# EXAMPLES

```
hmz env-drivers install ./e2b-driver
hmz env-drivers install @team/e2b --version v1.0.0
hmz env-drivers remove e2b -y
```
