hmz-help(1)

# NAME

hmz-help - show the help of hmz or of one command, and generate shell completions

# SYNOPSIS

*hmz help* [*--all*] [_COMMAND_...]

*hmz help* *--json* [_COMMAND_...]

*hmz help completions* *bash*|*zsh*|*fish*

Every form also takes *--json*, *--no-color*, *-q*/*--quiet* and *-v*/*--verbose*.

# DESCRIPTION

A meta command (see *hmz*(1)) that asks no controller and starts none; it takes
no *-t*/*--target* and never exits 3.

*hmz help* writes the help of *hmz*, as bare *hmz* and *hmz --help* do: its
usage, what it is, every command with its summary under its group, the status
of installed plugins/extras, global options, and exit statuses. The groups, in
order, are:

- *Meta and launcher*: *help*, *version*, *doctor*, *update*, *serve*, *service*
- *Interactive frontends*: *tui*, *web*
- *Control plane and connectors*: *ctl*, *connector*
- *Domain resources*: *run*, *chat*, *workspace*, *env*, *notice*, *ai*, *flow*,
  *driver*, *skill*, *backup*, *config*, *runtime*, *account*, *agent*,
  *secret*, *remote*
- *Other commands*: any additional command registered via *hmz.commands*

A group with no commands is omitted.

*hmz help* _COMMAND_... writes what *hmz* _COMMAND_... *--help* writes and exits
with its status. Words that name no command are a usage error (exit 2) naming
the first unknown word; no legacy command aliases are accepted.

With *--all*, writes the help of *hmz*, or of _COMMAND_, followed by every
command under it in order, separated by a blank line, a line of hyphens, and a
blank line.

*hmz help completions* _SHELL_ writes a completion script for _SHELL_ (*bash*,
*zsh* or *fish*), built from the currently registered commands. It completes
command names, subcommands, options and their closed sets of values, and never
invokes *hmz* during completion. Any other _SHELL_, none, or extra arguments
are a usage error.

Under *--json*, the document conforms to *prot/cli/schemas/help.schema.json*:
the help of *hmz* and all commands, or with _COMMAND_ of that command alone
(*--all* changing nothing); for *completions*,
*{"shell":* _SHELL_*, "script":* _SCRIPT_*}*.

Help written to a terminal wraps to the terminal width clamped to 40–100
columns (otherwise 80); headings may be bold unless *--no-color* or color
environment rules disable escapes.

# OPTIONS

*--all*
	Write the help of every command under *hmz* or _COMMAND_.

*--json*
	Write the help or completion script as one JSON document.

*--no-color*
	Write without ANSI escapes.

*-q*, *--quiet*, *-v*, *--verbose*
	As every command takes them (see *hmz*(1)).

*-h*, *--help*
	Write the help of *hmz help* and exit 0.

# EXIT STATUS

*0*
	Done.

*1*
	Refused.

*2*
	Usage error: invalid arguments, unknown command, or unsupported shell.

*4*
	The requested optional command's plugin is not installed.

*130*
	Interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether headings are written in bold.

# FILES

None.

# EXAMPLES

```
hmz help remote add
hmz help --json remote
hmz help completions bash > ~/.local/share/bash-completion/completions/hmz
hmz help completions zsh > ~/.zfunc/_hmz
hmz help completions fish > ~/.config/fish/completions/hmz.fish
```
