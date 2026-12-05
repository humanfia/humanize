# hmz(1)

The Humanize Protocol: the program `hmz`, and the conventions of every page of protocol/cli/.
Normative; cited by the tag [HMZ]. The conventions of every page of protocol/cli/ are those of
Section 3.1 of [HMZ].

## 1. NAME

hmz - Runs AI coding agents on your own machines, as chats, and as epics that run flows.

## 2. SYNOPSIS

```text
hmz
hmz --version
hmz -h | --help
hmz COMMAND [ARGS...]
python -m hmz [same as hmz]
```

**2.1** `COMMAND` is one of the commands of Section 3.2.2, and `ARGS...` is every argument after
it, which that command's own page states.

**2.2** hmz MUST install a console script named `hmz`.

**2.3** `python -m hmz` MUST behave exactly as `hmz` with the same command line.

## 3. DESCRIPTION

### 3.1. Conventions of protocol/cli/

**3.1.1** The pages of protocol/cli/ state the program `hmz`: how a command line is routed to a
command, every command and its options, the grammars of the values the commands take, what each
command writes to its standard output and standard error, the rules for colour and for `--json`
output, and every exit status. The following are out of scope of these pages and are stated where
cited:

- What the terminal interface does once it is open, and what the server `hmz web` runs serves,
  which the documents of those components state.
- The sockets, ports and outbound connections of hmz ([RPC]), and the processes it starts, the
  daemon of this machine among them ([CLI-RUNTIME]).
- What a flow is and how its params are validated ([FLOWS]).
- Which harnesses exist, their effort ladders and their accounts (Section 4 of [CONCEPTS], Section 16 of
  [DAEMON-AGENTS]).
- Envs, runtimes and fallback between runtimes (Section 7 of [DAEMON]).
- Where a harness runs, which the flow chooses turn by turn ([FLOWS], Section 6 of [DAEMON]).
- The record an epic leaves on disk (Section 6 of [DAEMON-FILES]).
- Budgets, resuming and stopping an epic as features (Section 5 of [DAEMON]).
- Backups as a feature (Section 8 of [DAEMON]) and updates as a feature (Section 10 of [DAEMON]).
- The settings file ([DAEMON-SETTINGS]) and the environment variables hmz reads (Section 3 of
  [DAEMON-ENVIRONMENT]).

**3.1.2** The key words "MUST", "MUST NOT" and "MAY" in the pages of protocol/cli/ are to be
interpreted as described in BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all
capitals, as shown here. The conventions for numbering and citation, and every term of the shared
glossary, are those of Section 3 of the README.

**3.1.3** Every page of protocol/cli/ states one program or command: `hmz.1.md`, tagged [HMZ],
states `hmz` itself, and `hmz-<command>.1.md`, tagged `[HMZ-<COMMAND>]` with `<command>` in upper
case, states `hmz <command>` and every command under it. Every command of Section 3.2.2 but
`internal` has its page, and no page states a command that is not one of them.

**3.1.4** Every page opens with the heading `# hmz-<command>(1)` (`# hmz(1)` for [HMZ]) and a
paragraph that names its command and its tag, followed by exactly these eleven sections, in this
order and with these numbers, after the section order of man-pages(7) of Linux man-pages 6.9:
`1. NAME`, `2. SYNOPSIS`, `3. DESCRIPTION`, `4. OPTIONS`, `5. EXIT STATUS`, `6. ENVIRONMENT`,
`7. FILES`, `8. STANDARD STREAMS`, `9. EXAMPLES`, `10. SEE ALSO` and `11. REFERENCES`.

**3.1.5** A section with nothing to state holds the single line `None.`; NAME, SYNOPSIS and
DESCRIPTION always state something.

**3.1.6** NAME is the single line `hmz-<command> - <summary>`, `<summary>` being the command's
summary exactly as `hmz --help` writes it (Section 3.4.3).

**3.1.7** SYNOPSIS holds a `text` block with every form of the command line, followed by numbered
clauses for its grammar; a grammar given in ABNF follows RFC 5234 [RFC5234].

**3.1.8** DESCRIPTION is divided into subsections `### 3.N. <topic>`, each holding clauses numbered
`**3.N.K**` under Section 3.2 of the README.

