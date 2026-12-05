# The Humanize Protocol

The Humanize Protocol states every external interface of every component of hmz, and nothing
inside a component.

## 1. Scope

**1.1** hmz consists of the following nine components, each of which works independently of the
others and has a directory of its own in the protocol:

| Component | Directory | What it is |
| --- | --- | --- |
| daemon | [`daemon/`](daemon/) | the process `hmz daemon`, which runs a machine's epics and chats and answers its clients |
| coganchor | [`coganchor/`](coganchor/) | the program `coganchor`, which serves a target machine and confines a harness |
| relay | [`relay/`](relay/) | the process `hmz relay serve`, which forwards connections between clients and daemons |
| cli | [`cli/`](cli/) | the command line: the program `hmz` and its commands |
| tui | [`tui/`](tui/) | the terminal interface |
| web | [`web/`](web/) | the web page and the server `hmz web` that serves it |
| desktop | [`desktop/`](desktop/) | the desktop application for macOS and for Windows |
| flow | [`flow/`](flow/) | the flow API `hmz.flows`, which a flow is written against |
| sdk | [`sdk/`](sdk/) | the software development kit `hmz.sdk`, a client of the daemon |

**1.2** A component **depends on** another where it calls an interface of that other component.
The components depend on one another exactly as follows, and on no other component:

| Component | Depends on |
| --- | --- |
| cli | daemon, flow, sdk, tui, web, relay |
| tui | daemon |
| web | daemon, relay |
| desktop | daemon, relay, web |
| flow | daemon |
| sdk | daemon, flow |
| daemon | coganchor, relay |
| coganchor | none |
| relay | none |

> Informative: the desktop application depends on web because it shows the web page; the
> command line depends on the components it starts or runs (`hmz` with no command starts the
> terminal interface, `hmz web` the web server, `hmz relay serve` the relay, and `hmz exec` runs a
> flow through the SDK); the SDK depends on flow because it runs flows and fakes their drivers.

**1.3** An **external interface** of a component is every interface the component offers outside
its own processes and code: to the user, to the runtime, and to every other component of hmz. It
comprises the command lines, screens, pages, keys and texts a user meets; the public Python names of
`hmz.flows` and `hmz.sdk`; the methods, messages and byte streams the component answers on a
socket, a pipe or a standard stream, those that another component of hmz calls included; the
environment variables the component reads and sets on the processes it starts; the files and
directories it reads and writes, and their formats; the sockets it listens on and the connections it
makes; and the processes it starts, with their programs, arguments and environment.

**1.4** The protocol states every external interface of every component, and the behaviour of each
component observable at those interfaces. It states nothing inside one component: no exchange
between the processes or the code of one component, and nothing that no interface shows. An
implementation is free in everything the protocol does not state.

**1.5** Where an implementation and the protocol disagree, the protocol states the intended
behaviour.

## 2. Documents

**2.1** The documents of the protocol and their tags are:

