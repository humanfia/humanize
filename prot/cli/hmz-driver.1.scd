hmz-driver(1)

# NAME

hmz-driver - list, install and remove env drivers and harness drivers

# SYNOPSIS

*hmz driver env list*

*hmz driver env show* _ID_

*hmz driver env install* _SOURCE_ [*--version* _VERSION_]

*hmz driver env rm* _ID_ [*-y*]

*hmz driver harness list*

*hmz driver harness show* _ID_

*hmz driver harness install* _SOURCE_

*hmz driver harness rm* _ID_ [*-y*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

Two groups of declared commands (see *hmz*(1)): *env* on env drivers, each
opening the environments of one driver, the _ID_ of *-e*
_ROLE_*=*_ID_*@*_RUNTIME_*/*_PATH_; and *harness* on harness drivers, each
driving one coding agent CLI, the _ID_ of *-a* _ROLE_*=*_ID_*/*_MODEL_. A
driver is a directory or archive (.zip, .tar, .tar.gz, .tgz, .tar.xz) whose
root *hmz.toml* says *type = "env-driver"* or *type = "harness-driver"*.

Active drivers of each kind are found in three places, nearest first: *user*,
the daemon's user drivers; *flowverse*, those installed out of a flowverse; and
*builtin*, those shipped in hmz. A name is answered by the nearest place holding
one: an env driver's _ID_; a harness driver's _ID_ or one of its package's
*aliases*. The drivers a nearer place hides are listed as shadowed. An entry
whose *hmz.toml* cannot be read, is of another type, repeats a name within its
place or, for a harness driver, one a nearer driver answers to, cannot be
unpacked, or whose *requires-python* excludes the daemon's Python is skipped,
with why. Every form sends the current directory, whole, as the workspace.

Only install trusted code: *env install* and *harness install* refuse a
package with symbolic links or local dependency references.

*env list*, *env show*
	The env drivers each _ID_ is answered by, those shadowed and those skipped;
	one env driver, its object, env mixins, pool, dependencies and the
	directory they are installed in, and what it was installed from.

*env install*
	Install the env driver _SOURCE_ names, replacing an installed one of the
	same _ID_, after installing the Python packages its *dependencies* name
	with *uv pip install --target* for the daemon's Python. _SOURCE_
	*@*_VERSE_*/*_ID_ is one the fetched flowverse _VERSE_ lists, installed
	into that flowverse's drivers; any other _SOURCE_ is a directory or
	archive on the daemon's machine, *git+*_URL_[*@*_REF_][*#*_DIR_] or an
	*https://* URL of an archive, installed into the user drivers. One
	beginning *./* or *../*, or *.* or *..*, is sent as an absolute path read
	against the current directory, any other as written. A ref to an env
	driver there is followed once. Refused while an epic is going, for a
	source that holds no env driver, for *--version* with a source that is no
	flowverse's, where *uv* is not on the daemon's *PATH*, or where the fetch
	or the install fails.

*env rm*
	Remove the nearest installed copy of _ID_, or with *@*_VERSE_*/*_ID_ the
	one installed out of _VERSE_, asking first. The packages installed for it
	stay in the cache. Refused while an epic is going, and for a project
	source or a built-in driver.

*harness list*, *harness show*
	Every harness driver with the product it drives, those shadowed and those
	skipped; one driver, its folder, object, aliases, agent mixins,
	reflective tools, whether its turns work in an environment, its
	dependencies and the directory they are installed in, what it was
	installed from, and why it does not load where it does not. Listing
	attempts to load active and shadowed packages on the daemon's machine,
	including when *harness install* and *harness rm* return the list.

*harness install*
	Install the harness driver package _SOURCE_ names, replacing an installed
	one of the same _ID_, after installing the Python packages its
	*dependencies* name with *uv pip install --target* for the daemon's
	Python. _SOURCE_ is a directory or archive on the daemon's machine,
	*git+*_URL_[*@*_REF_][*#*_DIR_] or an *https://* URL of an archive,
	installed into the user harness drivers. One beginning *./* or *../*, or
	*.* or *..*, is sent as an absolute path read against the current
	directory, any other as written. Refused while an epic is going, for a
	source that holds no harness driver, for *@*_VERSE_*/*_ID_ (flowverses
	list no harness drivers), where *uv* is not on the daemon's *PATH*, or
	where the fetch or the install fails.

*harness rm*
	Remove the user's installed copy of _ID_, asking first. The packages
	installed for it stay in the cache. Refused while an epic is going, and
	for a project source or a built-in driver.

# OPTIONS

## env

*--version* _VERSION_
	*install* of *@*_VERSE_*/*_ID_: the version, a tag, the ref or *current*;
	the default, as *hmz flow install* takes it, by default.

*-y*, *--yes*
	*rm*: do not ask.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

## harness

*-y*, *--yes*
	*rm*: do not ask.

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

_WORKSPACE/.hmz/envdrivers/_, _WORKSPACE/.hmz/harnessdrivers/_
	Project sources. *env list* and *harness list* read only their
	manifests and list them as skipped with an install command. Run
	*hmz driver env install* _PATH_ or *hmz driver harness install* _PATH_
	to activate a copy. Reinstall after edits. Restart processes that
	already loaded the driver.

_${XDG_DATA_HOME}/hmz/envdrivers/ID/_, _${XDG_DATA_HOME}/hmz/harnessdrivers/ID/_
	A driver *install* put there from a path or a URL, with its
	*.installed.json*. A driver placed under _${XDG_DATA_HOME}/hmz/envdrivers/_
	or _${XDG_DATA_HOME}/hmz/harnessdrivers/_ by hand is found too.

_${XDG_DATA_HOME}/hmz/flowverses/VERSE/envdrivers/ID/_
	An env driver installed out of the flowverse _VERSE_, with its
	*.installed.json*; removed with the flowverse.

_${XDG_DATA_HOME}/hmz/flowverses/VERSE/harnessdrivers/ID/_
	A harness driver package placed in the flowverse _VERSE_'s directory.

_${XDG_CACHE_HOME}/hmz/envdrivers/ID/DIGEST/site/_, _${XDG_CACHE_HOME}/hmz/harnessdrivers/ID/DIGEST/site/_
	The Python packages a driver's *dependencies* name, by a digest of them
	and the Python they were installed for.

# EXAMPLES

```
hmz driver env install ./e2b-driver
hmz driver env install @team/e2b --version v1.0.0
hmz driver env rm e2b -y
hmz driver harness list
hmz driver harness install ./my-driver
hmz driver harness rm my-driver -y
```