**3.1.9** OPTIONS holds one subsection per option, or per pair of a short and a long spelling of
one option, headed `### 4.N.` followed by the short spelling, the long spelling and the placeholder
of its value, each in a code span of its own and in that order; a switch has no placeholder. A
command with commands under it heads the options of each of them `### 4.N.` followed by that
command in a code span, and each of its options `#### 4.N.M.` as above. The clauses stating the
option stand under its heading. A page's OPTIONS has a heading for every option the command's
parser accepts, `-h` and `--help` among them, and for no other.

**3.1.10** EXIT STATUS holds a table `| Status | Condition |` naming every status the command exits
with, followed by clauses.

**3.1.11** ENVIRONMENT holds a table `| Variable | Effect |` of the variables the command reads,
each citing its clause of [CLI-RUNTIME], or `None.`

**3.1.12** FILES holds a table `| Path | Read or written | Clause |` of the files the command reads
or writes, each citing [DAEMON-FILES], or `None.`

**3.1.13** STANDARD STREAMS states what the command writes to standard output and standard error,
each exact text in a code span, and the document of `--json` as tables of its fields.

**3.1.14** EXAMPLES is informative.

**3.1.15** SEE ALSO names `hmz(1)` and other pages as `hmz-<command>(1)`, each linked to its file.

**3.1.16** REFERENCES lists the normative references of the page, each document of the protocol by
its path relative to protocol/cli/.

**3.1.17** Beside the pages, protocol/cli/ holds `runtime.md`, tagged [CLI-RUNTIME], which states
the environment variables, settings, files, connections and programs of `hmz` as it runs a command,
and `texts.md`, tagged [CLI-TEXTS], which states the catalog of every text `hmz` writes; neither is
a page, and Section 3.1.3 to Section 3.1.16 do not hold of them.

### 3.2. Terminology

**3.2.1** A **command line** is the sequence of arguments the operating system hands to `hmz`,
excluding the program name.

**3.2.2** A **command** is the first argument of a command line where it is one of `exec`, `web`,
`daemon`, `relay`, `update`, `internal`, `accounts`, `ai`, `backup`, `btw`, `chat`, `daemons`,
`devices`, `easytier`, `env`, `epic`, `flows`, `flowverses`, `help`, `hosts`, `notices`, `nous`,
`runs`, `runtimes`, `settings`, `skills` and `workspaces`.

**3.2.3** A **usage error** is a refusal of a command line in which the refusing parser writes its
usage text and the line `<prog>: error: <reason>` to standard error and exits with status 2, where
`<prog>` is `hmz` followed by the command's words.

**3.2.4** A stream **is a terminal** where the operating system reports it as a terminal device.

**3.2.5** **Escapes** are terminal control sequences that set colour or style, or move the cursor.

**3.2.6** An **NDJSON stream** is a byte stream of UTF-8 text in which every line is exactly one
JSON object followed by a line feed.

**3.2.7** A **diagnostic** is a line `hmz` writes to standard error that is not the answer of a turn
and not part of an NDJSON stream.

**3.2.8** The **task** is the text an epic started by `hmz exec` is given to carry out.

**3.2.9** An **item** is one element of the list an occurrence of `-a`, `-e` or `-p` of `hmz exec`
gives, split as Section 3.2 of [HMZ-EXEC] states.

**3.2.10** A **declared command** is a command written as one declaration (Section 3.9).

### 3.3. Routing

**3.3.1** Where the command line is empty, `hmz` MUST open the terminal interface as Section 3.10
states.

**3.3.2** Where the command line is exactly `--version`, `hmz` MUST write `hmz <version>` and a line
feed to standard output, `<version>` being the installed version of hmz, and MUST exit with status
0.

**3.3.3** Where the first argument is a command, `hmz` MUST hand every later argument to that
command unchanged, `--help` and `-h` included.

**3.3.4** Where the first argument is `-h` or `--help` and is not followed by a command, `hmz` MUST
write its help, listing every command with its summary, to standard output and exit with status 0.

**3.3.5** Where the command line is not empty and its first argument is neither a command,
`--version` alone, `-h` nor `--help`, `hmz` MUST answer with a usage error that names the commands.

**3.3.6** `hmz` MUST NOT offer a command that opens the terminal interface.

**3.3.7** Every command MUST accept a long option only when it is written in full: an argument
that is a proper prefix of a long option and not itself an option MUST be a usage error.

