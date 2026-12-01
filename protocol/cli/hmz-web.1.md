# hmz-web(1)

The Humanize Protocol: the command `hmz web`. Normative; cited by the tag [HMZ-WEB]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-web - open this machine's epics in a browser on it

## 2. SYNOPSIS

```text
hmz web [--port <port>] [--origin <origin>] [--no-open] [--attached]
hmz web -h
```

**2.1** `hmz web` MUST take no positional argument.

**2.2** `<port>` MUST be a decimal integer from 0 to 65535.

**2.3** `<origin>` MUST be `<scheme>://<host>[:<port>]` whose `<scheme>` is `http` or `https`.

## 3. DESCRIPTION

### 3.1. Serving

**3.1.1** `hmz web` MUST serve the page (Section 3 of [WEB]) and the paths of Section 4 of [WEB]
until it is stopped, offering the current directory first for a new epic.

**3.1.2** `hmz web` MUST listen on `127.0.0.1` and, where this machine has IPv6, on `::1`, on the
same port, and on no other address.

**3.1.3** `hmz web` MUST reach this machine's daemon, starting it where none runs ([PROCESSES]),
before it listens, and MUST hold no epic in its own process.

**3.1.4** Unless `--no-open` is given, `hmz web` MUST open a browser on its address, as Section 4.5
of [PROCESSES] states, where this machine is a Mac or `DISPLAY` or `WAYLAND_DISPLAY` is set, and
MUST NOT open a browser otherwise.

### 3.2. Stopping

**3.2.1** `hmz web` MUST stop on `SIGINT`, `SIGTERM` or `SIGHUP`, and, with `--attached`, when its
standard input reaches its end or cannot be read.

**3.2.2** Stopping `hmz web` MUST NOT stop any epic the daemon holds.

## 4. OPTIONS

### 4.1. `-h`, `--help`

**4.1.1** `-h` and `--help` MUST write the help of `hmz web` to standard output and exit with status
0, as Section 3.4.1 of [HMZ] states for every command.

### 4.2. `--port` `<port>`

**4.2.1** `--port` MUST take an integer from 0 to 65535; any other value MUST be a usage error whose
reason ends `<value> is not a port: 0 to 65535`.

**4.2.2** `--port` MUST default to the port the last `hmz web` of this home listened on (Section
4.15 of [FILES]), or 0 where none is kept; 0 MUST mean any free port. Where the port kept cannot be
listened on, `hmz web` MUST listen on any free port.

### 4.3. `--origin` `<origin>`

**4.3.1** `--origin` MUST take the origin a reverse proxy that rewrites `Host` serves the page at
(Section 4.4.6 of [WEB]); any value that is not `<scheme>://<host>[:<port>]` with the scheme `http`
or `https` MUST be a usage error whose reason ends `<value> is not an origin:
http://<host>[:<port>] or https://<host>[:<port>]`.

### 4.4. `--no-open`

**4.4.1** `--no-open` MUST be a flag that takes no value, with which `hmz web` MUST NOT open a
browser (Section 3.1.4).

### 4.5. `--attached`

**4.5.1** `--attached` MUST be a flag that takes no value, with which `hmz web` MUST also stop when
its standard input reaches its end or cannot be read (Section 3.2.1).

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | `hmz web` was stopped as Section 3.2.1 states, or `-h` or `--help` was given |
| 1 | This machine's epics are held by a daemon of an older, incompatible hmz; the daemon cannot be reached; or no port can be listened on |
| 2 | A usage error |

**5.1** `hmz web` MUST exit with status 0 once stopped as Section 3.2.1 specifies.

**5.2** Where this machine's epics are held by a daemon of an older, incompatible hmz, `hmz web`
MUST write a diagnostic beginning `hmz: ` and exit with status 1.

**5.3** Where the daemon cannot be reached or no port can be listened on, `hmz web` MUST write
`hmz: the web interface cannot be served: <reason>` to standard error and exit with status 1.

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `DISPLAY`, `WAYLAND_DISPLAY` | Whether `hmz web` opens a browser off a Mac (Section 3.7.5 of [ENVIRONMENT]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<state>/web-port` | read for the default of `--port`; written when the port listened on changes | Section 4.15 of [FILES] |
| `<mdir>/web-<port>.html` | written as `hmz web` starts serving with a browser to open, removed when it stops | Section 7.7.1 of [FILES] |

## 8. STANDARD STREAMS

**8.1** Once listening, `hmz web` MUST write `hmz web: http://127.0.0.1:<port>/?key=<key>` and a
line feed to standard output and flush it, and MUST write nothing else to standard output but its
help.

**8.2** `hmz web` MUST write the diagnostics of Section 5 to standard error.

## 9. EXAMPLES

```text
hmz web --no-open --port 8080
```

> Informative: serves the page on port 8080 of this machine's loopback and writes its address,
> without opening a browser.

```text
hmz web --origin https://hmz.example.org --attached
```

> Informative: serves the page to a reverse proxy at `https://hmz.example.org` that rewrites `Host`,
> and stops once the program that started it closes its standard input.

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-exec(1)](hmz-exec.1.md), [hmz-daemon(1)](hmz-daemon.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[WEB]** "The Humanize Protocol: Web Interface", [`../web/web.md`](../web/web.md).
- **[ENVIRONMENT]** "The Humanize Protocol: Environment", [`../runtime/environment.md`](../runtime/environment.md).
- **[FILES]** "The Humanize Protocol: Files", [`../runtime/files.md`](../runtime/files.md).
- **[PROCESSES]** "The Humanize Protocol: Processes", [`../runtime/processes.md`](../runtime/processes.md).
