// The page as the macOS app carries it: no server behind it, Tauri's asset protocol answering a
// path that is none of the page's files with its index.html, 200, and Local reached through the
// app's pipes. Set up before api.js is loaded, which reads then whether it is in the app; what was
// fetched before then, such as i18n.js's catalogs, is not counted.

import './files.mjs'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { after, test } from 'node:test'

import { daemon, fakeTauri } from './helpers.mjs'
import { page } from './page.mjs'

page()
// The macOS app's web view, whatever machine runs the test: on Windows the page reaches Local
// over `wsl`.
Object.defineProperty(navigator, 'platform', { value: 'MacIntel' })

/** The page's files, as tauri.conf.json's `frontendDist` builds them into the app. */
const CARRIED = new URL('../src/hmz/web/static/', import.meta.url)

/** Each path the page asked the app for that is none of its files. */
const unknown = []

// What the app answers every request of the page with.
globalThis.fetch = async (url) => {
  const asked = new URL(String(url), 'tauri://localhost/')
  // A catalog i18n.js asks for by its own `import.meta.url`: a `file:` URL here.
  const file = asked.protocol === 'file:' ? asked : new URL(`.${asked.pathname}`, CARRIED)
  try {
    return new Response(await readFile(file))
  } catch {
    unknown.push(asked.pathname)
    return new Response(await readFile(new URL('index.html', CARRIED)), { headers: { 'content-type': 'text/html' } })
  }
}

const app = fakeTauri(daemon({ methods: { 'workspaces.list': () => ({ workspaces: [{ name: 'app', path: '/w/app' }] }) } }))
globalThis.__TAURI_INTERNALS__ = app.internals
const api = await import('../src/hmz/web/static/api.js')
const { firstWorkspace } = await import('../src/hmz/web/static/places.js')
// Local is let go of however the test ends, so that a failure is told and the runner exits.
after(() => api.forget('local'))

// Ten seconds: what never settles fails here, rather than holding the runner.
test('what the page waits on to start, and the folder a new chat opens on, ask the app for nothing but its files', { timeout: 10_000 }, async () => {
  // What app.js waits on before it draws the sidebar or any view.
  assert.equal(await api.started(), '')
  // The folder a new chat opens on, as Local lists it through the app's pipes.
  assert.equal(await firstWorkspace(), '/w/app')
  assert.deepEqual(
    app.invoked.find(([command]) => command === 'pipe_open'),
    ['pipe_open', { route: 'unix:', secret: '' }],
  )
  assert.deepEqual(unknown, [])
})
