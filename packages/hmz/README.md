# Humanize _(hmz)_

![Humanize](https://socialify.git.ci/humanfia/humanize/image?description=1&font=Raleway&forks=1&issues=1&logo=https%3A%2F%2Fraw.githubusercontent.com%2Fhumanfia%2Fhumanize%2Frefs%2Fheads%2Fmain%2Fdocs%2Fpublic%2Flogo.svg&name=1&owner=1&pattern=Circuit+Board&pulls=1&stargazers=1&theme=Auto)

The agent flow system for token maxxing.

Humanize is infrastructure, not a flow. A flow is a program that says what to ask and of
whom; Humanize is what it runs on. It schedules the many different nous a flow asks for -- a
nous is a harness, an account, a model and an effort -- gives each agent an environment to work
in, on this machine, over SSH, in a container or on a cluster, holds the whole run to one
budget, and keeps the record it can be resumed and traced from.

## Table of Contents

- [Background](#background)
- [Install](#install)
- [Usage](#usage)
- [Contributing](#contributing)
- [License](#license)

## Background

Where Humanize is going, which is not a measurement of where it is: one flow driving a million
agents in a million environments for a month, on one task. A task of that size is not
done by one model in one session, so what Humanize is built around is the scheduling: many
different nous, with retries and fallback from one to the next, on as many machines as the work
needs. It ships no flow of its own.

## Install

### Humanize Desktop

Humanize Desktop is the page of `hmz web` in a window of its own. Download it from the
[latest release](https://github.com/humanfia/humanize/releases/latest):
`humanize-<version>-macos-universal.dmg` on macOS, where you install Humanize CLI as below
too, or `humanize-<version>-windows-x64-setup.exe` on Windows, where the app installs `hmz`
itself, in WSL 2 (`wsl --install`).
[Install and update](https://humanfia.ai/humanize/user/install) says how to open it the
first time.

### Humanize CLI

Humanize CLI needs Python 3.13 or newer, [uv](https://docs.astral.sh/uv/), and a coding agent
CLI you are signed in to, such as Claude Code or Codex.

```sh
uv tool install --python '>=3.13' hmz
```

The first command that needs the daemon fetches it, `hmz-daemon`, with `coganchor`, which runs
the agents: about 49 MB, from the GitHub release of the same version. They are ready-made
programs for Linux on x86-64 and ARM64, and for macOS 11 or later on Apple silicon and Intel.
`hmz update --programs` fetches them ahead of time, and
[the daemon's programs](https://humanfia.ai/humanize/user/install#programs) says how to put them
on a machine that cannot reach GitHub.

The default `hmz` install includes the command line and the Python SDK. Install optional extras
for interfaces or Python-packaged agent backends:

- Interfaces: `[tui]` for the terminal interface, `[web]` for the browser page server.
- Agent backends: `[dsh]` for DeepSeek Harness, `[kimi]` for Kimi Code, `[litellm]` for litellm.
- `[all]` for every extra above.

```sh
uv tool install --python '>=3.13' 'hmz[tui,web]'
uv tool install --python '>=3.13' 'hmz[all]'
```

`hmz update` moves it to the newest release, with that release's programs, keeping the extras it
was installed with.
Running a plugin command whose extra is not installed exits with status `4` and prints the
install hint.

Humanize Desktop on macOS, SSH and WSL routes to a machine, and TCP and P2P listeners also need
the separate `hmz-connector` program there, from the same
[release](https://github.com/humanfia/humanize/releases/latest):
[Install the connector](https://humanfia.ai/humanize/user/install#install-the-connector).

Or run it without installing, from a copy uv caches -- `@latest` asks for the newest release:

```sh
uvx --python '>=3.13' hmz@latest version
uvx --python '>=3.13' --from 'hmz[web]' hmz web
```

## Usage

Run `hmz` with no arguments for the command and installed-plugin overview, `hmz version` for
versions, and `hmz doctor` to check this machine's setup.

Open the terminal interface in a repository (with `hmz[tui]`), on a chat with your coding agent;
`$<flow>` or `/flow <flow> <task>` starts a flow from there, and `/chat` comes back to the chat:

```sh
hmz tui
```

Or open every epic on this machine in a browser (with `hmz[web]`):

```sh
hmz web
```

Or keep the daemon running, with listeners for your other machines, in the foreground or as a
login service:

```sh
hmz serve
hmz service install
```

Ask another machine's daemon instead of this one's with `-t` / `--target`:

```sh
hmz chat list -t box
```

Or say one thing to an agent from your shell:

```sh
hmz chat start -a claude/claude-opus-5:high "What does this repository do?"
```

Humanize ships no flow: install one from the official
[flowverse](https://github.com/humanfia/flowverse) in `/flow`, under **Flowverses**, or write
your own in `.hmz/flows/`, in Python or as any program, with an `hmz.toml` manifest. Use
`@local/<id>` for a project flow. To run the installed `ralph_loop` from your shell with a budget:

```sh
hmz run -f ralph_loop -a agent=claude/claude-opus-5:high -p budget.cost=5 "Make the tests pass"
```

Or name a version by its repository and tag, with nothing installed:

```sh
hmz run -f git+https://github.com/humanfia/flows@ralph_loop-v0.2.0#ralph_loop \
    -a agent=claude/claude-opus-5:high -p budget.cost=5 "Make the tests pass"
```

A flow's environments can be put on another machine with `-e`: an ssh host, a docker container,
a Slurm job, or any [env driver](https://humanfia.ai/humanize/builder/env-drivers) installed
with `hmz driver env install`.

Or teach your coding agents the `hmz` command line, as a skill in each one's own folder:

```sh
hmz skill add
```

Agents run with approvals bypassed, so start in a scratch repository. The
[documentation](https://humanfia.ai/humanize/) starts with a
[first task in the terminal](https://humanfia.ai/humanize/tutorials/first-task-terminal).

## Contributing

Join the [Discord server](https://discord.gg/sYEKA8SDZb) for questions and discussion.

Pull requests are welcome: the organization's [contributing
guide](https://github.com/humanfia/.github/blob/main/CONTRIBUTING.md) says how to propose one,
and the [Maintainer Guide](https://humanfia.ai/humanize/maintainer/) how to set
up a checkout and run the checks. The code follows
[`protocol/`](https://github.com/humanfia/humanize/tree/main/protocol), which states every interface of
each part of Humanize in the standard spec of its kind, and what each part touches outside
itself in `effects.yaml`. Report a bug or request a feature through the [issue
forms](https://github.com/humanfia/humanize/issues/new/choose), and report a vulnerability
privately, as the organization's [security
policy](https://github.com/humanfia/.github/blob/main/SECURITY.md) says. Everyone taking part
follows the [Code of
Conduct](https://github.com/humanfia/.github/blob/main/CODE_OF_CONDUCT.md).

## License

Apache-2.0 &copy; Humanfia
