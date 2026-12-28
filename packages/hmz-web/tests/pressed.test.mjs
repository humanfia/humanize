// What is pressed and drawn again on its own -- a chip under a box, a button of a strip -- keeps
// the very text and icon it holds while it says the same: WebKit makes no click of a press and
// its release once what was pressed on was put in place of another between the two.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { ends } from './helpers.mjs'
import { page } from './page.mjs'

const { body } = page()

const { words } = await import('../src/hmz/web/static/dom.js')
const { environmentChip, folderChip } = await import('../src/hmz/web/static/chips/environment.js')
const { modelFact } = await import('../src/hmz/web/static/chips/model.js')
const { workspacePicker } = await import('../src/hmz/web/static/places.js')
const { strip } = await import('../src/hmz/web/static/views/epicnav.js')

ends()

/** What is put, from now on, in place of what an element or one inside it holds. */
function written(node) {
  const puts = []
  for (const el of [node, ...node.querySelectorAll('span,b,button,svg')]) {
    const { get, set } = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'textContent')
    Object.defineProperty(el, 'textContent', { configurable: true, get, set: (said) => (puts.push(said), set.call(el, said)) })
    const replace = el.replaceChildren
    el.replaceChildren = (...kids) => (puts.push(el.tagName), replace.apply(el, kids))
  }
  return puts
}

test('a text is written only where another stands', () => {
  const el = document.createElement('b')
  words(el, 'one')
  const puts = written(el)
  words(el, 'one')
  assert.deepEqual(puts, [])
  words(el, 'two')
  assert.equal(el.textContent, 'two')
})

test('where a chat works is drawn anew only as it works elsewhere', () => {
  let at = { driver: 'local', provider: '', workdir: '/w' }
  const chip = environmentChip({ now: () => at, home: () => '/w', pick() {} })
  body.append(chip.node)
  const puts = written(chip.node.querySelector('[data-hmz=environment]'))
  chip.again()
  assert.deepEqual(puts, [])
  at = { driver: 'ssh', provider: 'box', workdir: '/there' }
  chip.again()
  assert.equal(chip.node.querySelector('[data-part=name]').textContent, 'box')
  assert.equal(chip.node.querySelector('[data-part=dir]').textContent, 'there')
  assert.ok(puts.length)
})

test('a nous said again is drawn anew only in the part that is another', () => {
  let now = 'claude/claude-opus-4-1'
  const chip = modelFact({ of: () => now, fresh: () => '#/new/chat' })
  body.append(chip.node)
  const button = chip.node.querySelector('[data-hmz=chat-model]')
  const [harness, model, effort] = button.querySelector('.nous-said').children
  const puts = written(button)
  chip.again()
  assert.deepEqual(puts, [])
  now = 'claude/claude-haiku-4-5'
  chip.again()
  assert.equal(button.textContent, `${harness.textContent} Haiku 4.5 ${effort.textContent}`)
  assert.deepEqual(button.querySelector('.nous-said').children, [harness, model, effort])
  // The page's own double empties an element, by its tag, as it is given a text.
  assert.deepEqual(puts.filter((one) => one !== 'SPAN'), ['Haiku 4.5'])
})

test('a folder read again is drawn anew only as another', () => {
  const place = workspacePicker('/w/one', () => {}, { hosted: true })
  const { node } = folderChip(place)
  body.append(node)
  const puts = written(node.querySelector('[data-hmz=folder]'))
  place.set('/w/one')
  assert.deepEqual(puts, [])
  place.set('/w/two')
  assert.equal(node.querySelector('[data-part=folder]').textContent, 'two')
})

test('the sessions of an epic keep their button as the epic goes on', () => {
  const views = strip({ epic: 'e', agents: () => [], picked() {} })
  const puts = written(views.node.querySelector('[data-hmz=view-sessions]'))
  views.said({ view: 'graph' })
  assert.deepEqual(puts, [])
  views.said({ read: 'session:a/1', label: 'a/1' })
  assert.equal(views.node.querySelector('[data-hmz=view-sessions]').textContent, 'a/1')
})