### 3.4. Help

**3.4.1** Every command MUST answer `-h` and `--help` by writing its help to standard output and
exiting with status 0.

**3.4.2** In every help text, the help of an option, the summary of a command, a description and an
epilog MUST each be at most thirty words long.

**3.4.3** `hmz --help` MUST write the help of `hmz` that Section 3.2 of [HMZ-HELP] states, which
lists every command with its summary under the group Section 3.2.2 of [HMZ-HELP] places it in. The
summaries of the commands that are not declared commands MUST be:

```text
exec      run an agent flow in this directory
web       open this machine's epics in a browser on it
daemon    run, reach and install this machine's daemon
relay     relay daemons and the devices that reach them
update    update hmz to its newest release
internal  internal commands used by Humanize; do not run directly
```

and the summary of a declared command MUST be the one its declaration states.

**3.4.4** The help of a declared command MUST be what Section 3.9 states. Section 3.4.2 MUST hold of
each text in it other than what the command does and what it prints, each of which MUST be at most
one hundred words long: help is to be enough to use a command by.

### 3.5. Streams

**3.5.1** A command MUST write to standard output only what a program reading it is to parse: help
and version text (Section 3.3, Section 3.4), the answers of turns, an NDJSON stream, the lines the
STANDARD STREAMS section of its own page names as standard output, and what a declared command
answers (Section 3.9).

**3.5.2** A command MUST write every diagnostic to standard error.

**3.5.3** A command whose standard output is not a terminal MUST NOT write escapes to standard
output.

### 3.6. Colour

**3.6.1** hmz MUST write escapes to a stream only where the first of the following conditions that
holds says so: `NO_COLOR` is set and non-empty, which says no; `TERM` is `dumb`, which says no;
`FORCE_COLOR` is set, non-empty and not `0`, which says yes; the stream is a terminal, which says
yes; otherwise no.

**3.6.2** `FORCE_COLOR` MUST NOT make hmz treat a stream that is not a terminal as a terminal for
any purpose other than writing escapes.

### 3.7. Secrets

**3.7.1** A command MUST NOT write the value of a credential to any stream.

**3.7.2** Where a command writes an account, it MUST write the account's harness, its name and the
names of the environment variables it sets, and MUST NOT write their values.

**3.7.3** Where a command writes a URL, it MUST first remove any user information and any credential
the URL carries.

### 3.8. Exit statuses common to every command

**3.8.1** Every command MUST exit with status 0 where it did what it was asked.

**3.8.2** Every command MUST exit with status 2 on a usage error, and on every refusal its page
assigns status 2.

**3.8.3** A command MUST NOT exit with a status other than 0, 1 and 2, except as the following table
states, each as the page it names states:

| Status | Command | Page |
| --- | --- | --- |
| 3 | every declared command that asks a daemon, where the daemon cannot be reached, did not answer in time, or went away under a call | Section 3.9.8 |
| 4 | `hmz runtimes check`, where the runtime did not answer | [HMZ-RUNTIMES] |
| 5 | `hmz env exec`, where the command it ran did not exit with status 0 | [HMZ-ENV] |
| 128 plus the signal number | `hmz exec`, where a signal stopped its epic; `hmz chat start` and `hmz chat say`, where a signal ended them | Section 3.13 of [HMZ-EXEC], Section 3.3.5 of [HMZ-CHAT] |
| 130 | `hmz exec`, where it is interrupted before its epic has started or after it has ended; every declared command, where it is interrupted | Section 3.13 of [HMZ-EXEC], Section 3.9.13 |

### 3.9. Declared commands

**3.9.1** A _declared command_ is a command written as one declaration: its name, its summary, what
it takes, example lines, what it prints, the fields of its JSON document and its exit statuses. The
declared commands are `accounts`, `ai`, `backup`, `btw`, `chat`, `daemons`, `devices`, `easytier`,
`env`, `epic`, `flows`, `flowverses`, `help`, `hosts`, `notices`, `nous`, `runs`, `runtimes`,
`settings`, `skills` and `workspaces`, with every command under them; `exec`, `web`, `daemon`,
`relay`, `update` and `internal` are not declared commands.

**3.9.2** A group of declared commands, named with no command after it, MUST write its help to
standard output and exit with status 0.

