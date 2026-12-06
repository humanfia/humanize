hmz-flowverses(1)

# NAME

hmz-flowverses - add flowverses and install, update and uninstall their flows

# SYNOPSIS

*hmz flowverses list*

*hmz flowverses show* _NAME_

*hmz flowverses add* _URL_ [*--name* _NAME_]

*hmz flowverses fetch* _NAME_

*hmz flowverses remove* _NAME_ [*-y*]

*hmz flowverses install* _FLOW_ [*--version* _VERSION_]

*hmz flowverses uninstall* _FLOW_ [*-y*]

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on flowverses, the indexes flows
are installed from. A _URL_ beginning *./* or *../* is sent as an absolute
path read against the current directory; any other is sent as written.

*list*, *show*
	The flowverses and the flows installed out of them; one flowverse.

*add*, *fetch*
	Add the flowverse at _URL_; fetch its index.

*remove*
	Remove the flowverse and every flow installed out of it, asking first.

*install*
	Install _FLOW_, or update it to the newest release, or switch it to
	*--version*.

*uninstall*
	Uninstall _FLOW_, asking first.

# OPTIONS

*--name* _NAME_
	*add*: the name; by default the daemon names it from its URL.

*--version* _VERSION_
	*install*: the release; the newest by default.

*-y*, *--yes*
	*remove*, *uninstall*: do not ask.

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

None.

# EXAMPLES

```
hmz flowverses add https://git.example.com/team/flows.git --name team
hmz flowverses install @team/review --version 1.2.0
```