| Tag | Document | Subject |
| --- | --- | --- |
| README | [`README.md`](README.md) | Scope, documents, conventions and writing rules |
| [CONCEPTS] | [`concepts.md`](concepts.md) | The definitions every document shares |
| [DAEMON] | [`daemon/daemon.md`](daemon/daemon.md) | The daemon: epics, workspaces, where harnesses run, environments, backups, error reports, updates |
| [DAEMON-AGENTS] | [`daemon/agents.md`](daemon/agents.md) | The daemon: agents, accounts, chats, side questions, monitoring and Ai-chan |
| [RPC] | [`daemon/rpc.md`](daemon/rpc.md) | The daemon's carriers, mutual TLS, pairing, frames and JSON-RPC |
| [METHODS] | [`daemon/methods.md`](daemon/methods.md) | Every method the daemon answers and every notification it sends |
| [OPENRPC] | [`daemon/openrpc.json`](daemon/openrpc.json) | The OpenRPC description of the daemon's methods |
| [DAEMON-SETTINGS] | [`daemon/settings.md`](daemon/settings.md), [`daemon/settings.schema.json`](daemon/settings.schema.json) | The settings file `settings.toml` and its JSON Schema |
| [DAEMON-ENVIRONMENT] | [`daemon/environment.md`](daemon/environment.md) | Every environment variable the daemon reads and sets |
| [DAEMON-FILES] | [`daemon/files.md`](daemon/files.md) | Every file and directory the daemon reads and writes |
| [DAEMON-NETWORK] | [`daemon/network.md`](daemon/network.md) | The daemon's listeners and connections |
| [DAEMON-PROCESSES] | [`daemon/processes.md`](daemon/processes.md) | The processes the daemon starts |
| [COGANCHOR] | [`coganchor/coganchor.md`](coganchor/coganchor.md) | The command lines of `coganchor`, its wire and its broker |
| [COGANCHOR-RUNTIME] | [`coganchor/runtime.md`](coganchor/runtime.md) | The variables, files, sockets and processes of `coganchor` |
| [RELAY] | [`relay/relay.md`](relay/relay.md) | The relay's WebSocket messages and behaviour |
| [RELAY-RUNTIME] | [`relay/runtime.md`](relay/runtime.md) | The variables, files, sockets and processes of the relay |
| [HMZ], [HMZ-<COMMAND>] | [`cli/hmz.1.md`](cli/hmz.1.md), [`cli/hmz-<command>.1.md`](cli/) | One man page per command, in the section order of man-pages(7) |
| [CLI-RUNTIME] | [`cli/runtime.md`](cli/runtime.md) | The variables, files, sockets and processes of the command line |
| [CLI-TEXTS] | [`cli/texts.md`](cli/texts.md), [`cli/texts/<lang>.json`](cli/texts/) | Every text the command line shows, in every language |
| [TUI] | [`tui/tui.md`](tui/tui.md), [`tui/keys.yaml`](tui/keys.yaml), [`tui/tree/*.yaml`](tui/tree/) | The terminal interface, its keys and its screen trees |
| [TUI-RUNTIME] | [`tui/runtime.md`](tui/runtime.md) | The variables, files, sockets and processes of the terminal interface |
| [TUI-TEXTS] | [`tui/texts.md`](tui/texts.md), [`tui/texts/<lang>.json`](tui/texts/) | Every text the terminal interface shows, in every language |
| [WEB] | [`web/web.md`](web/web.md), [`web/keys.yaml`](web/keys.yaml), [`web/routes.yaml`](web/routes.yaml), [`web/aria/*.yaml`](web/aria/) | The web page, its keys, its routes and its accessibility trees, and the server `hmz web` |
| [WEB-RUNTIME] | [`web/runtime.md`](web/runtime.md) | The variables, files, sockets and processes of `hmz web` |
| [WEB-TEXTS] | [`web/texts.md`](web/texts.md), [`web/texts/<lang>.json`](web/texts/) | Every text the web page shows, in every language |
| [DESKTOP] | [`desktop/desktop.md`](desktop/desktop.md), [`desktop/menus.yaml`](desktop/menus.yaml) | The desktop application and its menus |
| [DESKTOP-RUNTIME] | [`desktop/runtime.md`](desktop/runtime.md) | The variables, files, sockets and processes of the desktop application |
| [FLOWS] | [`flow/flows.md`](flow/flows.md) | The behaviour of the flow API `hmz.flows` |
| [FLOW-STUBS] | [`flow/hmz/**/*.pyi`](flow/hmz/) | Every public signature of `hmz.flows` |
| [SDK] | [`sdk/sdk.md`](sdk/sdk.md) | The behaviour of the software development kit `hmz.sdk` |
| [SDK-STUBS] | [`sdk/hmz/**/*.pyi`](sdk/hmz/) | Every public signature of `hmz.sdk` |
| [SDK-RUNTIME] | [`sdk/runtime.md`](sdk/runtime.md) | The variables, files, sockets and processes of the software development kit |

**2.2** A document of the protocol MUST cite only the following: [CONCEPTS]; README; the documents
of its own component; the documents of every component its component depends on (Section 1.2); and
documents outside the protocol.

**2.3** [CONCEPTS] MUST cite no other document of the protocol.

**2.4** [FLOW-STUBS] and [SDK-STUBS] state every public Python name of `hmz.flows` and of `hmz.sdk`
and its signature; [FLOWS] and [SDK] state their behaviour.

