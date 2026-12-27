// What names a harness in a view drawn before the daemon said what its harnesses are called --
// which a daemon just started takes a while to -- is said again by name once it has, and that
// alone: the focus, what is typed, the scroll and a menu open there stay as they are.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { daemon, ends, provider, sleep } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
globalThis.HTMLElement = body.constructor
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }

/** Longer than the first view is held back for the names (app.js). */
const LATE = 700
const account = { cli: 'claude', name: 'work', way: 'key', sets: [], models: [], asked: '', serves: ['pi'] }
const served = daemon({
  methods: {
    'harnessdrivers.list': async () => {
      await sleep(LATE)
      return { harness_drivers: [{ id: 'claude', name: 'Claude Code', aliases: [] }, { id: 'pi', name: 'Pi', aliases: [] }] }
    },
    'accounts.list': () => ({ accounts: [account], backends: [] }),
  },
})
const api = await import('../src/hmz/web/static/api.js')
api.providers.splice(0, api.providers.length, { opens: () => true, open: (route, secret) => provider(served).open(route, secret) })
const { naming } = await import('../src/hmz/web/static/names.js')
const { readHarnesses } = await import('../src/hmz/web/static/pickers.js')
const { modelFact, nousSaidChip } = await import('../src/hmz/web/static/chips/model.js')
const accounts = await import('../src/hmz/web/static/views/settings/accounts.js')

ends()

test('what a view calls a harness once its name comes late', async (t) => {
  const fact = modelFact({ of: () => 'claude/claude-haiku-4-5', fresh: () => '#/new/chat' })
  const made = nousSaidChip('claude/claude-haiku-4-5', 'Set when the conversation was made')
  const typed = el('textarea', {})
  const listing = el('div', {})
  body.append(fact.node, made.node, typed, listing)
  accounts.draw(listing, new URLSearchParams(), [], { name: 'local', call: (method, params) => api.call(method, params), batch: () => null })
  const chip = fact.node.querySelector('[data-hmz=chat-model]')
  const cell = () => listing.querySelector('[data-hmz=account]').querySelector('td')
  while (!listing.querySelector('[data-hmz=account]')) await sleep(5)

  const nous = made.node.querySelector('[data-hmz=nous-said]')

  const read = readHarnesses()
  await sleep(LATE - 150)
  // Drawn already, by what is known: the ids.
  assert.equal(chip.textContent, 'claude Haiku 4.5 Default')
  assert.equal(cell().textContent, 'claude')
  assert.equal(nous.textContent, 'claude Haiku 4.5 Default')
  const more = listing.querySelector('[data-hmz=account-menu]')
  more.click()
  const items = () => body.querySelectorAll('[role=menuitem]').map((one) => one.textContent)
  assert.deepEqual(items(), ['Refresh models', 'Copy to pi', 'Remove'])
  typed.value = 'half a thought'
  typed.focus()
  const [row, item] = [cell(), body.querySelectorAll('[role=menuitem]')[1]]
  await read

  await t.test('the chip of a chat says it, to who listens to it too', () => {
    assert.equal(chip.textContent, 'Claude Code Haiku 4.5 Default')
    assert.match(chip.getAttribute('aria-label'), /Claude Code Haiku 4\.5 Default/)
  })
  await t.test('the chip of what a conversation was made with says it, and still why it is not picked', () => {
    assert.equal(nous.textContent, 'Claude Code Haiku 4.5 Default')
    assert.match(nous.getAttribute('aria-label'), /Claude Code Haiku 4\.5 Default/)
    assert.equal(nous.dataset.tip, 'Set when the conversation was made')
  })
  await t.test('a row of the accounts says it', () => assert.equal(cell().textContent, 'Claude Code'))
  await t.test('a menu that is open says it, and stays open', () => {
    assert.deepEqual(items(), ['Refresh models', 'Copy to Pi', 'Remove'])
    assert.equal(body.querySelectorAll('[role=menuitem]')[1], item)
  })
  await t.test('nothing else is drawn again', () => {
    assert.equal(cell(), row)
    assert.equal(fact.node.querySelector('[data-hmz=chat-model]'), chip)
    assert.equal(document.activeElement, typed)
    assert.equal(typed.value, 'half a thought')
  })
})

test('names read again that say the same are not written anew: a press may be on them', async () => {
  let written = 0
  const said = naming(el('span', {}), () => (written += 1))
  body.append(said)
  await readHarnesses()
  assert.equal(written, 1)
})
