# Repositories a flowverse's refs name, treated as a skill's

Nothing here is in force. The code follows REQ-DAEMON-052 as it is approved.

- **Today:** The author of a flowverse can write any host into it, and where you have a program that answers every question for a password (`GIT_ASKPASS`, `SSH_ASKPASS`, `core.askPass`), or a password in `GIT_CONFIG_COUNT`, that host gets it by asking, as soon as the flows of that flowverse are listed and before you pick any.
- **What changes:** Such a host gets what the host of a skill gets already: a sign-in you saved for it, and GitHub's tokens where it is GitHub, and nothing that answers whoever asks; the flowverse itself, and a flow, a driver or a backup you name by its URL, stay as they are.
- **Whom it costs something:** Whoever installs a private flow through a ref of a flowverse and signs in by such a program or variable alone; they are to save the sign-in with a credential helper, use `ssh`, or name the flow by its own URL.

**Advice:** Take it: a password should not go to a host its owner never chose.

## Compatibility

- **Level:** `breaking`
- **Migration:** Whoever reaches a private repository behind a flowverse's ref by `GIT_ASKPASS`, `SSH_ASKPASS`, `core.askPass`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN` or `GIT_CONFIG_COUNT` alone keeps the sign-in with a credential helper (`gh auth login`, `git credential approve`), reaches it over `ssh`, or names the flow by its own `git+` URL. No call and no answer changes its form.

## Inbound Contract Diff

```diff
--- protocol/daemon/openrpc.json
+++ protocol/daemon/openrpc.json
 (no change)
```

## Outbound Effects Diff

```diff
--- protocol/daemon/effects.yaml
+++ protocol/daemon/effects.yaml
-    - GH_TOKEN  # the same; for a skill only where its repository is on github.com or below ghe.com
+    - GH_TOKEN  # the same; for a skill, and for what a ref of a flowverse names, only where its repository is on github.com or below ghe.com
-    - GH_ENTERPRISE_TOKEN  # by gh, for any other host; this and the rest never for a skill
+    - GH_ENTERPRISE_TOKEN  # by gh, for any other host; this and the rest never for a skill nor for what a ref of a flowverse names
```

## MODIFIED Requirements

### Requirement: REQ-DAEMON-052 A saved sign-in of the user's for git

WHEN the daemon starts `git` for a repository the user named by its URL, be it a backup target, a flow, a driver or a flowverse, the daemon SHALL hand it every variable that `effects.yaml` lists for a sign-in of git's, as it has it itself.

#### Scenario: A sign-in in the desktop's keyring
- **GIVEN** a backup target over `https` that asks for a sign-in, and a credential helper of the user's that answers only where `DBUS_SESSION_BUS_ADDRESS` is set as the daemon has it
- **WHEN** an epic is backed up
- **THEN** its `backed` record says `ok`

#### Scenario: A program that answers for the password
- **GIVEN** a private repository over `https` with a flow, and `GIT_ASKPASS` naming a program that answers with its password
- **WHEN** a client installs that flow
- **THEN** it is installed

#### Scenario: What is no part of a sign-in
- **GIVEN** a daemon with `AWS_SECRET_ACCESS_KEY` and `OPENAI_API_KEY` in its environment
- **WHEN** it starts `git` for a backup
- **THEN** that `git` has neither

### Requirement: REQ-DAEMON-053 No sign-in for a host only a flow names

IF a role of a flow names a skill of a repository, or a ref of a flowverse that was fetched names the repository of a flow or a driver, THEN the daemon SHALL start `git` for it without `GIT_ASKPASS`, `SSH_ASKPASS`, `GH_ENTERPRISE_TOKEN`, `GITHUB_ENTERPRISE_TOKEN` and `GIT_CONFIG_COUNT`, with `core.askPass` empty, and with `GH_TOKEN` and `GITHUB_TOKEN` only where the host is `github.com` or below `ghe.com`.

#### Scenario: A server that asks for a password
- **GIVEN** `GIT_ASKPASS`, or `core.askPass` in the user's git configuration, naming a program that answers any question with a token, no credential helper, and a flow that names a skill at `https://elsewhere.example/skills`, whose server asks for a password
- **WHEN** a client installs that flow
- **THEN** it is refused, and that server got no token

#### Scenario: A private repository on GitHub
- **GIVEN** `GH_TOKEN` set, `gh` as the user's credential helper for `https://github.com`, and a flow that names a skill in a private repository there which that token may read
- **WHEN** a client installs that flow
- **THEN** it is installed with that skill

#### Scenario: The host of a flowverse's ref
- **GIVEN** `GIT_ASKPASS` naming a program that answers any question with a token, no credential helper, and a flowverse on `https://team.example` with a ref to a flow at `git+https://elsewhere.example/flow`, whose server asks for a password
- **WHEN** a client lists the flows of that flowverse, or installs that flow
- **THEN** the flow is listed among what was passed over, or is not installed, saying why, and that server got no token

#### Scenario: A private flow behind a ref
- **GIVEN** a flowverse with a ref to a flow in a private repository, and a credential helper of the user's that has a sign-in kept for its host
- **WHEN** a client installs that flow
- **THEN** it is installed
