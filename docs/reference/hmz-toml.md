---
title: hmz.toml
description: Every type and key of the hmz.toml that describes a flow, a catalogue, an env driver, a harness driver and a ref, how it is checked, and the archives and URLs a driver's may name.
---

# hmz.toml

A flow, a catalogue, an env driver and a harness driver are each a directory whose root holds
an `hmz.toml`; a driver may also be an archive of one. The file says which of five things the
directory is: one of those four, or a `ref`, an entry of a catalogue that stands for a flow
somewhere else, or a driver behind a ref. To write one step by step,
see [Anatomy of a flow](../builder/flow.md#write-a-flow) and
[Publish and version a flow](../builder/publishing.md).

## Common keys

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `format` | string | yes | `"0"` for a package written in Python against Humanize's modules, `"1"` for one that is a program of its own. A catalogue and a ref read the same in both. A number, as in `format = 0`, is refused. |
| `type` | string | yes | `flow`, `flowverse` (a catalogue), `env-driver`, `harness-driver` or `ref`. Any other is refused. |

Any other key the type does not define is ignored, so a file written for a later Humanize of
the same format still reads. The tables `[exec]` and `[driver]` of a driver of format `"1"`, and
the `[exec]` of a flow of that format, are the exception: a key they do not define is refused.

### The two formats

Humanize runs every flow and every driver in a process of its own, and speaks JSON-RPC 2.0 with
it. The format says whose program that process is:

| Format | The process | Say in `hmz.toml` |
| --- | --- | --- |
| `"0"` | Humanize's own Python worker or driver host, which imports your code. | Which function or object of yours it calls: `[entries.<key>] function`, or `[driver] object`. |
| `"1"` | Yours, in any language. | The command that starts it: `[exec] command`. |

`[exec]`, of format `"1"` alone:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `command` | array of strings | yes | The program and its arguments, started in the package's directory. |
| `setup` | array of strings | no | A command that builds the package, such as `make`. A driver's runs once in the package's directory as it is installed. A flow's runs once for each commit on each machine that fetched it by its id, in a copy of the checkout made for it, before a worker of it is first started there; never for a flow named by a path. |
| `exec-command` | array of strings | no | Env drivers only: what runs a command on a machine that no command line reaches, started as `<exec-command...> <handle> -- <argv...>`. A driver that answers `exec` as a sandbox's target needs it. |

What the program speaks is in the repository, under
[`protocol/`](https://github.com/humanfia/humanize/tree/main/protocol):

| Package | Speaks | Over |
| --- | --- | --- |
| A flow | [`protocol/flow/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/flow/openrpc.json) | The Unix socket that `HMZ_FLOW_CALLBACK=<token>:<socket>` names |
| An env driver | [`protocol/envdriver/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/envdriver/openrpc.json) | Its standard input and output, one JSON object a line |
| A harness driver | [`protocol/harnessdriver/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/harnessdriver/openrpc.json) | Its standard input and output, one JSON object a line |

## `flow`

```toml
format = "0"
type = "flow"
name = "Ralph loop"
description = "The task again and again, a fresh session every round."

[entries.main]
function = "__init__:ralph_loop"
name = "Ralph loop"
description = "The task again and again, a fresh session every round."
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | format `"0"` | What the flow is shown as. |
| `description` | string | no | One line about the flow. Default `""`. |
| `dependencies` | array of strings | no | [PEP 508](https://peps.python.org/pep-0508/) requirements: what a flow of format `"0"` imports beyond the standard library, `hmz.flows` and what `hmz-flowrt` depends on, `hmz-sdk` for `hmz.sdk` among them. A URL in one is `https://` or `git+https://`, and holds no `$`. Installed for the flow an epic runs; a flow it loads must find each met where its worker runs, or loading it is refused with `FlowDefinitionError` naming it. Checked in format `"1"` too, and not installed for it. Default `[]`. See [Use other Python packages](../builder/flow.md#use-other-python-packages). |
| `exec` | table | format `"1"` | [The program that runs it](#the-two-formats). |
| `entries` | table | format `"0"` | The entry points, at least one, each a table `[entries.<key>]`. `main` is the one a path or an id without `:<key>` names. |

Each `[entries.<key>]`:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `<key>` | table name | yes | What the entry point is called after the `:` of a path or an id, as in `./flows/review:fix`. Matches `[A-Za-z0-9_][A-Za-z0-9_.-]*`. |
| `function` | string | format `"0"` | `<module>:<function>`. `<module>` is a dotted path from the flow's root, `__init__` for its own `__init__.py`; each part and `<function>` is a Python identifier that is not a keyword. In format `"1"`, only an entry that another flow calls with `hmz.flows.load` needs one. |
| `name` | string | no | Shown instead of the `@flow` function's own name. Default `""`. |
| `description` | string | no | Shown instead of the function's docstring. Default `""`. |

A flow is named by its path, as `./flows/review`, or its id, as
`github.com/alex/review-flow/review`, then `:<key>` for an entry point other than `main`.
Naming one that has no entry point of that key is refused with the keys it has. When a flow of
format `"0"` is loaded, the object `function` names must be a function decorated with `@flow`; anything else
raises `FlowDefinitionError`. Nothing is imported to show a flow: showing it reads only its
`hmz.toml`. A flow whose `hmz.toml` has the keys `id` or `url` of earlier releases reads as
ever: they are ignored.

A flow of format `"1"` names the program that runs it instead:

```toml
format = "1"
type = "flow"
name = "Review"

[exec]
command = ["./bin/review-flow"]
setup = ["make", "build"]

[entries.main]
description = "Reviews what changed, round after round."
```

## `flowverse`

A catalogue: a directory, in a repository, that lists flows by their ids.

```toml
format = "0"
type = "flowverse"
name = "Team flows"
description = "The flows the team runs."
flows = "verse"
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | yes | What the catalogue is shown as. |
| `description` | string | no | One line about it. Default `""`. |
| `flows` | string | yes | The directory its entries are in, relative to its root, written with `/`; `.` for the root itself. It may not be absolute or hold `..`. |

Under `flows`, each directory holding an `hmz.toml` is an entry: a `ref` of `of = "flow"`. An
entry that is not, or does not validate, is listed as skipped with the reason. See
[Publish and version a flow](../builder/publishing.md#list-a-flow-in-a-catalogue).

## `ref`

A ref stands for something somewhere else: a flow, as an entry of a catalogue, or a driver given
to `hmz driver env install` or `hmz driver harness install`.

```toml
format = "0"
type = "ref"

[ref]
of = "flow"
id = "github.com/alex/review-flow/review"
description = "An agent reviews a change until a second agent agrees."
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `ref` | table | yes | What it stands for and where that is, below. |

`[ref]`:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `of` | string | yes | The type of what it stands for: `flow`, `env-driver` or `harness-driver`. |
| `id` | string | a flow's | The flow's id, as `-f` takes one. |
| `description` | string | no | One line about the flow, shown without fetching it. Default `""`. |
| `url` | string | a driver's | Where the driver is: a [git or archive URL](#urls), or a path relative to the directory holding this `hmz.toml` (for an archive, the directory holding the archive). |

What a ref stands for is told by `of` alone: nothing is fetched to know it. A flow whose own
`hmz.toml` is a ref is refused where it is loaded, saying what it names, and followed nowhere.

### A ref to a driver

Given to `hmz driver env install` or `hmz driver harness install`, a ref of `of = "env-driver"`
or `of = "harness-driver"` is followed once: what its `url` points at must say that `type`, and
a ref that reaches another ref is refused.

## `env-driver`

An env driver opens the environments of one kind of machine: the `docker` of
`-e docker@<runtime>/<path>`. It runs in a process of its own. To write one, see
[Env drivers](../builder/env-drivers.md).

```toml
format = "0"
type = "env-driver"
id = "e2b"
name = "E2B"
description = "Sandboxes in E2B's cloud."
url = "git+https://github.com/alex/e2b-driver"
dependencies = ["e2b>=1.5"]
requires-python = ">=3.12"

[driver]
object = "e2b_driver:E2BDriver"
env-mixins = ["cpu", "memory", "image"]
pool = "compute"
here-default = false
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `id` | string | yes | The driver `-e` names. Matches `[a-z][a-z0-9-]*`. |
| `name` | string | yes | What the driver is shown as. |
| `description` | string | no | One line about it. Default `""`. |
| `url` | string | no | Where it is published: a [git or archive URL](#urls), not a path. |
| `exec` | table | format `"1"` | [The program that runs it](#the-two-formats). |
| `dependencies` | array of strings | no | Format `"0"`: [PEP 508](https://peps.python.org/pep-0508/) requirements, installed for the Python Humanize runs drivers on. The URL of one may name no variable of the environment (`${NAME}`). Default `[]`. |
| `requires-python` | string | no | Format `"0"`: a [PEP 440](https://peps.python.org/pep-0440/) version specifier. A driver whose specifier excludes the Python Humanize runs drivers on is skipped, and refused when installed. |
| `driver` | table | format `"0"` | What the driver is and can do, below. |

`[driver]`:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `object` | string | format `"0"` | `<module>:<object>`, the module a dotted path from the driver's root; each part a Python identifier that is not a keyword. The object implements `hmz.envdrivers.EnvDriver`. |
| `env-mixins` | array of strings | no | The machine mixins of `hmz.flows` a role on it may be declared with, none twice: `cpu` (`CPUEnvMixin`), `memory` (`MemoryEnvMixin`), `gpu` (`GPUEnvMixin`), `image` (`ImageEnvMixin`). `ComputeEnvMixin` needs `cpu` and `memory`, `AcceleratedEnvMixin` those and `gpu`. A shell, files and git need none: every driver serves them. Default `[]`, which serves none: a role that declares one is refused on the driver. A `format = "0"` package that leaves the key out is still taken for such a role where it is named -- by `-e`, `--flow-env`, a `fallback` or the flow's own default -- but is never chosen by itself for one. |
| `pool` | string | no | The pool roles it fills: `accelerated` for those of `AcceleratedEnvPoolMixin` and below, `compute` for those of `ComputeEnvPoolMixin` and below, `none` for none. Default `none`. |
| `here-default` | boolean | no | Whether `-e <role>=<id>/<path>`, naming no runtime, is a machine on this one that no runtime has to be saved for, opened with the driver's defaults. Default `false`. |
| `address` | string | no | A Python regular expression the whole of `<address>` in `-e <role>=<id>@[<address>]/<path>` must match, for a machine nobody saved a runtime for. The driver must then read addresses: in Python, as an `hmz.envdrivers.CanAddress`. Absent: brackets after the id are refused. |

A driver of format `"1"`:

```toml
format = "1"
type = "env-driver"
id = "sandbox"
name = "My sandbox"

[exec]
command = ["./bin/sandbox-driver"]
exec-command = ["./bin/sandbox-driver", "exec"]

[driver]
env-mixins = ["cpu", "memory"]
pool = "compute"
```

`hmz driver env list` reads metadata, and starts no driver. Asking for runtime schemas starts
the active drivers.
Project sources under `.hmz/envdrivers/` appear as skipped. Run
`hmz driver env install ./.hmz/envdrivers/ID` to activate a copy.

### Where drivers are found

| Place | Path |
| --- | --- |
| `user` | `~/.local/share/hmz/envdrivers/`. `hmz driver env install` puts one given by a path or a URL in `<id>/` here. |
| `builtin` | Shipped with Humanize. |

An id is answered by the first place in that order that holds one; the ones it hides are listed
as shadowed. Within one place, the first entry of an id is taken and a later one skipped.

### Dependencies

For both driver types, install only trusted code. That includes the packages a driver
depends on: their code runs as you, and installing them can tell the hosts they come from what
the daemon's environment variables hold. Installation skips `.venv`, `.git`
and `__pycache__`. The copy must contain no symbolic links or local dependency
references. The data directory itself may be a symlink. Reinstall after editing
the source and restart processes that already loaded the old copy.

`hmz driver env install` installs `dependencies` with `uv pip install --target` for the Python
Humanize runs drivers on, into `~/.cache/hmz/envdrivers/<id>/<digest>/site/`, where `<digest>` is of the
requirements and that Python. They are installed before the driver is copied into place; if
that fails, nothing is installed. Where the daemon's `PATH` has no `uv`, `pip install --target` of
that Python installs them; with neither, the driver is refused. A driver of format `"1"`
names none: its `setup` prepares what it needs.

## `harness-driver`

A harness driver drives one coding agent CLI: the `claude` of `-a <role>=claude/<model>`. It
runs in a process of its own. To write one, see [Harness drivers](../builder/harness-drivers.md).

```toml
format = "0"
type = "harness-driver"
id = "my-cli"
name = "My CLI"
description = "My coding agent, on my models."
url = "git+https://github.com/alex/my-cli-driver"
dependencies = ["my-cli-sdk>=2"]
requires-python = ">=3.13"

[driver]
object = "my_cli_driver:MyCli"
aliases = ["mine"]
agent-mixins = ["fork", "steering"]
reflective = ["cli", "mcp"]
environment = true
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `id` | string | yes | The harness `-a` names. Matches `[a-z][a-z0-9-]*`. |
| `name` | string | yes | What the harness is shown as: the product's own name. |
| `description` | string | no | One line about it. Default `""`. |
| `url` | string | no | Where it is published: a [git or archive URL](#urls), not a path. |
| `exec` | table | format `"1"` | [The program that runs it](#the-two-formats). |
| `dependencies` | array of strings | no | Format `"0"`: [PEP 508](https://peps.python.org/pep-0508/) requirements, installed for the Python Humanize runs drivers on. The URL of one may name no variable of the environment (`${NAME}`). Default `[]`. |
| `requires-python` | string | no | Format `"0"`: a [PEP 440](https://peps.python.org/pep-0440/) version specifier. A driver whose specifier excludes the Python Humanize runs drivers on is skipped, and refused when installed. |
| `driver` | table | format `"0"` | What the driver is and serves, below. |

`[driver]`:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `object` | string | format `"0"` | `<module>:<object>`, the module a dotted path from the driver's root; each part a Python identifier that is not a keyword. The object implements `hmz.harnessdrivers.HarnessDriver`, or is a class whose instance made with no arguments does; its profile's `name` is the `id` and its `aliases` hold every name of the driver's. |
| `aliases` | array of strings | no | The other names `-a` may call it by, each matching `[a-z][a-z0-9-]*`, none twice and not the `id`. Default `[]`. |
| `agent-mixins` | array of strings | no | The agent mixins of `hmz.flows` its agents serve, none twice: `fork-in-place`, `fork`, `blocking-pre-tool-use-hook`, `goal-command`, `loop-command`, `memory`, `steering`, `permission-request-hook`, `subagent-start-hook`, `subagent-stop-hook`, `ask-user-hook` -- each mixin's class name in kebab case without `AgentMixin`. A `HarnessAgent` role bound to the driver may declare these alone. Default `[]`. |
| `reflective` | array of strings | no | The modes of a `ReflectiveTool` it takes: `mcp`, `cli`. Default `["cli", "mcp"]`, and `["mcp"]` where `environment = false`, which may not name `cli`. |
| `environment` | boolean | no | Whether its turns work in an environment. `false`: it starts no program, its turns are given no `env`, and its sessions are opened in the run's own workspace. Default `true`. |
| `order` | integer | no | Where the harness is offered among the harnesses, lower first; harnesses of one order are offered by id. Humanize's own give theirs in tens below 1000. Default `1000`. |

`hmz driver harness list` attempts to load active and shadowed drivers on the daemon's
machine. The install and remove responses also include this list. Project sources under
`.hmz/harnessdrivers/` are listed as skipped from their manifests alone. Run
`hmz driver harness install ./.hmz/harnessdrivers/ID` to activate a copy.

### Where harness drivers are found

| Place | Path |
| --- | --- |
| `user` | `~/.local/share/hmz/harnessdrivers/`. `hmz driver harness install` puts one given by a path or a URL in `<id>/` here. |
| `builtin` | Shipped with Humanize. |

A name -- an `id` or an alias -- is answered by the first place in that order that holds one;
the drivers it hides are listed as shadowed. Within one place, the first entry of an id is
taken, and an entry naming a name an earlier or nearer driver answers to is skipped. Every
harness Humanize ships is a `builtin` driver, so one of a nearer place under its id drives it
instead; one that will not load hides nothing, the next of its id being driven in its place.

`hmz driver harness install` installs `dependencies` as an env driver's are, into
`~/.cache/hmz/harnessdrivers/<id>/<digest>/site/`, which goes last on the module path of the
driver's process. Those of a driver built into Humanize are installed there the first time an
agent of it is driven.

## Where each type is taken

Every place a catalogue's entries or drivers are found in is searched the same way, all the way down:

- A directory holding an `hmz.toml` is an entry, and nothing under it is searched.
- So is a file named `*.zip`, `*.tar`, `*.tar.gz`, `*.tgz` or `*.tar.xz` holding an
  `hmz.toml` at its root or inside its one top-level directory.
- A name starting with `.` or `_` is skipped. The directory searched is never an entry itself.
- A symbolic link leading outside the directory searched is followed only to an entry, and an
  entry reached twice through links is found once.

| Place | Types taken | Others |
| --- | --- | --- |
| A catalogue's `flows` directory | a `ref` to a `flow` | Skipped with the reason. |
| [The places drivers are found in](#where-drivers-are-found) | `env-driver` | Skipped with the reason. |
| [The places harness drivers are found in](#where-harness-drivers-are-found) | `harness-driver` | Skipped with the reason. |

An entry whose `hmz.toml` cannot be read, does not validate, or has an `id` an earlier entry of
the same place already has, is skipped. `hmz flow list` and `hmz driver env list` print what
was skipped and why. A flow is not searched for: it is read where its path or its id says.

## Archives

| Rule | Detail |
| --- | --- |
| Formats | `.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`, told by the end of the file's name, in any case. |
| Where `hmz.toml` is | At the archive's root, or inside its one top-level directory. Names starting with `.` and `__MACOSX` beside that directory do not count. |
| Refused | A member with an absolute path or `..`, a symbolic or hard link, two files of one name, more than 100,000 members, or more than 4 GiB unpacked. Also an encrypted or damaged archive. |
| Unpacked to | `${XDG_CACHE_HOME:-~/.cache}/hmz/archives/<sha256>/`, named by the SHA-256 of the archive's bytes, once per content. See [Files on disk](files.md#the-cache-directory). |

## URLs

A driver's `url`, and a ref to a driver, take these. A flow is named by a path or an id instead.

| Form | For | Example |
| --- | --- | --- |
| `git+<scheme>://<repository>[@<ref>][#<dir>]` | every `url` | `git+https://github.com/alex/drivers@v1.0.0#sandbox` |
| `https://…` ending in an archive extension, with no `#` | every `url` | `https://example.com/sandbox.tar.gz` |
| A path, absolute or relative, or starting with `~` | a `ref`'s only | `../sandbox`, `~/drivers/sandbox.zip` |

- `<scheme>` is `https`, `ssh` or `file`. `http` and `git` are read too, but nothing is fetched
  over them, since nothing protects it on the way: a ref by one is refused. A repository URL
  names a host, except with `file`.
- `@<ref>` is a branch, a tag or a commit, and may hold a `/`, as `@feat/x` does. It starts at
  the first `@` inside a part of the repository's path; an `@` that starts a part, as in
  `/@scope/repo`, is the path's. Without it, the repository's default branch is used. A branch or a tag is named in full: `@x` is never `feat/x`. Where a
  branch and a tag share a name, the branch is taken; `@refs/tags/x` is the tag. A commit may be
  written short. What git works out from a name, such as `@main~1`, is
  refused.
- `#<dir>` is a directory inside the repository, written with `/`, with no `..` and not
  absolute.
