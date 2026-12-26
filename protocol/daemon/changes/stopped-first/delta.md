# What is to be killed is stopped first

Nothing here is in force, and no code of it is written. "The Python daemon" is the one this daemon
replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None. No message, file or variable changes, and `info.version` stays 4.16.0, which no release has yet.

## Proposals

### K1 A signal that stops, before the one that kills

- **What:** Where the daemon ends the `git` of a backup, or a flow worker, with all it started, it sends each of those processes SIGSTOP before SIGKILL. It looks through the table of processes again until nothing new has come of them, and then kills them all. Which processes these are does not change: they are those it may kill today.
- **Where:** `kills` in `hmz-daemon/src/flow/descent.rs` lists the processes and kills those it found. What one of them starts between the two loses its parent, and is found no more. A worker's are found all the same by a variable they were started with, but for one that was given another environment. The change is still to be written, with a test in which a hook starts one program after another.
- **Why it is asked:** `effects.yaml` lists every signal the daemon sends, and SIGSTOP is not among them. REQ-DAEMON-050, as approved, wants every descendant killed: its sentence does not change, and it gains one scenario.
- **Python daemon:** It killed `git` alone, and left all that `git` had started.
- **With it:** Once a backup is given up, nothing it started is at work any more, whatever that was doing at that moment.
- **If refused:** A program that a hook, Git LFS or `ssh` starts in the few milliseconds between the look and the kill may run on after the backup was given up, with nobody to end it: it may go on uploading, or writing into the copy the next backup uses.
- **What it costs:** Some milliseconds more to give a backup up. Those programs stand still for that long before they are killed; nothing else is stopped. Were the epic's process itself to die in between, the daemon kills its process group as it does today, and with it what stands still there.
- **Advice:** Take it.

## Inbound Contract Diff

None.

## Outbound Effects Diff

`effects.yaml`, `subprocess.ipc`, after `signal://SIGKILL`:

```diff
+- signal://SIGSTOP  # just before SIGKILL, to the git of a backup out of time or given up and to a flow worker still there 20 s after it was told to stop, and to what either started that SIGKILL goes to: so that none starts another meanwhile
```

## MODIFIED Requirements

### Requirement: REQ-DAEMON-050 A backup given up leaves nothing at work

IF the `git` of a backup is out of time or given up, THEN the daemon SHALL kill it and each descendant of it that is in its process group or in that of the epic's process.

#### Scenario: A hook that never ends
- **GIVEN** a backup target whose push runs a hook that starts a program and never ends
- **WHEN** the time of that backup is over
- **THEN** the epic's record says that the backup failed, and neither the hook nor that program is running

#### Scenario: A hook that starts one program after another
- **GIVEN** a backup target whose push runs a hook that starts one program after another, each of which runs on, and never ends
- **WHEN** the time of that backup is over
- **THEN** none of those programs is running
