# @humanfia/hmz-sdk

JavaScript / TypeScript JSON-RPC 2.0 and transport client for Humanize daemons

[Humanize](https://humanfia.ai/humanize/) runs agent flows in a daemon on your machine. This is the
client its web page and desktop application are written on: it reaches a daemon over whichever
route answers first, keeps reaching it, sends a write once however often the connection drops, and
takes up its subscriptions where they left off. It has no dependencies. The package is
`packages/hmz-sdk-javascript` of the
[repository](https://github.com/humanfia/humanize/tree/main/packages/hmz-sdk-javascript).

## Install

```sh
npm install @humanfia/hmz-sdk
```

The newest pre-release is `@humanfia/hmz-sdk@beta`. A daemon takes a client of its own release or
an older one of the same major protocol version, so install the version of your daemon.

The package is an ES module with its types, for browsers and for Node.js 20.3 or newer. `bridge()`
needs a `WebSocket`, which Node.js has from version 22 on; pass it one before that.

## Usage

A client is made of a daemon's entry and of the providers that open its routes. This program opens
the socket of the daemon on this machine, and lists its latest epics:

```js
import { createConnection } from 'node:net'
import { connect, local, Pipe } from '@humanfia/hmz-sdk'

const socket = {
  opens: (route) => route === 'unix:',
  open: (route, secret, { signal }) =>
    new Promise((resolve, reject) => {
      const carrier = createConnection({ path: process.argv[2], signal })
      const pipe = new Pipe(
        (bytes) => carrier.write(bytes),
        () => carrier.destroy(),
      )
      carrier.on('connect', () => resolve(pipe))
      carrier.on('data', (bytes) => pipe.feed(bytes))
      carrier.on('error', reject)
      carrier.on('close', () => pipe.end('closed'))
    }),
}

const client = connect(local(), [socket], { client: { name: 'example', kind: 'script' } })
const { runs } = await client.call('runs.list', { limit: 10 })
for (const run of runs) console.log(run.name, run.how)
client.close()
```

Save it as `epics.mjs`, and give it the daemon's socket, which is in the
[machine directory](https://humanfia.ai/humanize/reference/files):

```sh
node epics.mjs "$XDG_RUNTIME_DIR/hmz/daemon.sock"
```

Two providers come with the package: `bridge()` for a page that `hmz-web` serves, and `tauri()` for
the desktop application. The [daemon reference](https://humanfia.ai/humanize/reference/daemon) says
what can be called. The package says its own messages in English, unless `translated(fn)` is given a
function that says them in other words. `index.d.ts` documents everything the package exports.

## Contributing

Pull requests are welcome, and so are questions and bug reports in the
[issues](https://github.com/humanfia/humanize/issues). The
[Maintainer Guide](https://humanfia.ai/humanize/maintainer/) says how to set up a checkout and run
the checks.

## License

Apache-2.0 &copy; Humanfia