**3.9.3** The help of a declared command MUST consist of these parts, in this order, each present
where the command has it: its usage line; what it does; its arguments; its options, the common
options of Section 3.9.5 and `-h, --help` after its own; its examples, each a line that can be typed
and what that line does; its output, being what it prints without `--json` and each field of its
JSON document with its type; its exit statuses with what each means; and the commands to read
beside it. The help of a group MUST consist of its usage line, what it is about, and each command
under it with its summary.

**3.9.4** Everything the help of a declared command states MUST be read from its declaration, and a
declared command MUST NOT take an argument, print a field or exit with a status its help does not
state.

**3.9.5** Every declared command MUST take `--json`, `--daemon <name>` and `--no-color`. `--daemon`
MUST name the daemon to ask as Section 3.7 of [HMZ-DAEMONS] keeps it, this machine's where it is
absent. `--daemon` given more than once MUST be a usage error (Section 3.9.9) saying
``this command takes `--daemon` once``, but for a command that writes to more than one daemon
(Section 3.9.14).

**3.9.6** Under `--json` a declared command MUST write exactly one JSON document and a line feed to
standard output and nothing else to it, and MUST write nothing to standard error. Where it did what
it was asked the document MUST hold the fields its help states. Otherwise the document MUST be
`{"error": {"code": <code>, "message": <message>}}`, `code` being the error's code where a daemon
answered one ([RPC]), `503` where the daemon cannot be reached, `504` where it did not answer in
time, `400` for a usage error (Section 3.9.9), and `0` where the command itself refused.

**3.9.7** Without `--json`, a declared command that did not do what it was asked MUST write
`hmz <command>: <message>` and a line feed to standard error, `<command>` being its words after
`hmz`.

**3.9.8** A declared command MUST exit with status 0 where it did what it was asked; 1 where the
daemon refused, where the command itself refused, and where it asked and was not answered yes
(Section 3.9.11); 2 on a usage error; 3 where the daemon cannot be reached or did not answer in
time, and where the connection to the daemon ended while it waited on it, which MUST be said as a
daemon that cannot be reached is; and 130 where it was interrupted (Section 3.9.13). An error 503
the daemon answered over a session that goes on is a refusal, and MUST exit with status 1. A
declared command MUST NOT exit with another status but one its own page assigns it and its help
states.

**3.9.9** A usage error of a declared command MUST be written to standard error as
`hmz <command>: <what is wrong>`, followed by a line naming the `--help` to run, and MUST exit with
status 2. A command that finds, after its line was parsed, that the line cannot be read -- a value
that is not what its option takes, options that cannot be given together -- MUST end as a usage
error before it writes anything to a daemon; under `--json` it MUST instead write the document of
Section 3.9.6 with `code` `400`, and nothing to standard error.

**3.9.10** Every text a declared command writes that is not data MUST be a text of the catalog of
[CLI-TEXTS], which holds every text any interface of hmz shows: the text that says the same thing
wherever the catalog has one, word for word in its English, and otherwise a text the catalog holds
for that purpose; a declared command MUST NOT compose such a text where it is written.

**3.9.11** A declared command that removes or discards something that cannot be brought back MUST
ask first, and MUST take `-y`/`--yes`: with it, it MUST NOT ask and MUST go on as though answered
yes. Without it, where `--json` is absent and standard input is a terminal, it MUST write its
question and ` [y/N] ` to standard error and read one line of standard input; `y` or `yes`, in
either case, is yes and anything else is not. Where the answer is not yes it MUST change nothing
and refuse, saying `Nothing was changed.`; where nobody can be asked -- `--json` is given or
standard input is not a terminal -- it MUST ask nothing, change nothing and refuse, saying to run
it again with `-y`. Either refusal MUST be said as a refusal is (Section 3.9.6, Section 3.9.7),
`code` being `0`, and MUST exit with status 1; the help of such a command MUST state that status 1
is a refusal by the daemon or an answer that was not yes.

**3.9.12** Where a declared command takes `-w`/`--workspace <dir>` to name a workspace of the
daemon's machine, a `<dir>` beginning `~` MUST be sent as written, for the daemon to expand; any
other MUST be sent as an absolute path, a relative one read against the directory the command is
run in, with no link followed and no `..` taken out; and where the option is absent that directory
MUST be sent, but where the command's own page states otherwise. Which workspace a path names, its
links followed, is the daemon's to say.

