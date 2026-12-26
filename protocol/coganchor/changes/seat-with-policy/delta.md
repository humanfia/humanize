# Who else is handed a seat

Nothing here is in force. Comments of `effects.yaml` change, and REQ-COGANCHOR-011 gains one
scenario: every item the comments stand beside is approved, and none is added, widened or taken
away. The code is that of `unit/38-merged`, 975d0ba69, and does all of this already.

给用户的一句话：这只是把清单里的说明文字补全，并把已经做到的一条保证写下来，对任何人都没有任何变化。

## Compatibility

- **Level:** `non-breaking`
- **Migration:** None. No message, file, variable or program changes, and no version with them.

## Proposals

### S1 The fence of a flow's worker takes a seat, and says what put it up

- **What:** A node that starts a flow's worker in a fence hands the worker's environment and directory over on a `--seat` pipe, and reads on a `--fenced-fd` pipe what put the fence up. The comments name the callers there were before: `cog --plain`, `internal fence --relay` and the anchor.
- **Where:** `hmz-coganchor/src/node/flow.rs` starts `internal fence --policy … --seat … --fenced-fd …`; `src/fence/wrap.rs` reads the seat, and takes of it only the PATH for itself; `src/fence/bubblewrap.rs` looks up where the directory leads.
- **Why it is so:** What draws the fence finds the machine directory by its own environment. Given the worker's, it kept the wrong directory out.
- **The scenario:** REQ-COGANCHOR-011 has the worker run inside its fence, and does not say by whose environment the fence is drawn, which is what went wrong. Its sentence and its other scenarios do not change. `a_worker_on_another_machine_calls_back_through_the_controller` in `hmz-daemon/tests/coganchor/machines.rs` holds it.
- **If refused:** Nothing works differently; the comments name fewer callers than there are, and the contract does not say what that test holds.
- **Advice:** Take it.

## Inbound Contract Diff

None.

## Outbound Effects Diff

`effects.yaml`, in the lines at its head:

```diff
-# {seat:env} and {seat:cwd} are the environment and the directory a `--seat` pipe hands over (`cog --plain`, `internal fence --relay`).
+# {seat:env} and {seat:cwd} are the environment and the directory a `--seat` pipe hands over (`cog --plain`, `internal fence`).
```

`filesystem.read`:

```diff
-    - "{seat:cwd}"  # the directory `cog --plain --seat` is handed: resolved where it leads by the cog
+    - "{seat:cwd}"  # the directory `cog --plain --seat` is handed: resolved where it leads by the cog; and that `internal fence --policy --seat` is handed, where bubblewrap puts its fence up
```

`environment.write`:

```diff
-    # dynamic env var pattern: {seat:env} # on the program `cog --plain --seat` or `internal fence --relay --seat` starts; and its PATH, HOME, TMPDIR, TEMP, TMP and XDG_RUNTIME_DIR, as `cog --plain`'s own, those missing or (TMPDIR, TEMP, TMP) not absolute removed
+    # dynamic env var pattern: {seat:env} # on the program `cog --plain --seat` or `internal fence --seat` (`--relay` or `--policy`) starts; and its PATH, HOME, TMPDIR, TEMP, TMP and XDG_RUNTIME_DIR, as `cog --plain`'s own, those missing or (TMPDIR, TEMP, TMP) not absolute removed; and its PATH, as that of `internal fence --policy`, whose other variables stay its own
```

`subprocess.ipc`:

```diff
-    - "fd://{arg:seat}"  # `cog --plain --seat` and `internal fence --relay --seat`: the program's working directory and environment, handed by what starts the helper (the controller's `procs.run`, the wrapper outside a bubblewrap fence), the helper (`cog --plain`, bubblewrap) itself started from / with no environment
+    - "fd://{arg:seat}"  # `cog --plain --seat` and `internal fence --seat` (`--relay` or `--policy`): the program's working directory and environment, handed by what starts the helper (the controller's `procs.run`, the wrapper outside a bubblewrap fence, the node that starts a flow's worker), the helper (`cog --plain`, bubblewrap) itself started from / with no environment; the `internal fence --policy` a node starts keeps the node's
```

```diff
-    - "fd://{arg:fenced-fd}"  # `internal fence --fenced-fd`: what put the fence up, one line to the anchor that runs it, closed before the program runs
+    - "fd://{arg:fenced-fd}"  # `internal fence --fenced-fd`: what put the fence up, one line to the anchor or the node that runs it, closed before the program runs
```

## MODIFIED Requirements

### Requirement: REQ-COGANCHOR-011 Fenced flow worker supervision with isolated callback socket

WHEN `coganchor node` with `--cap flow` handles `flow.start`, the node SHALL launch the flow worker inside its configured fence with a per-flow Unix-domain socket and ephemeral 128-bit token exported via `HMZ_FLOW_CALLBACK=<token>:<socket>` strictly isolated inside the flow's fence directory.

#### Scenario: Flow worker starts inside fence with unique callback socket and token
- **GIVEN** a running `coganchor node --cap flow` receiving `flow.start` with a valid fence and `argv`
- **WHEN** the node launches the flow worker process
- **THEN** the node creates a mode `0700` per-flow directory holding socket `s`, injects `HMZ_FLOW_CALLBACK=<token>:<socket>` into the worker environment, and permits the fenced worker to connect only to its own socket `s`

#### Scenario: Callback connection with invalid token or mismatched peer UID rejected
- **GIVEN** a running flow worker with callback socket `s` and ephemeral token `T1`
- **WHEN** a client connects to `s` presenting token `T2` or a non-matching peer UID
- **THEN** the node closes the connection without writing any response bytes or forwarding a `flow.callback` call

#### Scenario: The worker's environment does not draw its fence
- **GIVEN** a running `coganchor node --cap flow` and a `flow.start` whose `env` names neither the node's `XDG_RUNTIME_DIR` nor any `TMPDIR`
- **WHEN** the node launches the flow worker process inside its fence
- **THEN** the fence keeps the worker out of the node's own machine directory but for the worker's socket, none is made where `env` alone would have it (`/tmp/hmz-{uid}`), and the node's `XDG_RUNTIME_DIR` is not in the worker's environment
