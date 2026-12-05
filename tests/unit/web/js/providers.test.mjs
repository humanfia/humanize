import assert from 'node:assert/strict'
import { test } from 'node:test'

import { bridge, connect, tauri } from '../../../../src/hmz/web/static/rpc/index.js'
import { toBase64 } from '../../../../src/hmz/web/static/rpc/pipe.js'
import { daemon, duplex, sleep, until } from './helpers.mjs'

/** A WebSocket the test drives: what the page sends is in `sent`, `onsent` told each. */
class FakeSocket {
  static made = []
  constructor(url) {
    this.url = url
    this.sent = []
    this.readyState = 0
    this.closedWith = null
    FakeSocket.made.push(this)
    setTimeout(() => {
      this.readyState = 1
      this.onopen?.()
    })
  }
  send(data) {
    this.sent.push(data)
    this.onsent?.(data)
  }
  close(code = 1000, reason = '') {
    if (this.readyState === 3) return
    this.readyState = 3
    this.closedWith = code
    setTimeout(() => this.onclose?.({ code, reason }))
  }
  /** The server sends `data`. */
  says(data) {
    this.onmessage?.({ data })
  }
}

const noState = () => {}

test('the bridge reaches unix: over /rpc, and is up once the WebSocket opens', async () => {
  FakeSocket.made = []
  const provider = bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })
  assert.ok(['unix:', 'ssh://box', 'wsl', 'tcp://box:1', 'p2p'].every((route) => provider.opens(route)))
  assert.ok(!provider.opens('wss://box') && !provider.opens('stdio:local') && !provider.opens('unix:/tmp/s'))
  const pipe = await provider.open('unix:', '', { state: noState, signal: new AbortController().signal })
  const socket = FakeSocket.made[0]
  assert.equal(socket.url, 'ws://127.0.0.1:9/rpc')
  assert.equal(socket.binaryType, 'arraybuffer')
  const got = []
  pipe.listen((bytes) => got.push(...bytes), () => {})
  socket.says(Uint8Array.of(1, 2, 3).buffer)
  pipe.send(Uint8Array.of(9))
  assert.deepEqual(got, [1, 2, 3])
  assert.deepEqual([...socket.sent[0]], [9])
  // Text from the server ends the pipe.
  let why = null
  pipe.listen(() => {}, (said) => (why = said))
  socket.says('{"state":"up"}')
  assert.equal(why, 'The server sent text.')
})

test('the bridge dials other routes, telling their state until up', async () => {
  FakeSocket.made = []
  const provider = bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })
  const states = []
  const opening = provider.open('ssh://me@box?jump=gate', '', {
    state: (state, detail) => states.push([state, detail]),
    signal: new AbortController().signal,
  })
  await sleep(1)
  const socket = FakeSocket.made[0]
  assert.equal(socket.url, 'ws://127.0.0.1:9/dial?route=ssh%3A%2F%2Fme%40box%3Fjump%3Dgate')
  // A trusted route is sent no secret.
  assert.deepEqual(socket.sent, [])
  socket.says('{"state":"connecting","detail":"ssh me@box"}')
  socket.says('{"state":"installing","detail":"uv tool install hmz"}')
  socket.says('{"state":"up","detail":""}')
  const pipe = await opening
  assert.deepEqual(states, [
    ['connecting', 'ssh me@box'],
    ['installing', 'uv tool install hmz'],
  ])
  const got = []
  pipe.listen((bytes) => got.push(...bytes), () => {})
  socket.says(Uint8Array.of(7).buffer)
  assert.deepEqual(got, [7])
})

test('the bridge sends an untrusted route\'s secret as its first message, never in the address', async () => {
  for (const route of ['tcp://box:1', 'p2p']) {
    FakeSocket.made = []
    const provider = bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })
    const opening = provider.open(route, 'the-secret', { state: noState, signal: new AbortController().signal })
    await sleep(1)
    const [socket] = FakeSocket.made
    assert.equal(socket.url, `ws://127.0.0.1:9/dial?route=${encodeURIComponent(route)}`)
    assert.deepEqual(socket.sent, [JSON.stringify({ secret: 'the-secret' })])
    socket.says('{"state":"up","detail":""}')
    await opening
  }
})

test('the bridge fails a route with what was said last, or the reason it closed with', async () => {
  FakeSocket.made = []
  const provider = bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })
  const failing = provider.open('tcp://box:1', 'x', { state: noState, signal: new AbortController().signal })
  await sleep(1)
  FakeSocket.made[0].says('{"state":"failed","detail":"Connection refused."}')
  FakeSocket.made[0].close(1011)
  await assert.rejects(failing, /Connection refused\./)

  const local = provider.open('unix:', '', { state: noState, signal: new AbortController().signal })
  FakeSocket.made[1].onopen = null
  FakeSocket.made[1].close(1011, 'The daemon cannot be reached: no socket')
  await assert.rejects(local, /The daemon cannot be reached: no socket/)

  const abort = new AbortController()
  const given = provider.open('tcp://box:1', 'x', { state: noState, signal: abort.signal })
  abort.abort()
  await assert.rejects(given, /Given up/)
  assert.equal(FakeSocket.made[2].readyState, 3)
})