**3.9.13** A declared command that is interrupted (`SIGINT`) MUST exit with status 130, MUST write
no traceback and nothing more to either stream -- under `--json` too, Section 3.9.6 notwithstanding
-- and MUST let go of its session; whatever the daemon holds goes on. `hmz chat start` and
`hmz chat say`, which Section 3.3.5 of [HMZ-CHAT] has take `SIGTERM` and `SIGHUP` the same way, MUST
exit as that page states.

**3.9.14** A declared command whose page states that it writes to more than one daemon MUST take
`--daemon` more than once. Given it once or not at all, it MUST be as every other declared command
is. Given it two or more times:

- each daemon named MUST be sent, as its own call, what the command sends one daemon, in the order
  named, whatever the daemons before it answered, and standard input MUST be read once, what was
  read being given to each;
- the outcome of each daemon MUST be the status Section 3.9.8 assigns the command run on it alone,
  with the code and message of Section 3.9.6 where that status is not 0;
- without `--json`, for each daemon in the order named, it MUST write `<name>: <lines>` to standard
  output where the status is 0, `<lines>` being what the command writes for one daemon joined by
  spaces, and `hmz <command>: <name>: <message>` to standard error otherwise;
- under `--json` the document MUST be `{"daemons": [<entry>, ...]}`, one entry for each daemon in
  the order named: `{"daemon": <name>, "ok": true}` with the fields of the command's document for
  one daemon beside them where the status is 0, and otherwise
  `{"daemon": <name>, "ok": false, "error": {"code": <code>, "message": <message>}}`;
- the command MUST exit with the highest status any daemon's outcome has: 3 where any daemon cannot
  be reached, did not answer in time or went away, else 2 where the line cannot be read for any,
  else 1 where any refused, else 0.

The help of such a command MUST state `--daemon` as given more than once, and the fields of its JSON
document MUST be its own followed by these:

| Field | Type | Help |
| --- | --- | --- |
| `daemons` | list | ``with `--daemon` given more than once, one entry per daemon in the order named, in place of the fields above`` |
| `daemons[].daemon` | string | ``the daemon, as `--daemon` named it`` |
| `daemons[].ok` | boolean | `whether it did what was asked; where it did, the fields above follow` |
| `daemons[].error` | object | ``where it did not, why: its `code` and `message`, as a refusal says them`` |

### 3.10. Opening the terminal interface

**3.10.1** `hmz` with an empty command line MUST open the terminal interface in the calling
process on the current directory as its workspace, and MUST NOT start an epic.

**3.10.2** `hmz` MUST open the terminal interface on this machine's daemon, reached over its socket
([RPC]), starting the daemon where none runs ([CLI-RUNTIME]). Where standard error is a terminal
and escapes are allowed (Section 3.6), `hmz` MUST draw a spinner on standard error while it reaches
or starts the daemon, and MUST take it down before the interface starts.

**3.10.3** Where the daemon cannot be reached or started for a reason other than Section 3.10.4,
`hmz` MUST write `hmz: the daemon cannot be reached: <reason>` to standard error, MUST NOT open the
interface, and MUST exit with status 1.

**3.10.4** Where this machine's epics are held by a daemon of an older, incompatible hmz, `hmz` MUST
write a diagnostic beginning `hmz: ` that names that daemon's process id, MUST NOT open the
interface, and MUST exit with status 1.

**3.10.5** Before the terminal interface starts, where `TMUX` is unset or empty and either
`TERM_PROGRAM` is `iTerm.app` or `LC_TERMINAL` is `iTerm2`, `hmz` MUST set
`TEXTUAL_DISABLE_KITTY_KEY=1` in its own environment unless that variable is already set.

### 3.11. Closing the terminal interface

**3.11.1** Once the interface is closed, where backups this process started have not finished,
`hmz` MUST write `hmz: backing epics up` to standard error and wait for them for at most 15
seconds.

**3.11.2** Where a backup has not finished after that wait, `hmz` MUST write
``hmz: a backup took longer than 15s and was left; `hmz backup run EPIC` sends it again`` to
standard error and exit.

**3.11.3** `hmz` MUST exit with status 0 where the interface closed and Section 3.11.4 does not
hold.

**3.11.4** `hmz` MUST exit with status 1 where the daemon let go of the interface first.

### 3.12. Security considerations

