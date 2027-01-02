---
title: Publish and version a flow
description: Put a flow in a git repository, give its id, version it with git tags, and list it in a catalogue.
---

# Publish and version a flow

Publish a flow by pushing it to a git repository. Anybody can then run it by its id, the address of its folder in that repository: `github.com/alex/review-flow/review`. To have people find it, list it in a catalogue.

## Lay out the flow's repository

A flow is a directory whose `hmz.toml` declares its entry points (see [Anatomy of a flow](flow.md#write-a-flow)). It may sit at the root of its repository or in a directory of it, so one repository can hold several flows:

```text
review-flow/
├── review/              github.com/alex/review-flow/review
│   ├── hmz.toml
│   ├── __init__.py
│   └── skills/
├── tests/
└── README.md
```

- Name the entry point people run by default `main`: an id without `:ENTRY` runs `main`.
- Keep the files the flow imports inside its directory. It may load a sibling flow of the same repository by a relative path, such as `load("../lint")`; a path that leads out of the repository is refused.
- When a role references skills by a git URL, Humanize fetches them as an epic starts; see [Skills and permissions](skills.md).

## The id of a flow

| Where the repository is | Id |
| --- | --- |
| GitHub, the flow at the root | `github.com/alex/review-flow` |
| GitHub, the flow in `review/` | `github.com/alex/review-flow/review` |
| Another host, the flow at the root | `git.example.com/team/review-flow` |
| Another host, the flow in `review/` | `git.example.com/team/review-flow//review` |

On GitHub the first two parts are the repository. On any other host everything before `//` is the repository, so write the `//` where the flow's directory begins. Humanize asks for the repository at `https://<host>/<repository>`. A private repository needs a sign-in that each user's git has for its host, on the machine the flow runs on; see [Repositories somebody else names](../reference/environment.md#repositories-somebody-else-names).

## Version with tags

Add `@<version>` to an id to run one version: a tag, a branch, or a whole commit id.

```sh
hmz run -f github.com/alex/review-flow/review@v0.2.0 -a coder=claude/claude-opus-5:high -p budget.cost=5 "Review the checkout"
```

- A version is looked for as a whole commit id first, then as a tag, then as a branch. An id without a version runs the repository's default branch, asked for once at each start.
- A tag is fetched once on each machine and kept; a branch is asked for again at each start.
- In a repository that holds several flows, tag each flow's versions with its directory's name, such as `review-v0.2.0`, and name them in full: `github.com/alex/review-flow/review@review-v0.2.0`. A version that is not there is refused, listing the tags that end in what was written.
- A commit id is taken only where a branch or a tag of that repository reaches it.

An epic records the commit of each repository it used, and an epic that is resumed goes on with those commits.

## Publish a new version

1. Commit your changes in the flow's repository.
2. Tag the commit, such as `v0.3.0`, and push the tag.

People who name the flow without a version get the new commit on their next start. Those who pin `@v0.2.0` keep the old one until they write the new tag.

## List a flow in a catalogue

A catalogue is a directory of a repository whose `hmz.toml` says `type = "flowverse"` and names the directory its entries are in:

```toml
format = "0"
type = "flowverse"
name = "Team flows"
description = "The flows the team runs."
flows = "verse"
```

Each entry is a directory under `verse/` holding an `hmz.toml` that is a ref to a flow: its id, and a line about it.

```toml
format = "0"
type = "ref"

[ref]
of = "flow"
id = "github.com/alex/review-flow/review"
description = "An agent reviews a change until a second agent agrees."
```

`hmz flow list` lists the public catalogue, `github.com/humanfia/flowverse`; `hmz flow list <id>` lists another, by the id of its directory. It shows each flow's id, its line and the tags of its repository, newest first, and each entry it could not read, with why. Nothing it lists is fetched or run: a catalogue is for looking alone, and being listed in one is no review. Every key and rule of the file is in [The hmz.toml file](../reference/hmz-toml.md).

A flow whose own `hmz.toml` is a ref runs nothing: loading one is refused, saying what it names.

## Good to know

- Keep flow imports free of side effects like network calls or file writes, because Humanize imports a flow to show what it declares and to run it.
- A flow of [format `"1"`](../reference/hmz-toml.md#the-two-formats) whose `hmz.toml` names a `setup` has that command run once for each commit on each machine that fetched it, in a copy of the checkout made for it. A flow named by a path runs none.
- To publish to the public catalogue, open a pull request to [humanfia/flowverse](https://github.com/humanfia/flowverse) adding a ref to a flow at `verse/<name>/hmz.toml`. A new version of your flow needs no pull request there.
- Test your flow before tagging a version; see [Test a flow](testing.md).
