---
title: hmz.toml
description: Every type and key of the hmz.toml that describes a flow, a flowverse, an env driver, a harness driver and a ref to any of them, how it is checked, the archives and URLs it may name, and how tags become versions.
---

# hmz.toml

A flow, a flowverse, an env driver and a harness driver are each a directory, or an archive of
one, whose root holds an `hmz.toml`. The file says which of five things the directory is: one of
those four, or a `ref` to one of them that is somewhere else. To write one step by step,
see [Anatomy of a flow](../builder/flow.md#write-a-flow) and
[Publish and version a flow](../builder/publishing.md).

## Common keys

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `format` | string | yes | `"0"` for a package written in Python against Humanize's modules, `"1"` for one that is a program of its own. A flowverse and a ref read the same in both. A number, as in `format = 0`, is refused. |
| `type` | string | yes | `flow`, `flowverse`, `env-driver`, `harness-driver` or `ref`. Any other is refused. |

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
| `setup` | array of strings | no | A command run once in the package's directory as it is installed, such as a build. |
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
id = "ralph_loop"
name = "Ralph loop"
description = "The task again and again, a fresh session every round."
url = "git+https://github.com/humanfia/flows#ralph_loop"

[entries.ralph_loop]
function = "__init__:ralph_loop"
name = "Ralph loop"
description = "The task again and again, a fresh session every round."
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `id` | string | yes | What the flow is called and run by. Matches `[a-z][a-z0-9_-]*`. Unique within one folder of flows or one flowverse. |
| `name` | string | format `"0"` | What the flow is shown as. |
| `description` | string | no | One line about the flow. Default `""`. |
| `url` | string | no | Where the flow is published: a [git or archive URL](#urls), not a path. |
| `dependencies` | array of strings | no | [PEP 508](https://peps.python.org/pep-0508/) requirements: what a flow of format `"0"` imports beyond the standard library, `hmz.flows` and what `hmz-flowrt` depends on, `hmz-sdk` for `hmz.sdk` among them. A URL in one is `https://` or `git+https://`, and holds no `$`. Checked in format `"1"` too, and not installed for it. Default `[]`. See [Use other Python packages](../builder/flow.md#use-other-python-packages). |
| `exec` | table | format `"1"` | [The program that runs it](#the-two-formats). |
| `entries` | table | format `"0"` | The entry points, at least one, each a table `[entries.<key>]`. |

Each `[entries.<key>]`:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `<key>` | table name | yes | What the entry point is called in `<id>:<key>`. Matches `[A-Za-z0-9_][A-Za-z0-9_.-]*`. |
| `function` | string | format `"0"` | `<module>:<function>`. `<module>` is a dotted path from the flow's root, `__init__` for its own `__init__.py`; each part and `<function>` is a Python identifier that is not a keyword. In format `"1"`, only an entry that another flow calls with `hmz.flows.load` needs one. |
| `name` | string | no | Shown instead of the `@flow` function's own name. Default `""`. |
| `description` | string | no | Shown instead of the function's docstring. Default `""`. |

For a project flow use `@local/<id>:<key>`, or `@local/<id>` for a single entry point.
Bare names search only user and installed flows. Naming a flow
of several entry points by its `id` alone is refused with the keys it has. When a flow of
format `"0"` is loaded, the object `function` names must be a function decorated with `@flow`; anything else
raises `FlowDefinitionError`. Nothing is imported to list flows: listing reads only the
`hmz.toml` files.

A flow of format `"1"` names the program that runs it instead:

```toml
format = "1"
type = "flow"
id = "review"
name = "Review"

[exec]
command = ["./bin/review-flow"]
setup = ["make", "build"]

[entries.review]
description = "Reviews what changed, round after round."
```

## `flowverse`

```toml
format = "0"
type = "flowverse"
name = "Team flows"
description = "The flows the team runs."
url = "git+https://github.com/alex/flowverse"
flows = "flows"
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | yes | What the flowverse is shown as. |
| `description` | string | no | One line about it. Default `""`. |
| `url` | string | no | Where it is published: a [git or archive URL](#urls), not a path. |
| `flows` | string | yes | The directory its entries are searched in, relative to its root, written with `/`; `.` for the root itself. It may not be absolute or hold `..`. |

Under `flows`, an entry is a `flow` the flowverse holds or a `ref` of `of = "flow"`, or an
`env-driver` it holds or a `ref` of `of = "env-driver"`, which are listed apart as its drivers. See
[Publish and version a flow](../builder/publishing.md#list-a-flow) for how each is listed.

## `ref`

A ref stands for a flow, a flowverse, an env driver or a harness driver that is somewhere else.

```toml
format = "0"
type = "ref"

[ref]
of = "flow"
url = "git+https://github.com/alex/review-flow#review"
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `ref` | table | yes | What it stands for and where that is, below. |

`[ref]`:

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `of` | string | yes | The type of what it stands for: `flow`, `flowverse`, `env-driver` or `harness-driver`. |
| `url` | string | yes | Where it is: a [git or archive URL](#urls), or a path relative to the directory holding this `hmz.toml` (for an archive, the directory holding the archive). |

What a ref stands for is told by `of` alone: nothing is fetched to know it. Once what it points
at is fetched, its `hmz.toml` must say `type` = `of`; anything else is refused with the reason.
A ref that reaches another ref is refused too: a ref is followed once, never on to another.

### A ref to a flow

A ref of `of = "flow"` is taken only inside a flowverse. It is listed under the id its URL ends
in: the last part of the directory after `#`, else the repository's name without `.git`, else
the archive's or the path's name without its archive extension. That id must match
`[a-z][a-z0-9_-]*`, and every version must hold an `hmz.toml` of type `flow` with the same
`id`; a version that does not is refused when installed and passed over until the flowverse is
fetched again. That holds for the one ref an `@<ref>` names as for a tag: a ref whose
`@<ref>` was found to hold no such flow is skipped with the reason, and not fetched again.

A flowverse lists each flow with the entry points its `hmz.toml` declares, read without
importing anything. For a ref they are read off its default version only once that
version is on the daemon's machine, as an install leaves it, or where its `url` is a path:
nothing is fetched just to list them.

### A ref to a flowverse

```toml
format = "0"
type = "ref"

[ref]
of = "flowverse"
url = "git+https://github.com/alex/flowverse"
```

A ref of `of = "flowverse"` is taken only in a folder of your own flows, `.hmz/flows/` in a
project or `~/.local/share/hmz/flows/`. The flowverse is named after the directory holding the
`hmz.toml`, or the archive's name without its extension. The name matches
`[A-Za-z0-9][A-Za-z0-9._-]*` and is not `official`, `local` or `user`. When two refs give one
name, your user ref takes precedence over the project's. Within each folder the
shallower ref wins. `hmz flow source list` prints the other ref and the reason under `skipped`.
`hmz flow source add` writes `<name>/hmz.toml` of this kind into `~/.local/share/hmz/flows/`.

Each flowverse is listed with its `origin`: `builtin` for `official`, `workspace` for one a
ref in the project's `.hmz/flows/` names, and `user` for any other. A ref `add`
wrote and one you wrote by hand into `~/.local/share/hmz/flows/` are alike, so both are
`user`.

### A ref to an env driver

Inside a flowverse, a ref of `of = "env-driver"` is listed among its drivers under the id its
URL ends in, which must match `[a-z][a-z0-9-]*`, with versions as a ref to a flow has them.
Given to `hmz driver env install`, it is followed once.

### A ref to a harness driver

A ref of `of = "harness-driver"`, given to `hmz driver harness install`, is followed once.
Flowverses do not list harness drivers yet: inside one, it is skipped with the reason.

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
| `flowverse` | `~/.local/share/hmz/flowverses/<verse>/envdrivers/`. `hmz driver env install @<verse>/<id>` puts one the flowverse lists in `<id>/` here. |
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
Humanize runs on, into `~/.cache/hmz/envdrivers/<id>/<digest>/site/`, where `<digest>` is of the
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
| `object` | string | format `"0"` | `<module>:<object>`, the module a dotted path from the driver's root (Humanize's own: from Humanize's, `hmz.harnessdrivers.builtin.<pkg>.<pkg>_driver:<Name>Driver`, `<pkg>` the id with `-` written `_`); each part a Python identifier that is not a keyword. The object implements `hmz.harnessdrivers.HarnessDriver`, or is a class whose instance made with no arguments does; its profile's `name` is the `id` and its `aliases` hold every name of the driver's. |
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
| `flowverse` | `~/.local/share/hmz/flowverses/<verse>/harnessdrivers/`. Flowverses do not list harness drivers yet. |
| `builtin` | Shipped with Humanize. |

A name -- an `id` or an alias -- is answered by the first place in that order that holds one;
the drivers it hides are listed as shadowed. Within one place, the first entry of an id is
taken, and an entry naming a name an earlier or nearer driver answers to is skipped. Every
harness Humanize ships is a `builtin` driver, so one of a nearer place under its id drives it
instead; one that will not load hides nothing, the next of its id being driven in its place.

`hmz driver harness install` installs `dependencies` as an env driver's are, into
`~/.cache/hmz/harnessdrivers/<id>/<digest>/site/`, which goes last on the module path of the
driver's process. Those of a driver built into Humanize are installed there the first time an
agent of it is driven, unless that Python has them already, as Humanize's extra of its id
(`hmz[dsh]`) installs them.

## Where each type is taken

Every place is searched the same way, all the way down:

- A directory holding an `hmz.toml` is an entry, and nothing under it is searched.
- So is a file named `*.zip`, `*.tar`, `*.tar.gz`, `*.tgz` or `*.tar.xz` holding an
  `hmz.toml` at its root or inside its one top-level directory.
- A name starting with `.` or `_` is skipped. The directory searched is never an entry itself.
- A symbolic link leading outside the directory searched is followed only to an entry, and an
  entry reached twice through links is found once.

| Place | Types taken | Others |
| --- | --- | --- |
| `.hmz/flows/`, `~/.local/share/hmz/flows/` | `flow`, a `ref` to a `flowverse` | Skipped with the reason: a ref to a flow is followed only inside a flowverse. |
| A flowverse's `flows` directory | `flow`, `env-driver`, a `ref` to a `flow` or an `env-driver` | Skipped with the reason. |
| `<data>/flowverses/<verse>/installed/` | `flow` | Skipped with the reason. |
| [The places drivers are found in](#where-drivers-are-found) | `env-driver` | Skipped with the reason. |
| [The places harness drivers are found in](#where-harness-drivers-are-found) | `harness-driver` | Skipped with the reason. |

An entry whose `hmz.toml` cannot be read, does not validate, or has an `id` an earlier entry of
the same place already has, is skipped. `hmz flow list` and `hmz flow source show` print what
was skipped and why.

## Archives

| Rule | Detail |
| --- | --- |
| Formats | `.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`, told by the end of the file's name, in any case. |
| Where `hmz.toml` is | At the archive's root, or inside its one top-level directory. Names starting with `.` and `__MACOSX` beside that directory do not count. |
| Refused | A member with an absolute path or `..`, a symbolic or hard link, two files of one name, more than 100,000 members, or more than 4 GiB unpacked. Also an encrypted or damaged archive. |
| Unpacked to | `${XDG_CACHE_HOME:-~/.cache}/hmz/archives/<sha256>/`, named by the SHA-256 of the archive's bytes, once per content. See [Files on disk](files.md#the-cache-directory). |

## URLs

| Form | For | Example |
| --- | --- | --- |
| `git+<scheme>://<repository>[@<ref>][#<dir>]` | every `url` | `git+https://github.com/alex/flows@v1.0.0#review` |
| `https://…` ending in an archive extension, with no `#` | every `url` | `https://example.com/review.tar.gz` |
| A path, absolute or relative, or starting with `~` | a `ref`'s only | `../review`, `~/flows/review.zip` |

- `<scheme>` is `https`, `ssh` or `file`. `http` and `git` are read too, but nothing is fetched
  over them, since nothing protects it on the way: a ref by one is refused. A repository URL
  names a host, except with `file`.
- `@<ref>` is a branch, a tag or a commit, and may hold a `/`, as `@feat/x` does. It starts at
  the first `@` inside a part of the repository's path; an `@` that starts a part, as in
  `/@scope/repo`, is the path's. Without it, the repository's default branch is used, or for
  a ref to a flow, its tags. A branch or a tag is named in full: `@x` is never `feat/x`. Where a
  branch and a tag share a name, the branch is taken; `@refs/tags/x` is the tag. A commit may be
  written short, but not for a flowverse. What git works out from a name, such as `@main~1`, is
  refused.
- `#<dir>` is a directory inside the repository, written with `/`, with no `..` and not
  absolute.

## Versions from tags

A ref to a flow whose `url` is a git URL with no `@<ref>` has the repository's tags as its
versions:

| Tag | Kind |
| --- | --- |
| `v<semver>`, such as `v1.2.0` or `v1.3.0-rc.1` | In order, by [SemVer](https://semver.org/). A pre-release part makes it a prerelease. |
| `<dir>-v<semver>`, such as `review-v1.2.0` | In order too, where `<dir>` is the last part of the URL's `#<dir>`. |
| `<other>-v<semver>`, such as `goal-v2.0.0` under `#review` | Not listed: a tag of another flow of the same repository. Only where the URL has a `#<dir>`. |
| Any other tag | Listed and installable by name; never ordered, never the default and never offered as an update. |

A repository that holds several flows, one per directory, tags each one's versions
`<dir>-v<semver>`. A ref to one of them with `#<dir>` lists its own tags, the plain
`v<semver>` ones, and the tags of no such form, but never another flow's. A ref with no
`#<dir>` takes the whole repository as one flow and lists every tag.

| Flow | Versions |
| --- | --- |
| Held in the flowverse | One, `current`: what the flowverse holds now. |
| A ref with `@<ref>` | One, the ref. In order if the ref is a SemVer tag as above. |
| A ref to an archive or a path | One, `current`. |
| A ref with neither | Every tag, the ones in order newest first, then the rest by name. A repository with no tags is skipped. |

Installing with no version takes the newest version in order that is not a prerelease, else the
newest prerelease, else the one version there is. An update is offered only from a version in
order to a newer one in order, and to a prerelease only from a prerelease. The tags of a
repository are asked once after each fetch of the flowverse.