This subsection states no requirement; it summarises the security-relevant properties the pages of
protocol/cli/ state.

- **Untrusted command-line input.** Every value `hmz exec` takes is parsed against a grammar and
  refused as a usage error where it does not match (Section 3.7 of [HMZ-EXEC]); every refusal of a
  well-formed line happens before any agent has started. Two values are passed on unchecked: the
  model of an agent, which goes to the harness as written, and a bracketed ssh host, which goes to
  `ssh` as written. A `vcs` or `path` flow reference names Python code that `hmz exec` loads and
  runs, so a flow reference is as trusted as a program. `hmz exec` never installs a flow.
- **Secrets on the standard streams.** No command writes the value of a credential; an account is
  written by its names only, and a URL is written with its user information and credentials
  removed (Section 3.7, [HMZ-UPDATE]). The answers of turns, the event stream of `--json` and a
  flow's traceback are written as the agents and the flow produced them ([HMZ-EXEC]), so they hold
  whatever those produced. The line `hmz web` writes to standard output carries the key of the
  address it serves ([HMZ-WEB]), and the code `hmz devices pair` writes admits one device to the
  daemon until it is claimed or expires ([HMZ-DEVICES]).
- **Secrets on command lines.** No option of `hmz exec` has an equivalent environment variable
  ([HMZ-EXEC]).
- **Listening addresses.** `hmz web` listens on loopback addresses only (Section 3.1 of [HMZ-WEB]).
  `hmz daemon serve` makes this machine's daemon reachable on every listener it is given, each
  admitting only paired devices over mutual TLS or WebRTC ([HMZ-DAEMON]). `hmz relay serve` listens
  where it is told, on plain WebSockets, admits anybody, and carries only what is secured end to
  end ([HMZ-RELAY]).
- **Services.** `hmz daemon install` makes the daemon start at login and keeps it running with its
  listeners ([HMZ-DAEMON]).
- **Programs hmz runs.** `hmz update` runs `uv`, `pipx` or pip as found on `PATH` or in the running
  interpreter, and asks PyPI, or the source the setting `releases` names, for the newest release
  ([HMZ-UPDATE]). A daemon with an `easytier:` listener can download EasyTier ([RPC]).
  `hmz web` opens a browser unless `--no-open` is given ([HMZ-WEB]).

## 4. OPTIONS

### 4.1. `--version`

**4.1.1** `--version` MUST be taken only as the whole command line, and MUST write the version as
Section 3.3.2 states.

### 4.2. `-h`, `--help`

**4.2.1** `-h` and `--help`, not followed by a command, MUST write the help of `hmz` as Section
3.3.4 states. Where `--no-color` is given beside it, that help MUST be written without escapes
(Section 3.5.2 of [HMZ-HELP]).

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | the interface closed (Section 3.11.3); `--version`, `-h` or `--help` was written |
| 1 | the daemon cannot be reached or started, it is of an older, incompatible hmz, or it let go of the interface first |
| 2 | the command line is a usage error |

**5.1** The table holds of `hmz` with no command. `hmz` with a command exits with the status that
command exits with, as Section 3.8 and that command's page state.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | whether escapes are written (Section 3.5.1 of [CLI-RUNTIME]) |
| `TMUX`, `TERM_PROGRAM`, `LC_TERMINAL`, `TEXTUAL_DISABLE_KITTY_KEY` | the keyboard protocol of the terminal interface (Section 3.5.2 of [CLI-RUNTIME], Section 3.7 of [CLI-RUNTIME]) |

**6.1** The commands MUST read the environment variables Section 3 of [DAEMON-ENVIRONMENT] lists, with the
meanings given there.

## 7. FILES

None.

## 8. STANDARD STREAMS

**8.1** Standard output holds `hmz <version>` (Section 3.3.2) or the help of `hmz` (Section 3.3.4),
and nothing else.

**8.2** Standard error holds the usage error of Section 3.3.5, the spinner of Section 3.10.2, and
the diagnostics `hmz: the daemon cannot be reached: <reason>` (Section 3.10.3), the one of Section
3.10.4, `hmz: backing epics up` (Section 3.11.1) and
``hmz: a backup took longer than 15s and was left; `hmz backup run EPIC` sends it again`` (Section
3.11.2).

## 9. EXAMPLES

