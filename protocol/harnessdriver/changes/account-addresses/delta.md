# Where an account's key goes, and which AWS sign-in a turn uses

Nothing here is in force, and no code of it is written. These are two proposals, A1 and A2, and
either may be taken without the other. Each says for more harnesses what REQ-HRNDRV-030 says for
litellm: a variable left in the environment does not decide over an account. Code is named by its
path under `packages`.

## Compatibility

- **Level:** `breaking`
- **Migration:** `info.version` of `openrpc.json` stays 1.1.0, which no release has yet; no method or field changes. A turn under no account keeps every variable, as today. Two groups of users change something. (1) Who exported `XAI_BASE_URL` or `ANTHROPIC_BASE_URL` for omp, or `OPENAI_BASE_URL` for opencode or mimo, on purpose, to send the turns of an account to a proxy: they put that address into the account. For opencode and mimo, that is a gateway account (`openai-gateway`). For any of the three, it is an account of the way `env`, made in the terminal, with the key and the address as two `NAME=VALUE` lines. (2) Who runs a `bedrock` account of litellm with one of the variables of A2 exported: they unset it to run as the account's profile, or they use no account to run as the variable says.

## Proposals

### A1 The key of an account goes to its own provider, also in omp, opencode and mimo

- **What:** Under an account that names no address of its own, a turn of these three CLIs is started without the variables that would send its key elsewhere: `XAI_BASE_URL` and `ANTHROPIC_BASE_URL` for omp, `OPENAI_BASE_URL` for opencode and mimo. Today they are passed on, so a key kept in Humanize goes to whatever host the shell names.
- **Where:** The variables taken out under an account are the list `ambient` of each profile: `omp/omp_driver.py`, `opencode/opencode_profile.py` and `mimo/mimo_profile.py` in `hmz-drivers/src/hmz/harnessdrivers/builtin`. `ANTHROPIC_BASE_URL` is in that list for opencode and mimo already. The names are still to be added, and to the list in `docs/reference/environment.md`.
- **What was read:** The published packages; no CLI was run.
  - omp 19.8.14: `ANTHROPIC_BASE_URL` replaces Anthropic's official address of a model, and `XAI_BASE_URL` replaces xAI's for a request made with an API key. `OPENAI_BASE_URL` is used only for a model that has no address, and all 84 of the provider `openai` in its catalog have one: it leads no `openai-key` account away, and is not part of this.
  - opencode 1.19.6 and mimo 0.1.15: the OpenAI client inside takes `OPENAI_BASE_URL` where it is given no address, and their catalogs give none for `openai`.
  - mimo 0.1.16 to 0.1.18 were not read: their program is not in the package registry.
- **Not covered:** An address in a configuration file of the CLI itself goes on deciding. So does one in an account that was made for a gateway, or by the way `env`. pi 1.12.0 was read and needs nothing. Of the other CLIs none was read for this, and nothing is said of them.
- **With it, under no account:** A turn whose permission has no network may also reach the host that such an exported variable names, since a fence lets a CLI through to where its variables send it. Today that turn cannot reach its model.
- **If refused:** The key of such an account goes on being sent to the host the variable names. The documentation would have to say so.
- **Advice:** Take it.

### A2 A bedrock account of litellm signs in as its own profile

- **What:** A litellm account of the way `bedrock` names an AWS profile. Where `AWS_BEARER_TOKEN_BEDROCK` is exported, litellm uses that token and leaves the profile aside: the turn is billed to somebody else's account, or to another of the user's. The address is right all the same. With this, the turn is signed as the profile. Two other variables come before the profile too, and litellm offers no way to set them aside: with one of them the turn is refused before anything is sent.
- **Where:** `credentials` in `hmz-coganchor/src/hmz/coganchor/litellm_params.py` hands litellm what an account holds. Turns of several accounts run in one process, so that variables cannot be taken out of its environment for one of them. The change is still to be written.
- **What was read:** litellm 1.108.5; nothing was run for this. On every way it calls a chat model of Bedrock, a key passed as empty stops it from looking for `AWS_BEARER_TOKEN_BEDROCK`. Two variables cannot be set aside so: `AWS_ROLE_NAME`, a role litellm takes on in place of the profile for every model, and `ANTHROPIC_AWS_API_KEY`, which it sends for a model spelled `bedrock/claude_platform/...`.
- **What it costs:** Turns that ran on such a variable run on the profile, or are refused with the name of the variable to unset.
- **If refused:** A `bedrock` account of litellm runs as whoever the variable names, and nothing tells the user.
- **Advice:** Take it.

## Inbound Contract Diff

None.

## Outbound Effects Diff

`effects.yaml`, `env.read`, after `AWS_SHARED_CREDENTIALS_FILE`:

```diff
+    - AWS_BEARER_TOKEN_BEDROCK  # used by hmz's built-in litellm driver: by litellm, under no account
+    - AWS_ROLE_NAME  # used by hmz's built-in litellm driver: the same; under an account of an AWS profile, whether it is set, for the turn to be refused
+    - ANTHROPIC_AWS_API_KEY  # the same
```

`effects.yaml`, `env.write`:

```diff
-    - ANTHROPIC_BASE_URL  # used by hmz's built-in claude, qwen, opencode and mimo drivers: a way's endpoint
+    - ANTHROPIC_BASE_URL  # used by hmz's built-in claude, qwen, opencode and mimo drivers: a way's endpoint; by its omp driver: removed under an account that does not name it
+    - OPENAI_BASE_URL  # used by hmz's built-in opencode and mimo drivers: removed under an account that does not name it
+    - XAI_BASE_URL  # used by hmz's built-in omp driver: the same
```

## ADDED Requirements

### Requirement: REQ-HRNDRV-040 An account's key kept from another address in omp, opencode and mimo

WHEN a turn of the omp, opencode or mimo driver runs under an account that names no address, the driver SHALL start the CLI without `ANTHROPIC_BASE_URL`, without `OPENAI_BASE_URL` in opencode and mimo, and without `XAI_BASE_URL` in omp.

#### Scenario: An xAI key in omp
- **GIVEN** an omp account with an xAI key, and `XAI_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `XAI_API_KEY` and no `XAI_BASE_URL`

#### Scenario: An Anthropic key or token in omp
- **GIVEN** an omp account with an Anthropic API key or a long-lived token, and `ANTHROPIC_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has no `ANTHROPIC_BASE_URL`

#### Scenario: An OpenAI key in opencode
- **GIVEN** an opencode account with an OpenAI key, and `OPENAI_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `OPENAI_API_KEY` and no `OPENAI_BASE_URL`

#### Scenario: An OpenAI key in mimo
- **GIVEN** a mimo account with an OpenAI key, and `OPENAI_BASE_URL` naming another host
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `OPENAI_API_KEY` and no `OPENAI_BASE_URL`

#### Scenario: An account that names an address
- **GIVEN** an omp account of the way `env` that sets `XAI_API_KEY` and `XAI_BASE_URL`, and another `XAI_BASE_URL` exported
- **WHEN** a turn runs under that account
- **THEN** the environment of the CLI has the account's `XAI_BASE_URL`

#### Scenario: No account
- **GIVEN** `OPENAI_BASE_URL` and `OPENAI_API_KEY` exported
- **WHEN** a turn of opencode runs under no account
- **THEN** the environment of the CLI has both as they were exported

### Requirement: REQ-HRNDRV-041 An account's AWS profile used in litellm

WHEN a turn of the litellm driver runs under an account that names an AWS profile, the driver SHALL send Amazon no request that carries, or is signed with, a credential another variable of the environment names.

#### Scenario: A token for Bedrock exported
- **GIVEN** an account with an AWS profile, and `AWS_BEARER_TOKEN_BEDROCK` exported
- **WHEN** a turn on a model of Bedrock's runtime runs under that account
- **THEN** its request is signed with the keys of that profile
- **AND** the token is in no request

#### Scenario: A model of Bedrock Mantle
- **GIVEN** an account with an AWS profile, and `AWS_BEARER_TOKEN_BEDROCK` exported
- **WHEN** a turn on a model spelled `bedrock/mantle/...` runs under that account
- **THEN** its request is signed with the keys of that profile

#### Scenario: No account
- **GIVEN** `AWS_BEARER_TOKEN_BEDROCK` and a region exported
- **WHEN** a turn on a model of Bedrock's runtime runs under no account
- **THEN** its request carries that token

### Requirement: REQ-HRNDRV-042 Refusal where a variable would outrank an account's AWS profile

IF a turn of the litellm driver runs under an account that names an AWS profile, and litellm would put a variable of the environment before that profile for the model of the turn, THEN the driver SHALL fail the turn with a message that names the variable, before it sends anything.

#### Scenario: A key for the Claude platform exported
- **GIVEN** an account with an AWS profile, and `ANTHROPIC_AWS_API_KEY` exported
- **WHEN** a turn on a model spelled `bedrock/claude_platform/...` runs under that account
- **THEN** the turn fails with a message that names `ANTHROPIC_AWS_API_KEY`
- **AND** no request is sent

#### Scenario: A role exported
- **GIVEN** an account with an AWS profile, and `AWS_ROLE_NAME` exported
- **WHEN** a turn on any model of Bedrock runs under that account
- **THEN** the turn fails with a message that names `AWS_ROLE_NAME`
- **AND** no request is sent

#### Scenario: A key of another route
- **GIVEN** an account with an AWS profile, and `ANTHROPIC_AWS_API_KEY` exported
- **WHEN** a turn on a model of Bedrock's runtime runs under that account
- **THEN** it is sent, signed with the keys of that profile
