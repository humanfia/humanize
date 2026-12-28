// The panel beside an epic going is drawn as its clock moves, each second, and only the section
// that says another thing then is put in place of the one before: what is pressed on, focused,
// scrolled or opened out in any other stands, and none of it goes under a press.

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

const epic = {
  name: 'e1', task: 'Tidy up', flow: 'tidy', how: 'running', held: true, slot: '', workspace: '/w', began: '2026-01-01T00:00:00Z', ended: '', picks_up: false, used: [], calls: [], params: {}, budget: '',
  agents: [{ name: 'a', role: 'worker', runs: 'claude/claude-haiku-4-5' }],
  sessions: [{ agent: 'a', backend: 'claude', ident: 's1', provider: '', flow: 'tidy' }],
}
let tell = (_message) => {}
const served = daemon({
  methods: {
    'runs.get': () => epic,
    'runs.trace': () => ({ sessions: [] }),
    'epic.attach': (params, peer) => {
      const sub = 'host'
      tell = (message) => peer.notify('epic.event', { sub, message })
      return { sub, client: 'c1', workspace: params.workspace, slot: params.slot }
    },
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })

ends()

// The agents of the epic, in the middle, as a list.
globalThis.localStorage = { getItem: (key) => (key === 'hmz-shape' ? 'list' : null), setItem() {}, removeItem() {} }

const panel = () => main.querySelector('[data-hmz=inspector]')
const section = (heading) => panel().querySelectorAll('.side-section').find((one) => one.querySelector('h3').textContent === heading)
/** Long enough for the clock to have moved. */
const second = () => sleep(1300)

test('of an epic going, only what its clock says is drawn anew', async (t) => {
  location.hash = '#/epics/e1'
  await import('../src/hmz/web/static/app.js')
  await until(() => served.calls.some((one) => one.method === 'epic.attach'))
  tell({ type: 'welcome', epoch: 'e1', client: 'c1', workspace: '/w', slot: '' })
  tell({ type: 'started', seq: 1, run: 1, flow: 'tidy', task: 'Tidy up', at: Date.now() / 1000 - 5, began: 0, agents: [{ name: 'a', role: 'worker' }] })
  tell({ type: 'opened', seq: 2, run: 1, key: 'a/1', agent: 'a', role: 'worker' })
  tell({ type: 'run', state: 'running', run: 1, epic: 'e1', flow: 'tidy', task: 'Tidy up' })
  tell({ type: 'live', seq: 2, elided: 0 })
  await until(() => panel() && section('Figures')?.textContent.includes('elapsed'))
  await second()

  await t.test('a section that says the same stands, and the focus in it', async () => {
    const [figures, task] = [section('Figures'), section('Task')]
    const said = figures.textContent
    task.focus()
    await until(() => section('Figures').textContent !== said)
    assert.ok(section('Figures') !== figures)
    assert.ok(section('Task') === task)
    assert.ok(document.activeElement === task)
    assert.deepEqual(panel().querySelectorAll('.side-section').map((one) => one.querySelector('h3').textContent).slice(0, 2), ['Figures', 'Task'])
  })

  await t.test('nothing is put away under a press, and it is drawn once the press is done', async () => {
    panel().dispatchEvent(new Event('pointerdown'))
    const figures = section('Figures')
    await second()
    assert.ok(section('Figures') === figures)
    dispatchEvent(new Event('pointerup'))
    assert.ok(section('Figures') === figures, 'until its click is made')
    await until(() => section('Figures') !== figures)
  })

  await t.test('an agent of the list pressed on stands until its click', async () => {
    const list = () => main.querySelector('[data-hmz=agent-list]')
    const agent = () => list().children[0]
    const was = agent()
    assert.ok(was)
    list().dispatchEvent(new Event('pointerdown'))
    tell({ type: 'opened', seq: 3, run: 1, key: 'a/2', agent: 'a', role: 'worker' })
    await second()
    tell({ type: 'opened', seq: 4, run: 1, key: 'a/3', agent: 'a', role: 'worker' })
    await second()
    assert.ok(agent() === was)
    dispatchEvent(new Event('pointerup'))
    await until(() => agent() !== was)
    assert.ok(list().textContent.includes('a/3'), list().textContent)
  })
})

test('a part put in place of another has the focus, the scroll and what was opened out of it', async () => {
  const { remembered } = await import('../src/hmz/web/static/dom.js')
  const part = (heading, ...links) => el('section', {}, Object.assign(el('h3', {}), { textContent: heading }), el('div', { class: 'wide' }), el('details', {}), ...links.map((said) => Object.assign(el('a', {}), { textContent: said })))
  const stands = part('Stands', 'one')
  const box = el('div', {}, stands, part('Links', 'one', 'two'))
  body.append(box)
  const links = () => box.children.at(-1)
  links().querySelector('.wide').scrollLeft = 40
  links().querySelector('details').open = true
  links().querySelectorAll('a')[1].matches = () => true
  links().querySelectorAll('a')[1].focus()
  let given = 0
  stands.querySelector('a').focus = () => (given += 1)
  const again = remembered(box)
  links().remove()
  // One more before it, and it is found where it now stands.
  box.append(part('Links', 'none', 'one', 'two'))
  again()
  assert.ok(document.activeElement === links().querySelectorAll('a')[2])
  assert.equal(links().querySelector('.wide').scrollLeft, 40)
  assert.equal(links().querySelector('details').open, true)

  // What stands still has all of it already: nothing is given it again.
  const held = links().querySelectorAll('a')[2]
  held.focus = () => (given += 1)
  remembered(box)()
  assert.equal(given, 0)
  box.remove()
})
