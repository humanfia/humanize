# hmz-relay(1)

The Humanize Protocol: the command `hmz relay`. Normative; cited by the tag [HMZ-RELAY]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-relay - relay daemons and the devices that reach them

## 2. SYNOPSIS

```text
hmz relay -h
hmz relay serve [--listen <host>:<port>]
```

**2.1** `hmz relay` MUST take the subcommand `serve`; anything else MUST be a usage error.

**2.2** `<host>` MUST be a host name or an IPv4 address, or an IPv6 address in `[` and `]`, and
`<port>` a decimal integer from 0 to 65535.

## 3. DESCRIPTION

### 3.1. Serving

**3.1.1** `hmz relay serve` MUST serve the relay (Section 3.7 of [NETWORK]) on plain WebSockets at
the address `--listen` names, until it receives `SIGINT` or `SIGTERM`.

**3.1.2** `hmz relay serve` MUST NOT read the settings file, the home or the identity of this
machine, and MUST NOT start or reach a daemon.

### 3.2. Refusals

**3.2.1** Where it cannot listen, `hmz relay serve` MUST write `hmz: the relay cannot listen:
<why>` to standard error and exit with status 1.

## 4. OPTIONS

### 4.1. `hmz relay`

#### 4.1.1. `-h`, `--help`

**4.1.1.1** `-h` and `--help` MUST write the help of `hmz relay` to standard output and exit with
status 0 (Section 3.4.1 of [HMZ]).

### 4.2. `hmz relay serve`

#### 4.2.1. `-h`, `--help`

**4.2.1.1** `-h` and `--help` MUST write the help of `hmz relay serve` to standard output and exit
with status 0 (Section 3.4.1 of [HMZ]).

#### 4.2.2. `--listen` `<host>:<port>`

**4.2.2.1** `--listen` MUST take a host and a port from 0 to 65535, and MUST default to
`127.0.0.1:8765`; a port of 0 MUST mean any free port.

**4.2.2.2** Another value MUST be a usage error whose reason ends `<value> is not an address:
<host>:<port>, the port from 0 to 65535`.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | `hmz relay serve` was stopped as Section 3.1.1 states, or a help was written |
| 1 | It cannot listen (Section 3.2.1) |
| 2 | A usage error |

**5.1** `hmz relay serve` MUST exit with status 0 once stopped as Section 3.1.1 specifies.

## 6. ENVIRONMENT

None.

## 7. FILES

None.

## 8. STANDARD STREAMS

**8.1** Once listening, `hmz relay serve` MUST write `hmz relay: listening on ws://<host>:<port>`
and a line feed to standard output, flushed, `<host>` in `[` and `]` where it is an IPv6 address and
`<port>` the port listened on, and MUST write nothing else to standard output but its help.

**8.2** The diagnostic of Section 3.2.1 MUST be written to standard error.

## 9. EXAMPLES

```text
$ hmz relay serve --listen 0.0.0.0:8765
hmz relay: listening on ws://0.0.0.0:8765
```

> Informative: a relay on every IPv4 address of this machine; a TLS terminator in front of it
> serves it as `wss:` (Section 3.7.2 of [NETWORK]).

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-daemon(1)](hmz-daemon.1.md), [hmz-devices(1)](hmz-devices.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[NETWORK]** "The Humanize Protocol: Network", [`../runtime/network.md`](../runtime/network.md).
