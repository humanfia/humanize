// The README's example, run as it stands: a program that imports the package by its name, against
// a daemon made up at the other end of a Unix socket.

import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

import { Peer, Pipe, PROTOCOL } from '../src/index.js'

const PACKAGE = fileURLToPath(new URL('../', import.meta.url))

test('REQ-SDKJS-001: the example of the README lists the epics of the daemon it is given', async (t) => {
  const [, example] = /^```js\n([\s\S]*?)^```$/m.exec(readFileSync(join(PACKAGE, 'README.md'), 'utf8'))
  const home = mkdtempSync(join(tmpdir(), 'hmz-readme-'))
  const asked = []
  const daemon = createServer((socket) => {
    const pipe = new Pipe(
      (bytes) => socket.write(bytes),
      () => socket.destroy(),
    )
    socket.on('data', (bytes) => pipe.feed(bytes))
    socket.on('close', () => pipe.end('closed'))
    new Peer(pipe, {
      call(method, params) {
        asked.push(method)
        if (method === 'session.hello') return { protocol: PROTOCOL }
        assert.equal(method, 'runs.list')
        assert.equal(params.limit, 10)
        return { runs: [{ name: 'brisk-otter', how: 'done' }] }
      },
    })
  })
  t.after(() => {
    daemon.close()
    rmSync(home, { recursive: true })
  })
  await once(daemon.listen(join(home, 's')), 'listening')

  // From the package's own directory, its name is the package itself.
  const ran = spawn(process.execPath, ['--input-type=module', '-', join(home, 's')], { cwd: PACKAGE, timeout: 20000 })
  let out = ''
  let err = ''
  ran.stdout.on('data', (bytes) => (out += bytes))
  ran.stderr.on('data', (bytes) => (err += bytes))
  ran.stdin.end(example)
  const [code] = await once(ran, 'close')
  assert.equal(code, 0, err)
  assert.deepEqual(asked, ['session.hello', 'runs.list'])
  assert.equal(out, 'brisk-otter done\n')
})
