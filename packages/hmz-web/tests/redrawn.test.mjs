// What a view reads again is put in place of what stood there, and not under a press on it: a
// button that went before its release gets no click. It is drawn once the press is over.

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
document.head ??= el('head', {})
body.constructor.prototype.scrollTop ??= 0
globalThis.MutationObserver ??= class {
  observe() {}
  disconnect() {}
}
window.hmzPaint = () => ({})
globalThis.history = {
  state: null,
  replaceState(state) {
    this.state = state
  },
}

/** How many times something else is to be read: each reading says another thing. */
let round = 0
/** The newer versions there are of what is installed. */
let newer = []
const chat = () => ({ id: 'c1', title: `Chat ${round}`, task: `Chat ${round}`, workspace: '/w', workdir: '/w', state: 'asking', slot: '', asking: ['1:1'], archived: false, began: '2026-01-01T00:00:00Z', agents: [], sessions: [] })
const served = daemon({
  methods: {
    'chat.list': () => ({ total: 1, offset: 0, chats: [chat()] }),
    'runs.list': () => ({ total: 0, offset: 0, runs: [], flows: [], counts: {} }),
    'hosts.running': () => ({ running: [] }),
    'workspaces.list': () => ({ here: '', workspaces: [{ path: '/w', exists: true }] }),
    'flows.list': () => ({ flows: [{ name: 'tidy', whose: '', about: `Tidies ${round}` }], skipped: [] }),
    'flowverses.list': () => ({ verses: [{ name: 'official', fixed: true, error: `of ${round}` }], installed: [], updates: newer }),
    'flowverses.get': () => ({ name: 'official', fixed: true, flows: [], skipped: [] }),
    'runs.usage': () => ({ days_back: 30, whole: { money: `$${round}`, runs: 1, tokens: '1', worked: '1s', cost: 1 }, ended: {}, days: [{ day: '2026-01-01', cost: 1, money: '$1', runs: 1, tokens: '1' }], flows: [{ flow: 'tidy', runs: 1, money: `$${round}`, cost: 1, tokens: '1', worked: '1s' }] }),
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
const { afterPress } = await import('../src/hmz/web/static/press.js')

ends()

const press = (on) => on.dispatchEvent(new Event('pointerdown'))
const release = () => dispatchEvent(new Event('pointerup'))
const overlay = body.querySelector('.overlay')

test('told to draw under a press, it draws once, the last it was told, when that is over', async () => {
  const box = el('div', {})
  const drawn = []
  const draw = afterPress(box, (...from) => drawn.push(from))
  draw(1, 'a')
  press(box)
  draw(2, 'b')
  draw(3, 'c')
  assert.deepEqual(drawn, [[1, 'a']])
  release()
  assert.deepEqual(drawn, [[1, 'a']], 'until its click is made')
  await sleep(5)
  assert.deepEqual(drawn, [[1, 'a'], [3, 'c']])
  press(box)
  release()
  await sleep(5)
  assert.equal(drawn.length, 2, 'nothing is owed twice')
})

/** Reads a method again, and waits until what it answered was heard. */
async function reread(method) {
  const reads = () => served.calls.filter((one) => one.method === method).length
  const before = reads()
  api.refresh(method)
  await until(() => reads() > before)
  await sleep(50)
}

/**
 * Reads again, twice, under one press in what `within` finds, and sees what `find` finds drawn
 * after it: of what was read last, which `says` tells by it.
 */
async function stands(within, find, method, says) {
  const was = find()
  press(within())
  for (const _ of [1, 2]) {
    round += 1
    await reread(method)
    assert.ok(find() === was, 'it stands under the press')
  }
  release()
  assert.ok(find() === was, 'until its click is made')
  await until(() => find() && find() !== was)
  assert.ok(says(find()), 'what was read last is what is drawn')
}

const goes = (to) => {
  location.hash = to
  dispatchEvent(new Event('hashchange'))
}

test('a view read again leaves what is pressed on', async (t) => {
  location.hash = '#/new/chat'
  await import('../src/hmz/web/static/app.js')

  await t.test('a chat waiting, under a new chat', async () => {
    const find = () => main.querySelector('[data-hmz=next-step]')
    await until(find)
    await stands(() => main.querySelector('[data-hmz=next-steps]'), find, 'chat.list', (row) => row.textContent.includes(`Chat ${round}`))
  })
  await t.test('a flow installed', async () => {
    goes('#/flows')
    const find = () => main.querySelector('[data-flow=tidy]')
    await until(find)
    await stands(() => main.querySelector('[data-hmz=flows]'), find, 'flows.list', (card) => card.textContent.includes(`Tidies ${round}`))
  })
  await t.test('a flow installed, as what is newer is read after it', async () => {
    const card = () => main.querySelector('[data-flow=tidy]')
    const was = card()
    press(main.querySelector('[data-hmz=flows]'))
    round += 1
    await reread('flows.list')
    newer = [{ flow: 'tidy', from: '1', to: '2' }]
    await reread('flowverses.list')
    assert.ok(card() === was)
    release()
    await until(() => card() !== was)
    assert.ok(card().textContent.includes(`Tidies ${round}`), card().textContent)
    assert.ok(card().textContent.includes('2 out'), card().textContent)
  })
  await t.test('where a flow stands, as a newer version is told of over it', async () => {
    const banner = () => main.querySelector('[data-hmz=update-banner]')
    newer = []
    await reread('flowverses.list')
    await until(() => !banner())
    press(main.querySelector('.view-pad'))
    newer = [{ flow: 'tidy', from: '1', to: '3' }]
    await reread('flowverses.list')
    assert.ok(!banner(), 'nothing pushes it down under the press')
    release()
    assert.ok(!banner(), 'until its click is made')
    await until(banner)
    assert.ok(banner().textContent.includes('3'))
  })
  await t.test('the tab of a flowverse', async () => {
    goes('#/flows?tab=verses')
    const find = () => main.querySelectorAll('[role=tab]').find((one) => one.dataset.verse === 'official')
    await until(find)
    await stands(() => main.querySelector('[data-hmz=flows]'), find, 'flowverses.list', (tab) => tab.title.endsWith(`of ${round}`))
  })
  await t.test('what Search found', async () => {
    goes('#/search')
    const find = () => overlay.querySelector('[data-hmz=epic]')
    await until(find)
    await stands(() => overlay.querySelector('.search-list').parent, find, 'chat.list', (row) => row.textContent.includes(`Chat ${round}`))
  })
  await t.test('a flow of what was spent', async () => {
    const holder = el('div', {})
    body.append(holder)
    const { draw } = await import('../src/hmz/web/static/views/settings/usage.js')
    draw(holder, new URLSearchParams(), [], { name: 'local', workspace: '' })
    const usage = () => holder.querySelector('[data-hmz=usage]')
    const find = () => usage()?.querySelector('a')
    await until(find)
    await stands(usage, find, 'runs.usage', () => usage().textContent.includes(`$${round}`))
  })
})

/** An epic going, of one agent, which has spent `tokens`. */
const going = (tokens) => ({ frames: [{ flow: 'tidy', names: ['a'] }], agents: [{ name: 'a', role: 'worker', working: true, status: 'working', spec: '', said: '', turns: 1, tokens, under: '', person: false, sessions: [{ key: 'a/1', about: '', working: true, unread: false, turns: [] }] }], handovers: [], latest: null, live: true, from: 0, to: 1 })

test('the graph of an epic going leaves the agent pressed on', async () => {
  const { graph } = await import('../src/hmz/web/static/graph.js')
  const drawn = graph({ open() {} })
  body.append(drawn.node)
  drawn.draw(going(1), '', 'e1')
  const agent = () => drawn.node.querySelector('[data-hmz=graph-agent]')
  const was = agent()
  press(drawn.node.querySelector('.stage'))
  drawn.draw(going(2), '', 'e1')
  drawn.draw(going(3), '', 'e1')
  assert.ok(agent() === was)
  assert.match(agent().textContent, /1 tokens/)
  release()
  await until(() => /3 tokens/.test(agent().textContent))
  assert.ok(agent() === was)
})

test('the changes of an environment, and its snapshots, leave the row pressed on', async () => {
  const files = [{ path: 'a.txt', worktree: 'M' }]
  const snapshots = ['s1']
  const { mount } = await import('../src/hmz/web/static/views/envs/changes.js')
  const holder = el('div', {})
  body.append(holder)
  const heard = {}
  const { leave } = await mount(holder, {
    env: { id: 'e', caps: ['git', 'rewind'] },
    call: async (method) => ({ 'env.git.status': { files: [...files], head: `h${snapshots.length}`, branch: 'main', root: '/w' }, 'env.git.log': { commits: [] }, 'env.git.snapshots': { snapshots: [...snapshots] } })[method],
    confirm: async () => true,
    keep: () => {},
    open: () => {},
    on: (what, does) => ((heard[what] = does), () => {}),
    theme: () => ({}),
  })
  const row = () => holder.querySelector('[data-hmz=change]')
  const was = row()
  assert.ok(was)
  press(holder.querySelector('[data-hmz=changes-list]'))
  for (const path of ['b.txt', 'c.txt']) {
    files.push({ path, worktree: 'M' })
    await heard.env_used({ env: 'e' })
    assert.ok(row() === was, 'it stands under the press')
  }
  release()
  await until(() => row() !== was)
  assert.ok(holder.textContent.includes('c.txt'))

  const section = holder.querySelector('[data-hmz=snapshots]')
  section.open = true
  section.dispatchEvent(new Event('toggle'))
  const snapshot = () => holder.querySelector('[data-hmz=snapshot]')
  await until(snapshot)
  const stood = snapshot()
  press(stood.parent)
  for (const ref of ['s2', 's3']) {
    snapshots.push(ref)
    await heard.env_used({ env: 'e' })
    await sleep(20)
    assert.ok(snapshot() === stood, 'it stands under the press')
  }
  release()
  assert.ok(snapshot() === stood, 'until its click is made')
  await until(() => snapshot() !== stood)
  assert.ok(holder.textContent.includes('s3'))
  leave()
})
