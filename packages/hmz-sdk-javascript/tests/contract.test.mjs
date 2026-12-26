// The package against `protocol/sdk-js` and `protocol/daemon`: what it exports, which methods it
// takes for writes, and what of the machine it reaches.

import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import * as sdk from '../src/index.js'

const ROOT = new URL('../../../', import.meta.url)
const PACKAGE = new URL('packages/hmz-sdk-javascript/', ROOT)
const text = (path) => readFileSync(new URL(path, ROOT), 'utf8')
const DECLARED = text('protocol/sdk-js/sdk/index.d.ts')

/** The body of a class the declarations state, up to its `}` at the margin. */
const stated = (name) => new RegExp(`^export class ${name}\\b[^{]*\\{(?:\\}|\\n([\\s\\S]*?)^\\})`, 'm').exec(DECLARED)[1] ?? ''

test('REQ-SDKJS-001: what is declared is what is exported, by name, kind and type', () => {
  const said = [...DECLARED.matchAll(/^export (const|function|class) (\w+)/gm)]
  assert.ok(said.length > 15)
  assert.deepEqual(
    Object.keys(sdk).sort(),
    said.map(([, , name]) => name).sort(),
  )
  for (const [, kind, name] of said) {
    const held = sdk[name]
    if (kind === 'const') {
      assert.notEqual(held, undefined, name)
      continue
    }
    assert.equal(typeof held, 'function', name)
    assert.equal(/^class\b/.test(Function.prototype.toString.call(held)), kind === 'class', name)
    if (kind !== 'class') continue
    // Each method there is one of.
    for (const [, method] of stated(name).matchAll(/^ {2}(?!constructor)(\w+)\(/gm))
      assert.equal(typeof held.prototype[method], 'function', `${name}.${method}`)
  }
  assert.equal(sdk.LONGEST, 33554432)

  // The types are what a program is checked against: the package's are those, to the letter.
  const types = JSON.parse(text('packages/hmz-sdk-javascript/package.json')).exports['.'].types
  assert.equal(readFileSync(new URL(types, PACKAGE), 'utf8'), DECLARED)
})

test('REQ-SDKJS-002, INV-SDKJS-002: the writes are the methods of the daemon that take a key', () => {
  const { methods } = JSON.parse(text('protocol/daemon/openrpc.json'))
  const keyed = methods.filter(({ params }) => params.some(({ name }) => name === 'idem'))
  assert.ok(keyed.length > 50)
  assert.deepEqual([...sdk.WRITES].sort(), keyed.map(({ name }) => name).sort())
})

/**
 * A program of the package, over the desktop application's pipes and over `hmz web`'s, told the
 * commands and the addresses it asked for and each environment variable it read.
 */
const PROGRAM = `
const told = { commands: [], addresses: [], variables: [] }
const env = process.env
Object.defineProperty(process, 'env', {
  value: new Proxy(env, {
    get: (all, name) => (told.variables.push(String(name)), all[name]),
    set: (all, name) => (told.variables.push(String(name)), true),
  }),
})
const { bridge, connect, idem, Lines, encode, tauri, Pipe, Peer, PROTOCOL } = await import(process.argv[1])
told.variables.length = 0

const answers = {
  'session.hello': { protocol: PROTOCOL, daemon: { id: 'd' } },
  'epic.attach': { sub: 's', client: 'c' },
  'notices.subscribe': { sub: 'n' },
}
/** A daemon at the other end of what sends bytes back with \`back\`. */
const daemon = (back) => {
  const pipe = new Pipe(back, () => {})
  new Peer(pipe, { call: (method) => answers[method] ?? {} })
  return pipe
}
const base64 = (bytes) => btoa(String.fromCharCode(...bytes))

const callbacks = []
const listeners = {}
let served
const internals = {
  transformCallback: (callback) => callbacks.push(callback) - 1,
  async invoke(command, args) {
    told.commands.push(command)
    if (command === 'plugin:event|listen') listeners[args.event] = callbacks[args.handler]
    if (command === 'pipe_open') {
      served = daemon((bytes) => listeners.pipe_data({ payload: { pipe: 'p', data: base64(bytes) } }))
      setTimeout(() => listeners.pipe_state({ payload: { pipe: 'p', state: 'asking' } }))
      return { pipe: 'p' }
    }
    if (command === 'pipe_answer') listeners.pipe_state({ payload: { pipe: 'p', state: 'up' } })
    if (command === 'pipe_send') served.feed(Uint8Array.from(atob(args.data), (one) => one.charCodeAt(0)))
  },
}
class Socket {
  readyState = 1
  constructor(url) {
    told.addresses.push(url)
    this.daemon = daemon((bytes) => this.onmessage({ data: bytes.slice().buffer }))
    setTimeout(() => this.onopen())
  }
  send(bytes) {
    if (typeof bytes === 'string') setTimeout(() => this.onmessage({ data: '{"state":"up"}' }))
    else this.daemon.feed(bytes)
  }
  close() { this.readyState = 3 }
}

const web = bridge({ base: 'ws://here:1', WebSocket: Socket })
for (const [route, provider, options] of [
  ['ssh://box', tauri(internals), { install: true }],
  ['unix:', web, {}],
  ['tcp://far:4', web, {}],
]) {
  const client = connect({ name: 'x', routes: [route], secret: 'abcd' }, [provider], options)
  client.watch(({ state }) => state === 'asking' && client.answer(true))
  await client.call('workspaces.add', { workspace: '/srv' })
  await client.machines.list()
  await (await client.attach({ workspace: '/srv' }, () => {})).close()
  await (await client.notices(() => {})).close()
  client.close()
}
idem()
new Lines().push(encode({ a: 1 }))
await new Promise((resolve) => setTimeout(resolve, 50))
console.log(JSON.stringify(told))
process.exit(0)
`

test('INV-SDKJS-001: no file, variable or process is reached, and no command but those declared', () => {
  // Under node's own permissions no file may be written, no process started and no file read
  // but the package's; a program that tries is ended with an error.
  const here = fileURLToPath(PACKAGE)
  const ran = spawnSync(
    process.execPath,
    ['--permission', `--allow-fs-read=${here}*`, '--input-type=module', '-e', PROGRAM, `${here}src/index.js`],
    { encoding: 'utf8', cwd: here, timeout: 30_000 },
  )
  assert.equal(ran.status, 0, ran.stderr)
  const told = JSON.parse(ran.stdout)
  assert.deepEqual(told.variables, [])

  const effects = text('protocol/sdk-js/effects.yaml')
  const commands = [...effects.matchAll(/^ *- "?tauri:\/\/([^"\s#]+)/gm)].map(([, command]) => command)
  assert.deepEqual([...new Set(told.commands)].sort(), commands.sort())
  const addresses = [...effects.matchAll(/^ *- ws:\/\/\{arg:base\}(\/\w+)/gm)].map(([, path]) => `ws://here:1${path}`)
  assert.deepEqual([...new Set(told.addresses.map((url) => url.split('?')[0]))].sort(), addresses.sort())

  // And what no run of it shows: no module but its own, so that none reaches a file for it.
  for (const name of ['bridge', 'client', 'i18n', 'index', 'lines', 'peer', 'pipe', 'registry', 'routes', 'tauri', 'writes']) {
    const source = text(`packages/hmz-sdk-javascript/src/${name}.js`)
    for (const [, from] of source.matchAll(/^(?:import|export)\b[^'"\n]*from '([^']+)'/gm))
      assert.match(from, /^\.\/\w+\.js$/, name)
    const code = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
    assert.doesNotMatch(code, /\b(?:process|require|Deno|Bun)\b\s*[.(]|\bimport\s*\(/, name)
  }
})