test('the bridge tells a route that asks, and sends the answer as text until the carrier is up', async () => {
  for (const install of [true, false]) {
    FakeSocket.made = []
    const provider = bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })
    const states = []
    const opening = provider.open('ssh://box', 'x', {
      state: (state, detail) => states.push([state, detail]),
      asked: async () => install,
      signal: new AbortController().signal,
    })
    await sleep(1)
    const socket = FakeSocket.made[0]
    socket.says('{"state":"asking","detail":"hmz is not installed on box."}')
    await until(() => socket.sent.length === 1)
    assert.deepEqual(socket.sent, [JSON.stringify({ install })])
    assert.deepEqual(states, [['asking', 'hmz is not installed on box.']])
    if (install) {
      socket.says('{"state":"installing","detail":"hmz 1.2.3"}')
      socket.says('{"state":"up","detail":""}')
      await opening
    } else {
      socket.says('{"state":"failed","detail":"hmz is not installed on box."}')
      socket.close(1011, 'hmz is not installed on box.')
      await assert.rejects(opening, { message: 'hmz is not installed on box.' })
    }
  }
  // An answer that comes once the socket has closed is not sent.
  FakeSocket.made = []
  let answered
  const provider = bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })
  const gone = provider.open('ssh://box', 'x', { state: noState, asked: () => new Promise((resolve) => (answered = resolve)), signal: new AbortController().signal })
  await sleep(1)
  FakeSocket.made[0].says('{"state":"asking","detail":"hmz is not installed on box."}')
  FakeSocket.made[0].close(1001)
  await assert.rejects(gone)
  answered(true)
  await sleep(1)
  assert.deepEqual(FakeSocket.made[0].sent, [])
})

/** Tauri's internals as a page sees them, with an app that opens pipes to `served`, asking first where `asks`. */
function fakeTauri(served, { asks = false } = {}) {
  const callbacks = new Map()
  const listeners = new Map()
  const app = new Map()
  const invoked = []
  let next = 0
  const emit = (event, payload) => listeners.get(event)?.({ event, id: 1, payload })
  return {
    invoked,
    emit,
    internals: {
      transformCallback: (fn) => {
        callbacks.set(++next, fn)
        return next
      },
      async invoke(command, args) {
        invoked.push([command, args])
        await sleep(1)
        if (command === 'plugin:event|listen') {
          listeners.set(args.event, callbacks.get(args.handler))
          return args.handler
        }
        if (command === 'pipe_open') {
          const pipe = `p${app.size + 1}`
          const [mine, theirs] = duplex()
          served.serve(theirs)
          app.set(pipe, mine)
          mine.listen(
            (bytes) => emit('pipe_data', { pipe, data: toBase64(bytes) }),
            (why) => emit('pipe_closed', { pipe, why }),
          )
          // The app tells the state before it answers, as it may.
          emit('pipe_state', { pipe, state: 'connecting', detail: 'dialing' })
          if (asks) emit('pipe_state', { pipe, state: 'asking', detail: 'hmz is not installed on box.' })
          else setTimeout(() => emit('pipe_state', { pipe, state: 'up', detail: '' }), 5)
          return { pipe }
        }
        if (command === 'pipe_answer') {
          if (args.install) {
            emit('pipe_state', { pipe: args.pipe, state: 'installing', detail: 'hmz 1.2.3' })
            emit('pipe_state', { pipe: args.pipe, state: 'up', detail: '' })
          } else {
            emit('pipe_state', { pipe: args.pipe, state: 'failed', detail: 'hmz is not installed on box.' })
            emit('pipe_closed', { pipe: args.pipe, why: 'hmz is not installed on box.' })
          }
          return null
        }
        if (command === 'pipe_send') return app.get(args.pipe).send(Uint8Array.from(atob(args.data), (c) => c.charCodeAt(0)))
        if (command === 'pipe_close') return app.get(args.pipe).close('closed by the page')
        throw new Error(`no command ${command}`)
      },
    },
  }
}

