// The page as the desktop app carries it: no server behind it, Tauri's asset protocol answering a
// path that is none of the page's files with its index.html, 200, and Local reached through the
// app's pipes. Set up before any module of the page is loaded, which reads then where it is shown.

import './files.mjs'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'

import { daemon, fakeTauri } from './helpers.mjs'
import { page } from './page.mjs'

page()

/** The page's files, as tauri.conf.json's `frontendDist` builds them into the app. */
const CARRIED = new URL('../static/', import.meta.url)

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
const api = await import('../static/api.js')
const { firstWorkspace } = await import('../static/places.js')

test('the page the app carries starts and offers a folder, asking the app for nothing but its files', async () => {
  // What app.js waits on before it draws the sidebar or any view.
  assert.equal(await api.started(), '')
  // The folder a new chat opens on, as Local lists it through the app's pipes.
  assert.equal(await firstWorkspace(), '/w/app')
  assert.deepEqual(
    app.invoked.find(([command]) => command === 'pipe_open'),
    ['pipe_open', { route: 'unix:', secret: '' }],
  )
  assert.deepEqual(unknown, [])
  ;(await api.client('local')).close()
})
