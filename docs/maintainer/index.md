---
title: Maintainer Guide
description: Find the page for setting up, checking, testing, documenting or releasing Humanize itself.
---

# Maintainer Guide

Work on Humanize itself with this guide: set up a checkout, run the checks a change must pass, put its tests where they belong, read what CI runs, write the docs, find the layer a change belongs in, and cut a release. How a change is raised, reviewed and merged is the organization's [contributing guide](https://github.com/humanfia/.github/blob/main/CONTRIBUTING.md). [AGENTS.md](https://github.com/humanfia/humanize/blob/main/AGENTS.md) is the rules coding agents work under in the repository, and they are the same for people.

**`protocol/` is the contract.** Each unit's interfaces are stated there in the standard spec of
their kind, its effects on the outside in `effects.yaml`, and in `behavior.md` the few promises
that neither can say, as the `protocol-coding` skill in `.agents/skills/protocol-coding/` says.
Change the code to match it. What only the inside of a unit does needs no change there. A pull request that changes a file of `protocol/` links the issue where a
maintainer asked for that change.

## Getting started

- [Set up a checkout](setup.md): the tools, the first build, and the desktop app from a checkout.
- [The checks](checks.md): what to run before you push, and what else for what you changed.
- [Where a test goes](tests.md): the directories of tests and their rules.

## The project

- [Architecture](architecture.md): the parts of the repository, the layers of `hmz`, and where a change goes.
- [CI](ci.md): the jobs, what runs them, and how to read a failure.
- [Work on the docs](docs.md): the site, its sections, and its pictures.
- [Releasing](releasing.md): cut, check and yank a release.

## What the code is held to

- `pyright` in strict mode over what `[tool.pyright]` in `pyproject.toml` lists: nearly all the
  Python of `packages/` and `tests/`. `# type: ignore` is switched off: a suppression names a
  pyright rule.
- `ruff` with every rule on, less the ones `pyproject.toml` gives a written reason for.
- Google-style docstrings, and type annotations everywhere.
- Popular, well-maintained libraries before a custom implementation.
- Each layer imports only what [Architecture](architecture.md) gives it.
- A change to how flows run keeps the flows
  [humanfia/flowverse](https://github.com/humanfia/flowverse) lists working.
- A change to behaviour updates the docs in the same pull request.

## Pull requests

A pull request's title is a [Conventional Commit](https://www.conventionalcommits.org/en/v1.0.0/)
whose scope is the package it changes, such as `agents`, `tui` or `flows`, or `desktop` for the
app. Commits follow the same form, and a change and its tests go in one commit.

A pull request is squashed into one commit titled with it, and a release's notes list those
titles, so the title is what somebody upgrading reads about your change. A maintainer merges an
approved pull request once `merge-ready` passes.
