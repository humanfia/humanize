// A view that put its own query in the address -- a new chat, the folder picked in it -- as its
// address is asked for again: without a query it stands as it is, and the address says its folder
// again; with the folder it was first opened on, which is another one by now, it opens on that.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
const main = el('main', { id: 'page' })
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }))
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
window.hmzPaint = () => ({})
// As a browser does, it changes the address and tells nobody.
globalThis.history = { state: null, replaceState: (_state, _title, to) => to && (location.hash = to.slice(to.indexOf('#'))) }

const folders = ['/w/one', '/w/two'].map((path) => ({ path, name: path.slice(3), exists: true, missing: false }))
const served = daemon({
  methods: {
    'harnessdrivers.list': () => ({ harness_drivers: [] }),
    'workspaces.list': () => ({ workspaces: folders, here: '' }),
    'settings.get': () => ({}),
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })

const ONE = '#/new/chat?workspace=%2Fw%2Fone'
const TWO = '#/new/chat?workspace=%2Fw%2Ftwo'
const form = () => main.querySelector('[data-hmz=new-chat]')
const folder = () => main.querySelector('[data-part=folder]').textContent
/** Which folder's settings were read last: the one its chat would start in. */
const read = () => served.calls.findLast((one) => one.method === 'settings.get').params.workspace

/** Goes to an address, as a link pressed does, until the page has drawn it. */
async function goes(to) {
  location.hash = to
  window.dispatchEvent(new Event('hashchange'))
  await until(() => main.getAttribute('aria-busy') === null)
}
/** Opens a new chat on the first folder, and picks the second from its chip. */
async function moved() {
  await goes('#/flows')
  await goes(ONE)
  await until(() => form() && folder() === 'one' && read() === '/w/one')
  main.querySelector('[data-hmz=folder]').click()
  body.querySelectorAll('[role=menuitem]').find((one) => one.dataset.folder === '/w/two').click()
  await until(() => location.hash === TWO && read() === '/w/two')
  return form()
}

await import('../src/hmz/web/static/app.js')

ends()

test('a new chat moved to another folder, its address asked for again', async (t) => {
  await t.test('with the folder it was opened on, it opens on that folder', async () => {
    const was = await moved()
    await goes(ONE)
    await until(() => read() === '/w/one', 1000).catch(() => {})
    assert.equal(location.hash, ONE)
    assert.equal(folder(), 'one')
    assert.equal(read(), '/w/one')
    assert.notEqual(form(), was)
  })

  await t.test('with the folder it is on, it stands', async () => {
    const was = await moved()
    await goes(TWO)
    assert.equal(form(), was)
    assert.equal(location.hash, TWO)
  })

  await t.test('without a folder, where it was opened without one, it stands and says its folder again', async () => {
    await goes('#/flows')
    await goes('#/new/chat')
    await until(() => location.hash === ONE)
    const was = form()
    await goes('#/new/chat')
    assert.equal(form(), was)
    assert.equal(location.hash, ONE)
    assert.equal(folder(), 'one')
  })
})