> Informative: open the terminal interface on the current directory, print the version, and list
> the commands.

```text
hmz
hmz --version
hmz --help
```

## 10. SEE ALSO

[hmz-accounts(1)](hmz-accounts.1.md), [hmz-ai(1)](hmz-ai.1.md),
[hmz-backup(1)](hmz-backup.1.md), [hmz-btw(1)](hmz-btw.1.md), [hmz-chat(1)](hmz-chat.1.md),
[hmz-daemon(1)](hmz-daemon.1.md), [hmz-daemons(1)](hmz-daemons.1.md),
[hmz-devices(1)](hmz-devices.1.md), [hmz-easytier(1)](hmz-easytier.1.md),
[hmz-env(1)](hmz-env.1.md), [hmz-epic(1)](hmz-epic.1.md), [hmz-exec(1)](hmz-exec.1.md),
[hmz-flows(1)](hmz-flows.1.md), [hmz-flowverses(1)](hmz-flowverses.1.md),
[hmz-help(1)](hmz-help.1.md), [hmz-hosts(1)](hmz-hosts.1.md),
[hmz-notices(1)](hmz-notices.1.md), [hmz-nous(1)](hmz-nous.1.md),
[hmz-relay(1)](hmz-relay.1.md), [hmz-runs(1)](hmz-runs.1.md),
[hmz-runtimes(1)](hmz-runtimes.1.md), [hmz-settings(1)](hmz-settings.1.md),
[hmz-skills(1)](hmz-skills.1.md), [hmz-update(1)](hmz-update.1.md),
[hmz-web(1)](hmz-web.1.md), [hmz-workspaces(1)](hmz-workspaces.1.md).

## 11. REFERENCES

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC5234]** Crocker, D., Ed., and P. Overell, "Augmented BNF for Syntax Specifications: ABNF",
  STD 68, RFC 5234, January 2008, <https://www.rfc-editor.org/info/rfc5234>.
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
- **[CLI-TEXTS]** "The Humanize Protocol: Command-Line Texts", [`texts.md`](texts.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`../flow/flows.md`](../flow/flows.md).
- **[HMZ-HELP]** "The Humanize Protocol: the command `hmz help`", [`hmz-help.1.md`](hmz-help.1.md).
- **[HMZ-EXEC]**, **[HMZ-WEB]**, **[HMZ-DAEMON]**, **[HMZ-RELAY]**, **[HMZ-UPDATE]**,
  **[HMZ-CHAT]**, **[HMZ-DAEMONS]**, **[HMZ-DEVICES]**, **[HMZ-ENV]**, **[HMZ-RUNTIMES]**: the pages
  of those commands, listed in Section 10.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON]** "The Humanize Protocol: Daemon", [`../daemon/daemon.md`](../daemon/daemon.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-ENVIRONMENT]** "The Humanize Protocol: Daemon Environment", [`../daemon/environment.md`](../daemon/environment.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-SETTINGS]** "The Humanize Protocol: Daemon Settings", [`../daemon/settings.md`](../daemon/settings.md).
- **[HMZ-CHAT]** "hmz-chat(1)", [`hmz-chat.1.md`](hmz-chat.1.md).
- **[HMZ-DAEMON]** "hmz-daemon(1)", [`hmz-daemon.1.md`](hmz-daemon.1.md).
- **[HMZ-DAEMONS]** "hmz-daemons(1)", [`hmz-daemons.1.md`](hmz-daemons.1.md).
- **[HMZ-DEVICES]** "hmz-devices(1)", [`hmz-devices.1.md`](hmz-devices.1.md).
- **[HMZ-ENV]** "hmz-env(1)", [`hmz-env.1.md`](hmz-env.1.md).
- **[HMZ-RELAY]** "hmz-relay(1)", [`hmz-relay.1.md`](hmz-relay.1.md).
- **[HMZ-RUNTIMES]** "hmz-runtimes(1)", [`hmz-runtimes.1.md`](hmz-runtimes.1.md).
- **[HMZ-UPDATE]** "hmz-update(1)", [`hmz-update.1.md`](hmz-update.1.md).
- **[HMZ-WEB]** "hmz-web(1)", [`hmz-web.1.md`](hmz-web.1.md).
- **[RPC]** "The Humanize Protocol: Daemon RPC", [`../daemon/rpc.md`](../daemon/rpc.md).
