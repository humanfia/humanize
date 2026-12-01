# The Humanize Protocol

The Humanize Protocol states everything hmz shows outside itself, and nothing else.

## Scope

The protocol states the following two kinds of behaviour:

1. The interfaces of hmz: the command line, the terminal interface, the web page, the desktop
   application, the flow API `hmz.flows` and the software development kit `hmz.sdk`.
2. The behaviour of hmz toward the runtime: the environment variables hmz reads and sets on the
   processes it starts, the files hmz reads and writes, the sockets hmz listens on, the
   connections hmz makes, and the processes hmz starts.

The protocol does not state any exchange between the components of hmz. An implementation is
free in everything the protocol does not state.

## Documents

| Tag | Document | Subject |
| --- | --- | --- |
| [CONCEPTS] | [`concepts.md`](concepts.md) | Conventions, shared terms, and the behaviour common to every interface |
| [HMZ], [HMZ-<COMMAND>] | [`cli/hmz.1.md`](cli/hmz.1.md), [`cli/hmz-<command>.1.md`](cli/) | One man page per command, in the section order of man-pages(7) |
| [TUI] | [`tui/tui.md`](tui/tui.md) | The terminal interface |
| [WEB] | [`web/web.md`](web/web.md) | The web page and the server `hmz web` |
| [DESKTOP] | [`desktop/desktop.md`](desktop/desktop.md) | The desktop application for macOS and Windows |
| [FLOWS] | [`sdk/flows.md`](sdk/flows.md) | The behaviour of the flow API `hmz.flows` |
| [SDK] | [`sdk/sdk.md`](sdk/sdk.md) | The behaviour of the software development kit `hmz.sdk` |
| [STUBS] | [`sdk/hmz/**/*.pyi`](sdk/hmz/) | Every public signature of `hmz.flows` and `hmz.sdk` |
| [SETTINGS] | [`runtime/settings.md`](runtime/settings.md) | The settings file `settings.toml` and its JSON Schema |
| [ENVIRONMENT] | [`runtime/environment.md`](runtime/environment.md) | Every environment variable hmz reads and sets |
| [FILES] | [`runtime/files.md`](runtime/files.md) | Every file and directory hmz reads and writes |
| [NETWORK] | [`runtime/network.md`](runtime/network.md) | The sockets hmz listens on and the connections hmz makes |
| [PROCESSES] | [`runtime/processes.md`](runtime/processes.md) | The processes hmz starts, with their programs, arguments and environment |
| [TEXTS] | [`texts/README.md`](texts/README.md), [`texts/<lang>.json`](texts/) | Every text an interface shows, in every language hmz is written in |

Section 2.2 of [CONCEPTS] states the rules for numbering and citation.

## Writing rules

Every document of the protocol follows these rules. The Vale styles in `.vale/styles/Protocol/`
check rules 1, 3, 4 and 7, and `uv run pre-commit run --all-files` runs them.

1. A requirement uses one of the keywords MUST, MUST NOT and MAY of BCP 14 (RFC 2119 and
   RFC 8174). The protocol uses no other keyword of BCP 14.
2. Every normative paragraph carries a number under Section 2.2 of [CONCEPTS].
3. A quantity carries a number and a unit. A duration is in milliseconds or seconds, a size in
   bytes, and a count is an integer.
4. A list is closed: it names every member.
5. A text that an interface shows is quoted exactly as the interface shows it.
6. A citation of a document outside the protocol names a fixed version of that document.
7. The protocol does not name a component of hmz, an exchange between components of hmz, or a
   format that only components of hmz read.
