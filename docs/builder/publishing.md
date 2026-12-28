---
title: Publish and version a flow
description: Describe a flowverse with an hmz.toml, list flows in it or point at them with refs, version them with git tags, and know which version an install or an update picks.
---

# Publish and version a flow

Publish a flow by listing it in a flowverse. Users who add the flowverse can then install, update, and run the flow by name.

![A flowverse's hmz.toml names its flows directory, which holds flows of its own and refs to flows; a ref points at a repository whose v-semver tags are the flow's versions](/diagrams/builder-publishing-1.svg)

A flowverse is a directory, or an archive of one (`.zip`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`), usually kept in a git repository. Its root holds an `hmz.toml` that says it is a flowverse and names the directory its flows are searched in. Under that directory, every directory or archive holding an `hmz.toml` is one entry: a flow the flowverse holds, or a `ref` pointing at a flow kept somewhere else. For a full walkthrough, see [Publish a flow to a flowverse](../tutorials/publish-a-flow.md).

## Lay out the flow's repository

A flow is a directory whose `hmz.toml` declares its `id` and entry points (see [Anatomy of a flow](flow.md#write-a-flow)). It may sit at the root of its repository or in a directory of it, so one repository can hold several flows:

```text
review-flow/
├── review/              installed
│   ├── hmz.toml
│   ├── review.py
│   └── skills/
├── tests/               not installed
└── README.md
```

Humanize installs only the flow's directory and its contents, so keep any files the flow imports inside that directory. When a role references skills by a git URL, Humanize fetches them at install time; see [Skills and permissions](skills.md).

## Describe the flowverse

Put this `hmz.toml` at the root of the flowverse:

```toml
format = "0"
type = "flowverse"
name = "Team flows"
description = "The flows the team runs."
url = "git+https://github.com/alex/flowverse"
flows = "flows"
```

| Key | Required | Meaning |
| --- | --- | --- |
| `format` | yes | The string `"0"` or `"1"`, which a flowverse and a ref read the same in. |
| `type` | yes | `flowverse`. |
| `name` | yes | What the flowverse is shown as. |
| `flows` | yes | The directory searched for entries, relative to the root; `.` for the root itself. |
| `description` | no | One line about it. |
| `url` | no | Where it is published. |

Humanize ignores unknown keys. A flowverse whose root has no `hmz.toml`, or one of another type, lists nothing and says why. Every key and rule of the file is in [The hmz.toml file](../reference/hmz-toml.md).

## List a flow

Under `flows`, an entry is either a flow or a ref to one. Humanize searches all the way down and stops at the first `hmz.toml` on each path, so `flows/review/hmz.toml` and `flows/tools/lint/hmz.toml` are both entries. Names starting with `.` or `_` are passed over.

| Entry | `hmz.toml` | Listed as | Versions |
| --- | --- | --- | --- |
| A flow the flowverse holds | `type = "flow"`, the flow's own | its `id` | One, `current`: what the flowverse holds now. |
| A ref to a flow | `type = "ref"` and a `[ref]` of `of = "flow"` and a `url` | the last part of the URL's `#<dir>`, else the repository's or archive's name | The ref after `@` in the URL, else every tag of the repository. |

A ref holds only what it stands for and where that is:

```toml
format = "0"
type = "ref"

[ref]
of = "flow"
url = "git+https://github.com/alex/review-flow#review"
```

Its `of` says it stands for a flow, which is all a flowverse needs to list it: nothing is fetched to know. Its `url` is `git+<repository>[@<ref>][#<dir>]`, an `https://` URL of an archive, or a path relative to the ref's directory. What it points at must be a `flow`; a ref pointing at another ref, or at anything not of the type its `of` says, is refused when installed. Ids must be unique within a flowverse; a second entry of the same id is skipped and the reason shown.

A private repository needs a sign-in kept for its host on each user's machine; see [Repositories somebody else names](../reference/environment.md#repositories-somebody-else-names).

In a flowverse added as `team`, these install as `@team/review` and `@team/lint`. In the official flowverse they install bare, as `review` and `lint`.

## Version with tags

For regular updates, leave `@<ref>` out of the flow URL and publish version tags. For example, keep `git+https://github.com/alex/review-flow#review` in the flowverse and tag each release in the repository.

A pin is part of the source. Changing `@v1.0.0` to `@v1.1.0` requires users to verify the new source, uninstall the flow and install it again. Changing the flowverse's own pin has the same effect on flows it holds directly. A different `#<dir>` also changes the source.

The versions of an unpinned ref to a flow are the tags of its repository:

| Tag | Kind |
| --- | --- |
| `v0.2.0`, `v1.0.0-rc.1` | In order, by SemVer. |
| `review-v0.2.0` | In order too, for the flow at `#review` of a repository holding several flows. |
| `goal-v1.0.0` under `#review` | Not listed for `review`: the tag of another flow of the repository. |
| Anything else, such as `nightly` | Listed and installable by name, never ordered and never offered as an update. |

In a repository holding several flows, tag each flow's versions with its directory's name, `<dir>-v<semver>`: a ref to a flow at `#<dir>` lists its own tags, the plain `v<semver>` ones and the other tags, and none of another flow's. A ref to a flow with no `#<dir>` lists every tag.

A version that turns out to hold no `hmz.toml` of type `flow`, or one whose `id` is not the one the ref is listed as, is refused when somebody installs it and passed over with the reason until the flowverse is fetched again. The one ref an `@<ref>` names is passed over the same way, without being fetched again.

The flowverse lists each flow with the entry points its `hmz.toml` declares, so people see them before installing. For a ref to a flow they show once its default version has been fetched, such as by an install; nothing is fetched only to list them.

## Publish a new version

1. Commit your changes in the flow's repository.
2. Tag the commit, such as `v0.3.0`, and push the tag.

Nothing in the flowverse changes. Users see the new version once they fetch the flowverse. Add a suffix like `v0.3.0-rc.1` to mark a version as a prerelease.

## See which version gets installed

| Action | Version chosen |
| --- | --- |
| Install with no version | The newest tag in order that is not a prerelease, else the newest prerelease, else the one version there is. A ref to a flow with several tags and none in order needs a version named. |
| Install a named version | That tag, the ref, or `current`, switching the installed version if one is already there. |
| Update | The newest tag in order after the installed one. Offers prereleases only if a prerelease is installed. A flow installed at `current` or at a tag out of order is never offered one. |

Installing copies the flow's directory at that version, and records the commit it came from. It runs none of a Python flow's code. A flow of [format `"1"`](../reference/hmz-toml.md#the-two-formats) whose `hmz.toml` names a `setup` has that command run once in the copy.

### From the command line

```sh
hmz flow source add git+https://github.com/alex/flowverse --name team
hmz flow source show team
hmz flow install @team/review
hmz flow install @team/review --version v0.1.0
```

`show` lists every version under each flow, the ones in order newest first and the rest marked `*`, then what was skipped and why.

### From Python

Use `Hmz().verses` to manage flowverses from a script. This script adds a flowverse, installs `review`, and prints anything skipped:

```python
from hmz.sdk import Hmz

verses = Hmz().verses
verses.add("git+https://github.com/alex/flowverse", "team")

for one in verses.install("@team/review"):
    print("installed", one.called, one.version)

for bad in verses.index("team").skipped:
    print("skipped", bad.at.name, "-", bad.why)
```

| Call | Action |
| --- | --- |
| `verses.add(url, name)` | Writes a ref to a flowverse into your flows and fetches it, installing nothing. Defaults `name` to the name the URL ends in. |
| `verses.fetch(name)` | Fetches the flowverse again so new flows and tags appear. |
| `verses.index(name)` | Returns what it lists: `flows` (each with `versions`, `version(name)` and `default()`), `find(id)`, `skipped` and `error`. |
| `verses.install(flow, version)` | Installs or switches to a version. |
| `verses.updates()` | Lists installed flows that have newer versions in order. |
| `verses.installed()` | Lists all installed flows. |
| `verses.uninstall(flow)` | Removes an installed flow. |
| `verses.remove(name)` | Removes a flowverse and all flows installed from it. |

See [The Python SDK](sdk.md) for the full API.

## Copy a flow to customize it

Copy an installed flow into your project instead of editing it in place, because updates overwrite installed flows. Copying places the flow, its sibling files, and its `skills/` into `.hmz/flows/` under the same name. After upgrading, a bare name no longer runs the workspace copy. Use `@local/<id>` to run it, including in scripts and tests.

### In the terminal

Run `/flow`, move to the flow under **Installed**, press <kbd>tab</kbd>, and choose **Copy here**. See [Find and install flows](../user/flows.md).

### In the app

Open **New epic**, pick the folder and the flow with the **Folder** and **Flow** chips under the message box, then choose **Copy here** from the **Flow** menu.

### From Python

```python
import os

from hmz.sdk import Hmz

flows = Hmz().flows
print(os.path.relpath(flows.fork("@team/review")))
print([one.name for one in flows.all() if one.whose == "local"])
```

![The script's output: the flow is copied to .hmz/flows/review, and is now offered as @local/review](/shots/builder-publishing-fork.svg)

`fork` returns the path to the new directory, and the copy is offered as `@local/<name>`. It raises `Refused` (a `ValueError`) if the source flow does not exist or the destination already exists.

To publish your modified flow, move the directory into its own repository and point a ref at it.

## Good to know

- Keep flow imports free of side effects like network calls or file writes, because Humanize imports a flow to show what it declares and to run it.
- Fetching a flowverse updates the flows and versions on offer without changing installed flows. Each Git source has its own clone under `~/.local/share/hmz/flowverses/<name>/clones/`. Fetching discards edits to that clone. Installed flows live separately in `installed/`. A flowverse on your disk is read where it is.
- What a ref's repository tags is asked once after each fetch and kept until the next one.
- `hmz run` never installs flows and refuses to run a listed flow that is not yet installed.
- Pass `-f 'git+https://github.com/alex/review-flow@v0.2.0#review'` to run a version directly by URL without installing it; see [Call another flow](calling-flows.md).
- The built-in flowverses `official`, `local`, and `user` cannot be removed or used as names for added flowverses. A flowverse name uses letters, digits, `.`, `_`, and `-`.
- To publish to the official flowverse, open a pull request to [humanfia/flowverse](https://github.com/humanfia/flowverse) adding a ref to a flow at `verse/<id>/hmz.toml`. Its versions are then your repository's tags; a new version needs no pull request there.
- Test your flow before tagging a version; see [Test a flow](testing.md).