**2.5** The underscore-prefixed class attributes that [FLOW-STUBS] declares on the role types of
`hmz.flows` (`_permission`, `_skills`, `_tools`, `_clis`, `_cpu_count`, `_memory`, `_gpu_count`,
`_gpu_memory` and `_image`) are public names of the flow API: the earlier names of `permission`,
`skills`, `tools`, `clis`, `cpu_count`, `memory`, `gpu_count`, `gpu_memory` and `image`.

## 3. Conventions

### 3.1. Requirements Language

**3.1.1** The key words "MUST", "MUST NOT" and "MAY" in the documents of the protocol are to be
interpreted as described in BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all
capitals, as shown here.

**3.1.2** MUST states an absolute requirement on the subject of its paragraph, and MUST NOT an
absolute prohibition.

**3.1.3** MAY states a permission: the subject of the paragraph is free to do the thing or not, and
every other party MUST accept either.

**3.1.4** A block that begins with the marker `> Informative:` states no requirement.

**3.1.5** Every quoted identifier, string and message is reproduced exactly as hmz emits or accepts
it.

**3.1.6** A grammar is given in ABNF [RFC5234] [RFC7405] in a fenced `abnf` block, or in a notation
the document defines before its first use.

### 3.2. Numbering and Citation

**3.2.1** Every normative paragraph of the protocol carries a number, written in bold at its start,
that continues the number of the section or subsection it stands in.

**3.2.2** A paragraph is cited as a section is: `Section 4.6.2.1` names the first paragraph of
Section 4.6.2.

**3.2.3** A citation without a document tag names a section or paragraph of the document it appears
in; a citation of another document of the protocol gives that document's tag, as `Section 3.4 of
[HMZ-EXEC]`, and a citation of this file names it README, as `Section 3.2 of README`.

**3.2.4** A document of the protocol is cited by the tag Section 2.1 gives it; a tag names every
file its row lists.

**3.2.5** The protocol never calls an epic a run; the word run appears as a name only inside a quoted
identifier, string or message.

## 4. Writing Rules

**4.1** Every document of the protocol follows the rules below. The Vale styles in
`.vale/styles/Protocol/` check rules 1, 3, 4 and 7, `uv run vale <file>` runs them on one file, and
`uv run pre-commit run --all-files` runs them on every document.

1. A requirement uses one of the keywords MUST, MUST NOT and MAY of BCP 14 (RFC 2119 and RFC 8174).
   The protocol uses no other keyword of BCP 14.
2. Every normative paragraph carries a number under Section 3.2.
3. A quantity carries a number and a unit. A duration is in milliseconds or seconds, a size in
   bytes, and a count is an integer.
4. A list is closed: it names every member.
5. A text that an interface shows is quoted exactly as the interface shows it.
6. A citation of a document outside the protocol names a fixed version of that document.
7. The protocol states every external interface of each component, the interfaces other components
   of hmz call included; it does not state what happens inside one component.
8. Behaviour is stated as states, transitions, invariants and mappings from an input to its result,
   never as a sequence of steps.

## 5. References

### 5.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC5234]** Crocker, D., Ed., and P. Overell, "Augmented BNF for Syntax Specifications: ABNF",
  STD 68, RFC 5234, January 2008, <https://www.rfc-editor.org/info/rfc5234>.
- **[RFC7405]** Kyzivat, P., "Case-Sensitive String Support in ABNF", RFC 7405, December 2014,
  <https://www.rfc-editor.org/info/rfc7405>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`concepts.md`](concepts.md).
- **[HMZ-EXEC]** "The Humanize Protocol: the command `hmz exec`",
  [`cli/hmz-exec.1.md`](cli/hmz-exec.1.md).
- **[FLOWS]** "The Humanize Protocol: The Flow API", [`flow/flows.md`](flow/flows.md).
- **[FLOW-STUBS]** The stub files under [`flow/hmz/`](flow/hmz/).
- **[SDK]** "The Humanize Protocol: Software Development Kit", [`sdk/sdk.md`](sdk/sdk.md).
- **[SDK-STUBS]** The stub files under [`sdk/hmz/`](sdk/hmz/).
