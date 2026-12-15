hmz-flowverse(1)

# NAME

hmz-flowverse - list, add, fetch and remove the flowverses flows are installed from

# SYNOPSIS

*hmz flowverse list*

*hmz flowverse show* _NAME_

*hmz flowverse add* _URL_ [*--name* _NAME_]

*hmz flowverse fetch* _NAME_

*hmz flowverse rm* _NAME_ [*-y*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on flowverses: directories or
archives (.zip, .tar, .tar.gz, .tgz, .tar.xz) whose root *hmz.toml* says
*type = "flowverse"* and names the subdirectory, *flows*, searched for the
flows they list -- each a flow the flowverse holds or a ref to one
elsewhere. A _URL_ is *git+*_URL_[*@*_REF_][*#*_DIR_], an *https://* URL of an
archive, or a directory or archive on the daemon's machine; one beginning
*./* or *../* is sent as an absolute path read against the current directory,
any other as written. Every form sends the current directory, whole, as the
workspace: the refs to flowverses in its _.hmz/flows_ name flowverses too. A
flow is installed out of a flowverse by *hmz flow install*, and uninstalled by
*hmz flow rm* (see *hmz-flow*(1)).

A flow the flowverse holds has one version, *current*. A ref to a flow is listed by
the last part of its _DIR_, else its repository's or archive's name; its
versions are the one _REF_ its URL names, else every tag of its repository --
but for one with a _DIR_, no tag _OTHER_*-v*_SEMVER_ whose _OTHER_ is not the
last part of _DIR_: a repository holding several flows tags each apart. Tags
*v*_SEMVER_ and _ID_*-v*_SEMVER_ are in order: the newest that is not a
prerelease is installed by default and only they are offered as updates.
Other tags are installed only when named. A version, a tag or the _REF_, that
an install found to hold no flow of its id is passed over, with why, until
the flowverse is fetched again.

Each flowverse is listed with its source, *git*, *archive* or *local*, and
its origin: *builtin* for *official*, *workspace* for one a ref to a flowverse in
the workspace's _.hmz/flows_ names, *user* for any other -- the user's own,
whether *add* wrote it or not. User refs are read before workspace refs.
A ref to a flowverse whose directory's name is taken is passed over, with why.
Each flow is shown with the entry points its
*hmz.toml* declares: always for one the flowverse holds, and for a ref to a flow
where its default version is on the daemon's machine already, nothing being
fetched to list them.

*list*, *show*
	The flowverses and the flows installed out of them, and the
	refs to flowverses passed over; one flowverse, its flows with their entry
	points and every version of each, or why it lists none. With *--json*,
	*list* answers *verses[]* each with *source* and *origin*, *installed[]*,
	*updates[]* and *skipped[]* (*at*, *why*); *show* answers *source*,
	*origin* and *flows[]* each with *entries[]* (*key*, *name*,
	*description*).

*add*
	Write a ref to the flowverse at _URL_ named _NAME_ into the user's flows and
	fetch it. Refused, leaving nothing written, where the fetch fails or
	what is there has no *hmz.toml* of type *flowverse* at its root.

*fetch*
	Fetch the flowverse again and forget the tags its refs'
	repositories were asked for. Each Git source, including its ref and
	subdirectory, has its own clone.

*rm*
	Remove the ref, what was fetched and every flow installed out
	of it, asking first. Refused while an epic is going on the daemon's
	machine.

# OPTIONS

*--name* _NAME_
	*add*: the name; by default the name _URL_ ends in.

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

_${XDG_DATA_HOME}/hmz/flows/NAME/hmz.toml_
	The ref to a flowverse *add* writes and *rm* deletes. A ref to a flowverse in
	_.hmz/flows_ of the workspace or anywhere under this directory names a
	flowverse after its directory too.

_${XDG_DATA_HOME}/hmz/flowverses/NAME/_
	What was fetched of a flowverse, and its installed flows under
	_installed/ID/_, each with its *.installed.json*.

# EXAMPLES

```
hmz flowverse add git+https://github.com/acme/flows --name team
hmz flowverse show team
hmz flowverse fetch team
```
