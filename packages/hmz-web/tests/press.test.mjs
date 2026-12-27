// A row of the sidebar and a choice of a menu that is read again stand while they are pressed on:
// a button put in place of the one pressed gets no click. What was read meanwhile is drawn once
// the press is done.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
const main = el('main', { id: 'page', class: 'main' })
main.box = { left: 0, top: 0, width: 1000, height: 700 }
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }))
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
document.hasFocus = () => true
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }

/** What the daemon lists: its chats, by their titles. */
let titles = ['One', 'Two']
const served = daemon({
  methods: {
    'chat.list': () => ({ total: titles.length, offset: 0, chats: titles.map((title, at) => ({ id: `c${at}`, title, task: title, workspace: '/w', workdir: '/w', state: 'resting', slot: '', archived: false, began: '2026-01-01T00:00:00Z', agents: [], sessions: [] })) }),
    'runs.list': () => ({ total: 0, offset: 0, runs: [], flows: [], counts: {} }),
    'workspaces.list': () => ({ here: '', workspaces: [{ path: '/w', exists: true }] }),
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
const { pressing } = await import('../src/hmz/web/static/press.js')
const { stepped } = await import('../src/hmz/web/static/chips/steps.js')

ends()

const press = (on) => on.dispatchEvent(new Event('pointerdown'))
const release = (how = 'pointerup') => dispatchEvent(new Event(how))

test('a press is down until its click has been heard, however it ends', async () => {
  for (const how of ['pointerup', 'pointercancel', 'dragend']) {
    const box = el('div', {})
    let done = 0
    const pressed = pressing(box, () => (done += 1))
    assert.equal(pressed(), false)
    release(how)
    await sleep(5)
    assert.equal(done, 0, 'one that began elsewhere is none of its own')
    press(box)
    assert.equal(pressed(), true)
    release(how)
    assert.equal(pressed(), true, 'its click is still to come')
    await sleep(5)
    assert.equal(pressed(), false)
    assert.equal(done, 1)
    // Pressed again before the last is over, it is one press on.
    press(box)
    release(how)
    press(box)
    await sleep(5)
    assert.equal(pressed(), true)
    release(how)
  }
})

test('a menu read again under a press is drawn again after it', async () => {
  let models = ['one']
  const menu = stepped({ levels: () => [{ key: 'model', title: 'Model', said: models.join() }] })
  body.append(menu.node)
  const row = () => menu.node.querySelector('[data-hmz=step-model]')
  const was = row()
  press(menu.node)
  models = ['one', 'two']
  menu.again()
  assert.ok(row() === was)
  release()
  assert.ok(row() === was, 'until its click is made')
  await sleep(5)
  assert.ok(row() !== was)
  assert.ok(row().textContent.includes('one,two'))
  menu.node.remove()
})

test('a list of the sidebar read again under a press is drawn again after it', async () => {
  location.hash = '#/new/chat'
  await import('../src/hmz/web/static/app.js')
  const list = () => body.querySelector('[data-hmz=epics]')
  const rows = () => list()?.querySelectorAll('.side-item') ?? []
  await until(() => rows().length === 2)
  const was = rows()[0]
  press(list())
  titles = ['One', 'Three']
  api.refresh('chat.list')
  const reads = () => served.calls.filter((one) => one.method === 'chat.list').length
  const before = reads()
  await until(() => reads() > before)
  await sleep(50)
  assert.ok(rows()[0] === was)
  assert.ok(!list().textContent.includes('Three'))
  release()
  assert.ok(rows()[0] === was, 'until its click is made')
  await until(() => list().textContent.includes('Three'))
})
