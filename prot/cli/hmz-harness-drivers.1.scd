hmz-harness-drivers(1)

# NAME

hmz-harness-drivers - list, install and remove harness drivers

# SYNOPSIS

*hmz harness-drivers list*

*hmz harness-drivers show* _ID_

*hmz harness-drivers install* _SOURCE_

*hmz harness-drivers remove* _ID_ [*-y*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on harness drivers, each driving
one coding agent CLI, the _ID_ of *-a* _ROLE_*=*_ID_*/*_MODEL_. A harness driver
package is a directory or archive (.zip, .tar, .tar.gz, .tgz, .tar.xz) whose
root *hmz.toml* says *type = "harness-driver"*. Active packages are found in three
places, nearest first: *user*, the daemon's user harness drivers; *flowverse*, those
installed out of a flowverse; and *builtin*, those shipped in hmz. A name -- an
_ID_ or one of a package's *aliases* -- is answered by the nearest place
holding one; the packages a nearer place hides are listed as shadowed. An entry
whose *hmz.toml* cannot be read, is of another type, repeats a name within its
place or one a nearer driver answers to, cannot be unpacked, or whose
*requires-python* excludes the daemon's Python is skipped, with why. Every
form sends the current directory, whole, as the workspace.

*list*, *show*
	Every harness driver with the product it drives, those shadowed and those
	skipped; one driver, its folder, object, aliases, agent mixins,
	reflective tools, whether its turns work in an environment, its
	dependencies and the directory they are installed in, what it was
	installed from, and why it does not load where it does not. Listing
	attempts to load active and shadowed packages on the daemon's machine,
	including when *install* and *remove* return the list.

*install*
	Only install trusted code. Packages with symbolic links or local
	dependency references are refused.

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

*remove*
	Remove the user's installed copy of _ID_, asking first. The packages
	installed for it stay in the cache. Refused while an epic is going, and
	for a project source or a built-in driver.

# OPTIONS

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

_WORKSPACE/.hmz/harnessdrivers/_
	Project sources. *list* reads only their manifests and lists them as
	skipped with an install command. Run *hmz harness-drivers install* _PATH_
	to activate a copy. Reinstall after edits. Restart processes that
	already loaded the driver.

_${XDG_DATA_HOME}/hmz/harnessdrivers/ID/_
	A harness driver package *install* put there from a path or a URL, with
	its *.installed.json*. One placed under
	_${XDG_DATA_HOME}/hmz/harnessdrivers/_ by hand is found too.

_${XDG_DATA_HOME}/hmz/flowverses/VERSE/harnessdrivers/ID/_
	A harness driver package placed in the flowverse _VERSE_'s directory.

_${XDG_CACHE_HOME}/hmz/harnessdrivers/ID/DIGEST/site/_
	The Python packages a driver's *dependencies* name, by a digest of them
	and the Python they were installed for.

# EXAMPLES

```
hmz harness-drivers list
hmz harness-drivers install ./my-driver
hmz harness-drivers remove my-driver -y
```
