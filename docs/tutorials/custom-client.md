---
title: Write a client in another language
description: Talk to the Humanize daemon from a Node script with no dependencies, by running hmz connector stdio and speaking JSON-RPC over its lines.
---

# Write a client in another language

Write a small Node script that talks to the Humanize daemon the way Humanize Desktop does: it
runs `hmz connector stdio`, says hello, asks what the daemon serves, reads the epics of
a folder, and prints the notifications of a workspace it attaches to. Then point the same
script at a daemon on another machine.

Any language that can start a process and read and write lines can do the same. From Python,
use the SDK instead: see [Drive Humanize from Python](drive-from-python.md).

## What you need

- Humanize installed with its `stdio` connector (`'hmz[stdio]'`), so that `hmz` is on your `PATH`. See [Install and update](../user/install.md).
- Node 18 or newer. The script uses only Node's own modules.
- A project folder. This tutorial uses `~/shop`.

## 1. Start the pipe to the daemon

`hmz connector stdio` carries its standard input and output to this machine's daemon,
and starts the daemon if none runs. With `--route`, it reaches the daemon of another machine
instead (step 7).

Save this as `client.mjs` in `~/shop`:

```js [client.mjs]
import { spawn } from 'node:child_process'
import { createInterface } from 'node:readline'

// Which daemon, and which of its folders. With no route: this machine's daemon.
const [route, workspace = process.cwd()] = process.argv.slice(2)

const args = ['connector', 'stdio']
if (route) args.push('--route', route)
const hmz = spawn('hmz', args, { stdio: ['pipe', 'pipe', 'inherit'] })
if (process.env.SHOP_SECRET) {
  // A tcp or p2p route needs the daemon's secret, said on the first line.
  hmz.stdin.write(JSON.stringify({ secret: process.env.SHOP_SECRET }) + '\n')
}
const lines = createInterface({ input: hmz.stdout })
```

## 2. Send calls and read the answers

Every message is one line of JSON: a JSON-RPC 2.0 request, its answer, or a notification. The
first line `hmz` writes is `{"hmz":"stdio/1"}`; skip everything before it, which is whatever a
shell printed on the way. An answer carries the `id` of its request. A line without an `id` is
a notification.

Add to `client.mjs`:

```js [client.mjs]
let synced = false
let nextId = 0
const waiting = new Map()
let onNotice = () => {}

lines.on('line', (line) => {
  if (!synced) {
    synced = line === '{"hmz":"stdio/1"}'
    return
  }
  const message = JSON.parse(line)
  if ('id' in message) {
    const { resolve, reject } = waiting.get(message.id)
    waiting.delete(message.id)
    if (message.error) reject(new Error(`${message.error.code} ${message.error.message}`))
    else resolve(message.result)
  } else {
    onNotice(message.method, message.params)
  }
})

function call(method, params = {}) {
  const id = ++nextId
  hmz.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
  return new Promise((resolve, reject) => waiting.set(id, { resolve, reject }))
}
```

## 3. Say hello

`session.hello` is the first call of every session; the daemon refuses any other call before
it. It carries the protocol version your client was written against, and who your client is.

Add to `client.mjs`:

```js [client.mjs]
const hello = await call('session.hello', {
  protocol: '4.14.0',
  client: { name: 'shop-client', kind: 'sdk' },
})
console.log(`hello: hmz ${hello.version}, protocol ${hello.protocol}, device ${hello.device}`)
```

`kind` is one of a fixed list: `tui`, `web`, `desktop`, `cli`, `sdk`, `bridge`, `ai-chan` and
`runner`. The others name Humanize's own interfaces and processes, so a program of your own
says `sdk`, as the Python SDK does. `name` is yours to choose.

