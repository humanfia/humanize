# A harness driver that hangs as the daemon stops

Nothing here is in force, and no code of it is written. "The Python daemon" is the one this daemon
replaces, at 3c92922b0.

## Compatibility

- **Level:** `additive`
- **Migration:** None. No message, file or variable changes, and `info.version` stays 4.16.0, which no release has yet.

## Proposals

### S1 A harness driver is killed 5 seconds after the daemon that stops has closed it

- **What:** The daemon keeps processes of harness drivers of its own, which it asks for models, accounts, sessions to adopt and whether an agent may start. As it stops it closes their standard input and waits up to 5 seconds. One still there then would be killed with its process group, and waited for.
- **Where:** `packages/hmz-daemon/src/server.rs`, where the daemon stops. Today `effects.yaml` allows this only 20 seconds after the input ended, which is longer than the daemon waits, so it kills nothing.
- **Python daemon:** Its drivers ran within it, and ended with it.
- **With it:** No harness driver that said `driver.hello` to the daemon is left once the daemon is gone.
- **If refused:** A harness driver that hangs as it ends outlives the daemon, with nobody to end it: it keeps its memory until the machine restarts or someone kills it by hand. One that ends within 5 seconds leaves nothing either way.
- **What it costs:** A driver that would have ended by itself after more than 5 seconds is cut short, and a program it started in a session of its own is not reached by the kill and may run on. The daemon takes no longer to stop.
- **What it leaves alone:** Env drivers, which are never killed for this, as REQ-ENVDRV-020 has them take down what they opened. The drivers of a runner, which outlives the daemon (REQ-DAEMON-025) and gives its own 20 seconds.
- **Advice:** Take it.

For the user:

- 同意：守护进程停止时，如果某个 AI 工具的驱动卡住，5 秒后会被强制结束，不留下残留进程。
- 不同意：卡住的驱动会在守护进程退出后继续运行、占用内存，直到你手动结束它或重启电脑。
- 代价：需要超过 5 秒才能正常收尾的驱动会被中途打断，它单独启动的程序也可能继续运行；守护进程停止的时间不会变长，环境驱动不受影响。

## Inbound Contract Diff

None.

## Outbound Effects Diff

`effects.yaml`, `subprocess.ipc`, in the line of `signal://SIGKILL`:

```diff
-of a harness driver whose turn does not stop, or that is still there 20 s after its input ended;
+of a harness driver whose turn does not stop, or that is still there 20 s after its input ended, or 5 s after where the daemon itself stops;
```

## ADDED Requirements

### Requirement: REQ-DAEMON-056 No harness driver left by a daemon that stops

IF a harness driver is still there 5 seconds after a daemon that stops has closed its standard input, THEN the daemon SHALL kill the process group of that driver and wait for its end before it exits.

#### Scenario: A driver that hangs as it ends
- **GIVEN** a harness driver the daemon asked for its models, which ignores the end of its standard input and `SIGTERM`
- **WHEN** the daemon is sent `SIGTERM`
- **THEN** once the daemon has exited, that driver process is not running

#### Scenario: A driver that is still answering
- **GIVEN** a harness driver that never answers the call the daemon made of it, and ignores the end of its standard input
- **WHEN** the daemon is sent `SIGTERM`
- **THEN** once the daemon has exited, that driver process is not running

#### Scenario: An env driver that takes its time
- **GIVEN** an env driver that takes 30 seconds to take down what it opened once its standard input ended
- **WHEN** the daemon is sent `SIGTERM`
- **THEN** the daemon exits without killing it, and it takes down what it opened
