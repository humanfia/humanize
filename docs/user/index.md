---
title: User Guide
description: Find the page for any feature of Humanize Desktop, the browser page, the terminal interface and the command line.
---

# User Guide

Humanize is infrastructure: it schedules the nous a flow asks for, gives each agent an environment to work in, and holds the run to a budget. Use this guide to run Humanize in Humanize Desktop, the browser page, the terminal or the command line. Each page covers one feature across every interface that supports it. If you are new to Humanize, start with a [tutorial](../tutorials/index.md); to write flows in Python, read the [Builder Guide](../builder/index.md).

![Humanize Desktop, the browser page, the terminal interface and the command line all talk to one daemon, which runs the coding agents](/diagrams/user-index-1.svg)

*Four interfaces, one daemon. What you start in one appears in the others.*

## Get set up

- [Install and update](install.md): install, update and uninstall the app or CLI.
- [Concepts](concepts.md): learn core terms like flow, epic, chat and nous.
- [Humanize Desktop](desktop.md): use the desktop window, menus, tray and notifications.
- [The browser page](web.md): open the web interface with `hmz-web` and navigate it.
- [The terminal interface](terminal.md): use the prompt, slash commands, views and keys of `hmz`.
- [The command line](command-line.md): run flows and chats from scripts with `hmz run` and `hmz chat`.
- [Security](security.md): control agent actions, store credentials and manage the secrets other machines reach your daemon with.

## Chat

- [Chat with an agent](chat.md): start a chat, send messages, stop a turn and continue a session.
- [Commands, skills and files in a chat](chat-input.md): use `/`, `$`, `!` and `@` in the message box.
- [Organise chats](manage-chats.md): rename, fork, pin, archive, delete, group and search chats.
- [Continue sessions from other CLIs](harness-sessions.md): read and continue standalone coding agent sessions.
- [Ask a side question](side-questions.md): ask about a running chat or epic without interrupting it.
- [Ai-chan](ai-chan.md): use the operator agent to control Humanize for you.

## Run flows

- [Find and name flows](flows.md): name a flow by its path or its id, and look through the catalogue.
- [Start an epic](epics.md): assign a task, agents, environments and a budget to a flow.
- [Budgets](budgets.md): cap a run by time, cost or output tokens.
- [Watch a run](watch-a-run.md): track agents, turns and cost while a flow runs.
- [Talk to a running flow](steering.md): send a message to a running turn and use the board.
- [Answer a flow's questions](questions.md): reply to a flow, claim a role or mark yourself away.
- [Stop a run](stopping.md): stop or force stop a run and see the resulting state.
- [Leave it running and come back](leaving.md): close the terminal or window and reattach later.
- [Resume a run](resuming.md): pick up an epic that ended or was stopped.
- [Notifications](notifications.md): see what triggers a notice and where it appears.

## Agents and models

- [Coding agents](agents.md): see supported coding agents, their capabilities and how to reference them.
- [Accounts](accounts.md): manage multiple named credentials for each coding agent.
- [Nous: models, retries and fallback](nous.md): select a model and configure retries and fallbacks.
- [Effort and swarm mode](efforts.md): set reasoning effort or run a turn as a fleet of subagents.
- [Gateways, LiteLLM and custom CLIs](gateways.md): connect third-party endpoints, a bare model through LiteLLM or your own CLI.
- [Permissions](permissions.md): control what an agent can read, modify and reach.
- [Skills](skills.md): find where skills live and how agents load them.
- [Cost and usage](usage.md): track run costs and view usage by day and by flow.

## Where the work runs

- [Environments](environments.md): pick the folder and the machine a chat or epic works in, and move a chat between turns.
- [Files, changes and terminal](environment-panels.md): browse and edit files, review and commit changes and open a shell.
- [Snapshots and rewind](snapshots.md): restore a snapshot taken during a flow run.
- [Runtimes: servers, containers and clusters](runtimes.md): run agents over SSH, in Docker, in an Apple container or on Slurm.
- [The sandbox](sandbox.md): see how an agent is held to its permission and choose what enforces it.

## Machines

- [The daemon](daemon.md): manage the background process that runs your chats and epics.
- [Connect to other machines](daemons.md): connect remote daemons over ssh, tcp or p2p with a named secret.

## After a run

- [History and search](history.md): open past epics and search across chats and epics.
- [Trace a run with Exomyth](tracing.md): profile a run and inspect its timeline and flame graph.
- [Export and import a run](export.md): save and open `.hmzepic` archives.
- [Back up to git](backups.md): push epics and chats to git repositories and pull them back.

## Make it yours

- [Settings](settings.md): configure Humanize and see where settings are stored.
- [Themes and language](themes.md): change the appearance, edit a theme and pick a language.

## Help

- [Troubleshooting](troubleshooting.md): fix common failures and find the logs.
- [Report a problem](reporting.md): see what error reports contain and file an issue.