The daemon admits a client of its own major version and a minor version no newer than its own.
Any other is refused with error `426`, and its `data` holds the daemon's `protocol`. See
[Versions](../reference/daemon.md#versions).

## 4. Ask what the daemon serves, and read something

`rpc.discover` answers the daemon's OpenRPC document: every method, its parameters, its result
and its errors. The same document is
[`protocol/daemon/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/daemon/openrpc.json)
in the repository. Parameters go by name. `runs.list` reads the epics written down in a
workspace, which is a folder on the daemon's machine.

To parse `-a` and `-e` values, call `flows.parse` with `agents` and `envs` arrays and
an optional `workspace`. It takes no flow name and loads no flow. To check a flow,
use `flows.check`. Bare names search user and installed flows. A workspace flow
needs `@local/<id>` or a path. A read-only Ai-chan session cannot use `flows.get`,
`flows.check` or `flows.params` with `@local/` flows, paths or repository refs.

Add to `client.mjs`:

```js [client.mjs]
const spec = await call('rpc.discover')
const served = spec.methods.some((method) => method.name === 'runs.list')
console.log(`discover: runs.list is ${served ? '' : 'not '}served`)

const runs = await call('runs.list', { workspace, limit: 5 })
console.log(`runs: ${runs.total} epics in ${workspace}`)
```

## 5. Receive notifications

`epic.attach` makes your client one frontend of a workspace, as an open tab of Humanize Desktop
is. The daemon then sends `epic.event` notifications: a `welcome`, the state of the workspace,
`live` once you are caught up, and every change after that. `epic.detach` lets your client go,
and its last message is `gone`.

Add to `client.mjs`:

```js [client.mjs]
const live = new Promise((resolve) => {
  onNotice = (method, params) => {
    if (method !== 'epic.event') return
    console.log(`event: ${params.message.type}`)
    if (params.message.type === 'live') resolve()
  }
})
const { sub } = await call('epic.attach', { workspace, replay: false })
await live
await call('epic.detach', { sub })

hmz.stdin.end()
```

`onNotice` skips every notification it does not know. Do the same for fields: a daemon of a
newer minor version may add notifications, message types and fields, and a client must ignore
the ones it does not know.

## 6. Run it

From `~/shop`:

```sh
node client.mjs
```

```text
hello: hmz 0.0.0, protocol 4.14.0, device local
discover: runs.list is served
runs: 0 epics in /Users/alex/shop
event: welcome
event: clients
event: claims
event: away
event: run
event: sessions
event: calls
event: waiting
event: pending
event: usage
event: board
event: envs
event: live
event: gone
```

The device is `local`: this machine's daemon trusts the pipe. `0.0.0` is `hmz` installed from
git; yours prints the version you installed.

## 7. Reach another machine

Give the script a [route](../reference/daemon.md#routes) and it reaches another daemon. The script
does not change: `hmz connector stdio --route` opens the route, and your lines go
through it. The workspace is a folder on that daemon's machine, so pass it too.

Over SSH, the route is trusted and needs nothing more. `'hmz[stdio]'` must be installed on the host:

```sh
node client.mjs ssh://alex@studio /home/alex/shop
```

Over TCP, the route is wrapped in TLS 1.3 keyed by a named secret of that daemon. On
`studio`, where `'hmz[tcp]'` is installed, listen on a port, then make a secret for your client
from another terminal there:

```sh
hmz serve --listen tcp://0.0.0.0:41817
```

```sh
hmz secret create shop-client
```

Then, on your machine, hand the script the secret it printed:

```sh
SHOP_SECRET=<the secret> node client.mjs tcp://studio:41817 /home/alex/shop
```

```text
hello: hmz 0.0.0, protocol 4.14.0, device shop-client
discover: runs.list is served
runs: 0 epics in /home/alex/shop
event: welcome
event: clients
event: claims
event: away
event: run
event: sessions
event: calls
event: waiting
event: pending
event: usage
event: board
event: envs
event: live
event: gone
```

The device is now `shop-client`, the name of the secret. See
[Connect to other machines](../user/daemons.md) for routes, listeners and secrets.

## 8. Before you write

Every method that changes something takes an `idem` parameter. Send a fresh key, such as
`crypto.randomUUID()`, with each write you mean to do once. If the connection drops before the
answer comes, send the same call with the same key again: within 600 seconds the daemon
answers what it answered the first time, and does not do it twice.

## What you did

- Ran `hmz connector stdio` and skipped to its `{"hmz":"stdio/1"}` line.
- Called `session.hello` first, with your protocol version and the kind `sdk`.
- Listed the daemon's methods with `rpc.discover` and read epics with `runs.list`.
- Attached to a workspace and printed its `epic.event` notifications until `live`.
- Reached a daemon over SSH and over TCP with a named secret, without changing the script.

## Next

- [Daemon and wire](../reference/daemon.md): routes, secrets, lines and versions.
- [`protocol/daemon/openrpc.json`](https://github.com/humanfia/humanize/blob/main/protocol/daemon/openrpc.json):
  every method and notification.
- [Drive Humanize from Python](drive-from-python.md): the same work through the SDK.
