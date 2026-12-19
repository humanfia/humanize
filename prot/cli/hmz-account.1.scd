hmz-account(1)

# NAME

hmz-account - list, add, log in and remove the accounts agents run as

# SYNOPSIS

*hmz account list*

*hmz account ways* [_CLI_]

*hmz account add* _CLI_ _NAME_ *--way* _WAY_ [*--set* _NAME_=_VALUE_]...
\[*--env* _NAME_[=_VAR_]]... [*--stdin* _NAME_]

*hmz account login* _CLI_ [_NAME_] [*--way* _WAY_]

*hmz account correct* _CLI_ _NAME_ [*--set* _NAME_=_VALUE_]...
\[*--env* _NAME_[=_VAR_]]... [*--stdin* _NAME_]

*hmz account rm* _CLI_ _NAME_

*hmz account models* _CLI_ [_NAME_]

*hmz account copy* _CLI_ _NAME_ _INTO_

Every form also takes global options *-t*/*--target* _NAME_, *--json*,
*--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A group of declared commands (see *hmz*(1)) on the accounts of the controller's
harnesses. No command writes the value of a credential it was given.

*list*
	Lists every account in the controller's order.

*ways*
	Lists every sign-in method for each harness, or for _CLI_ alone.

*add*, *correct*
	Create or update an account non-interactively using answers supplied via
	*--set*, *--env* and *--stdin*. A *--set* naming a field marked secret by
	the sign-in method is a usage error; an *--env* naming an unset variable or
	an empty value is a usage error.

*login*
	Sign in to _CLI_ (creating or updating account _NAME_, or the default
	account if omitted) using the harness's interactive or device/OAuth login
	flow. Requires an interactive terminal unless *--way* selects a
	non-interactive flow; exits 1 if the login flow is cancelled or fails.

*rm*
	Remove the account.

*models*
	List the models the account runs (_NAME_ omitted defaults to *""*).

*copy*
	Copy the account into harness _INTO_.

# OPTIONS

*--way* _WAY_
	*add* (required), *login* (optional): sign-in method as *ways* names it.

*--set* _NAME_=_VALUE_
	*add*, *correct*: non-secret field value from the command line. Repeatable.

*--env* _NAME_[=_VAR_]
	*add*, *correct*: read field value from environment variable _NAME_ or
	_VAR_. Repeatable.

*--stdin* _NAME_
	*add*, *correct*: read field value from standard input (trailing newlines
	stripped).

*-t*, *--target* _NAME_, *--json*, *--no-color*, *-q*, *--quiet*, *-v*, *--verbose*
	Global options (see *hmz*(1)).

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused or login failed.

*2*
	Usage error.

*3*
	Target controller cannot be reached.

*130*
	Interrupted.

# ENVIRONMENT

The variables named by *--env*.

# FILES

None.

# EXAMPLES

Add a Claude Code account named *work* using an API key from the environment:

```
hmz account add claude work --way key --env ANTHROPIC_API_KEY
```

Sign in interactively to a harness account:

```
hmz account login claude personal
```
