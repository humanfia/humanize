hmz-accounts(1)

# NAME

hmz-accounts - list, add and remove the accounts agents run as

# SYNOPSIS

*hmz accounts list*

*hmz accounts ways* [_CLI_]

*hmz accounts add* _CLI_ _NAME_ *--way* _WAY_ [*--set* _NAME_=_VALUE_]...
\[*--env* _NAME_[=_VAR_]]... [*--stdin* _NAME_]

*hmz accounts correct* _CLI_ _NAME_ [*--set* _NAME_=_VALUE_]...
\[*--env* _NAME_[=_VAR_]]... [*--stdin* _NAME_]

*hmz accounts remove* _CLI_ _NAME_

*hmz accounts models* _CLI_ [_NAME_]

*hmz accounts copy* _CLI_ _NAME_ _INTO_

Every form also takes *--json*, *--daemon* _NAME_ and *--no-color*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the accounts of the daemon's
harnesses. No command writes the value of an answer it was given, and none runs
a program; a way of signing in that runs the harness's own login is not run
here.

*list*
	Every account, in the daemon's order.

*ways*
	Every way of signing in of each harness, or of _CLI_ alone.

*add*, *correct*
	Make the account by the way _WAY_, or correct it, with the answers given by
	*--set*, *--env* and *--stdin* and in no other way. A *--set* naming a
	variable the way marks secret is a usage error; where *correct* finds the
	account but not its way, every variable is taken for secret. A malformed
	*--set*, an *--env* naming an unset variable, and an empty answer are usage
	errors.

*remove*
	Remove the account.

*models*
	The models the account runs, _NAME_ absent being *""*; where no such account
	is found, those of the concrete nous that begin _CLI_*/*.

*copy*
	Copy the account into the harness _INTO_.

# OPTIONS

*--way* _WAY_
	*add*: the way of signing in, as *ways* names it. Required.

*--set* _NAME_=_VALUE_
	*add*, *correct*: the answer for _NAME_ from the command line. Repeatable.

*--env* _NAME_[=_VAR_]
	*add*, *correct*: the answer for _NAME_ from the environment variable _NAME_,
	or _VAR_. Repeatable.

*--stdin* _NAME_
	*add*, *correct*: the answer for _NAME_ from standard input, less its
	trailing line feeds and carriage returns.

*--json*, *--daemon* _NAME_, *--no-color*
	As every declared command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0* done; *1* the daemon refused; *2* usage error; *3* the daemon cannot be
reached; *130* interrupted.

# ENVIRONMENT

The variables *--env* names.

# FILES

None.

# EXAMPLES

Add a Claude Code account named *work* with a key from the environment:

```
hmz accounts add claude work --way key --env ANTHROPIC_API_KEY
```