test('the desktop app pipes carry a session through pipe_open, pipe_send and its events', async () => {
  const served = daemon()
  const fake = fakeTauri(served)
  const provider = tauri(fake.internals)
  assert.ok(['unix:', 'wsl:Ubuntu', 'ssh://box', 'tcp://h:1', 'p2p'].every((route) => provider.opens(route)) && !provider.opens('wss://box'))
  const states = []
  const client = connect({ name: 'local', routes: ['unix:'] }, [provider], { client: { name: '', kind: 'desktop' } })
  client.watch((state) => states.push(state.state))
  assert.deepEqual(await client.call('echo', { big: 'x'.repeat(100000) }), { big: 'x'.repeat(100000) })
  assert.deepEqual(states.slice(0, 2), ['connecting', 'up'])
  assert.deepEqual(fake.invoked.filter(([command]) => command === 'pipe_open'), [['pipe_open', { route: 'unix:', secret: '' }]])
  assert.deepEqual(
    fake.invoked.filter(([command]) => command === 'plugin:event|listen').map(([, args]) => args.event),
    ['pipe_state', 'pipe_data', 'pipe_closed'],
  )
  client.close()
  await until(() => fake.invoked.some(([command]) => command === 'pipe_close'))
})

test('a pipe of the desktop app that asks is answered with pipe_answer', async () => {
  for (const install of [true, false]) {
    const served = daemon()
    const fake = fakeTauri(served, { asks: true })
    const client = connect({ name: 'box', routes: ['ssh://box'] }, [tauri(fake.internals)], { client: { name: '', kind: 'desktop' } })
    await until(() => client.state.state === 'asking')
    assert.deepEqual(client.state, { state: 'asking', detail: 'hmz is not installed on box.' })
    assert.ok(!fake.invoked.some(([command]) => command === 'pipe_answer'))
    client.answer(install)
    await until(() => fake.invoked.some(([command]) => command === 'pipe_answer'))
    assert.deepEqual(fake.invoked.filter(([command]) => command === 'pipe_answer'), [['pipe_answer', { pipe: 'p1', install }]])
    if (install) assert.deepEqual(await client.call('echo', {}), {})
    else {
      await until(() => client.state.state === 'failed')
      assert.deepEqual(client.state, { state: 'failed', detail: 'hmz is not installed on box.' })
    }
    client.close()
  }
})

test('a client closed while it asks closes the carrier that asked, and answers it nothing', async () => {
  const fake = fakeTauri(daemon(), { asks: true })
  const piped = connect({ name: 'box', routes: ['ssh://box'] }, [tauri(fake.internals)])
  await until(() => piped.state.state === 'asking')
  piped.close()
  await until(() => fake.invoked.some(([command]) => command === 'pipe_close'))
  assert.deepEqual(fake.invoked.filter(([command]) => command === 'pipe_close'), [['pipe_close', { pipe: 'p1' }]])

  FakeSocket.made = []
  const dialed = connect({ name: 'box', routes: ['ssh://box'] }, [bridge({ base: 'ws://127.0.0.1:9', WebSocket: FakeSocket })])
  await until(() => FakeSocket.made.length === 1 && FakeSocket.made[0].readyState === 1)
  const [socket] = FakeSocket.made
  socket.says('{"state":"asking","detail":"hmz is not installed on box."}')
  assert.equal(dialed.state.state, 'asking')
  dialed.close()
  assert.equal(socket.closedWith, 1000)
  // What the server says of it after is said of no daemon.
  socket.says('{"state":"asking","detail":"hmz is not installed on box."}')
  await sleep(5)
  assert.equal(dialed.state.state, 'idle')
  assert.deepEqual(socket.sent, [])
  assert.ok(!fake.invoked.some(([command]) => command === 'pipe_answer'))
})

test('the desktop app opens an untrusted route with the daemon\'s secret', async () => {
  const fake = fakeTauri(daemon())
  const client = connect({ name: 'box', routes: ['p2p'], secret: 'the-secret' }, [tauri(fake.internals)])
  await client.call('echo', {})
  assert.deepEqual(fake.invoked.filter(([command]) => command === 'pipe_open'), [['pipe_open', { route: 'p2p', secret: 'the-secret' }]])
  client.close()
})

test('a route the desktop app refuses to open leaves the daemon failed with the sentence the app said', async () => {
  // A command of Tauri that answers `Err(String)` rejects with the bare string, not with an Error.
  const internals = {
    transformCallback: () => 1,
    invoke: async (command, args) => {
      if (command === 'pipe_open') throw `${args.route} cannot be reached from here.`
      return 1
    },
  }
  const client = connect({ name: 'box', routes: ['wsl'] }, [tauri(internals)], { client: { name: '', kind: 'desktop' } })
  try {
    await assert.rejects(client.call('echo', {}), { code: 503, message: 'wsl cannot be reached from here.' })
    assert.deepEqual(client.state, { state: 'failed', detail: 'wsl cannot be reached from here.' })
  } finally {
    client.close()
  }
})
