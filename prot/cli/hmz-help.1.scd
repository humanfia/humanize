hmz-help(1)

# NAME

hmz-help - show the help of hmz or of one command

# SYNOPSIS

*hmz help* [*--all*] [_COMMAND_...]

*hmz help* *--json* [_COMMAND_...]

*hmz help completions* *bash*|*zsh*|*fish*

# DESCRIPTION

A declared command (see *hmz*(1)) that asks no daemon and starts none; it takes
no *--daemon* and never exits 3.

*hmz help* writes the help of *hmz*, as *hmz --help* does: its usage, what it
is, every command there is with its summary, exactly once, under its group;
what declared commands share; and what to run next. The groups, in order, are:
*Chats and epics* (*chat*, *exec*, *epic*, *hosts*); *Past work and backups*
(*runs*, *backup*); *Environments* (*env*); *Setting things up* (*flows*,
*flowverses*, *workspaces*, *settings*, *accounts*, *nous*, *runtimes*);
*Daemons* (*daemon*, *daemons*, *web*); *Notices and questions* (*notices*,
*ai*, *btw*); *This program* (*skills*, *help*, *update*, *internal*); and last
*Other commands* for any other. A group with no command is left out.

*hmz help* _COMMAND_... writes what *hmz* _COMMAND_... *--help* writes and exits
with its status; words that name no command are a usage error naming the first.
With *--all*, the help of *hmz*, or of _COMMAND_, then of every command under it
in order, each after an empty line, a line of hyphens and an empty line.

*hmz help completions* _SHELL_ writes a completion script for the shell, built
from the commands there are when asked. It completes command names, the commands
of a group, the options of the command being written, and closed sets of
values, and never runs *hmz* while completing. Any other _SHELL_, none, or a
further word is a usage error.

Under *--json*, the document is *prot/cli/schemas/help.schema.json*: the help of
*hmz* and of every command, or with _COMMAND_ of that command alone; of
*completions*, *{"shell":* _SHELL_*, "script":* _SCRIPT_*}*.

A help written to a terminal is as wide as it, from 40 to 100 columns, and
otherwise 80; it may write headings in bold and no other escape, and none with
*--no-color*.

# OPTIONS

*--all*
	Write the help of every command, one after another.

*--json*
	Write the help as one JSON document.

*--no-color*
	Write without escapes.

*-h*, *--help*
	Write the help of *hmz help* and exit 0.

# EXIT STATUS

*0* done; *1* refused; *2* usage error: the line cannot be read, names no
command, or names no shell; *130* interrupted. *hmz help* _COMMAND_ for a command
that is not declared exits as *hmz* _COMMAND_ *--help* does.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether headings are written in bold.

# FILES

None.

# EXAMPLES

```
hmz help daemons add
hmz help --json daemons
hmz help completions bash > ~/.local/share/bash-completion/completions/hmz
hmz help completions zsh > ~/.zfunc/_hmz
hmz help completions fish > ~/.config/fish/completions/hmz.fish
```
